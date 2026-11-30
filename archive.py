#!/usr/bin/env python3
"""Optional: keep a private backup of the account's public repositories in a Hugging Face bucket.

For each repository:  <user>/<repo>/bundles/<date>-<id>.bundle   full history, every branch and tag
                      <user>/<repo>/metadata/<date>-<id>.json    details, releases, issues and comments
                      <user>/<repo>/releases/<tag>/<id>-<file>   release files

Nothing in the bucket is ever deleted or overwritten. A new copy is added only when something changed,
so a repository that is removed or force-pushed keeps its earlier copies. Restore: git clone <file>.bundle
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timezone

USER = os.environ.get("ARCHIVE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or ""
BUCKET = os.environ.get("ARCHIVE_BUCKET", "")
EXCLUDE = {x.strip() for x in os.environ.get("ARCHIVE_EXCLUDE", "").split(",") if x.strip()}
GH_TOKEN = os.environ.get("GH_TOKEN", "")
# a personal token that can read private repositories; without it only public ones are saved
OWNER_TOKEN = os.environ.get("ARCHIVE_GH_TOKEN", "")
STATUS = os.environ.get("ARCHIVE_STATUS", "")           # where to write the report shown on the site
LIMIT_GB = float(os.environ.get("ARCHIVE_LIMIT_GB") or 100)   # free private storage; Hugging Face has no quota API
RUN_URL = os.environ.get("ARCHIVE_RUN_URL", "")


def log(*a):
    print(*a, flush=True)


def request(url, accept="application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": "git-mirror-archive"}
    req = urllib.request.Request(url, headers=headers)
    token = OWNER_TOKEN or GH_TOKEN
    if token and url.startswith("https://api.github.com/"):
        req.add_unredirected_header("Authorization", f"Bearer {token}")   # never passed on to the file host
    return urllib.request.urlopen(req, timeout=120)


def pages(path):
    out, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        with request(f"https://api.github.com{path}{sep}per_page=100&page={page}") as r:
            batch = json.load(r)
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def download(url, dest):
    with request(url, "application/octet-stream") as r, open(dest, "wb") as fh:
        while chunk := r.read(1 << 20):
            fh.write(chunk)


def git(*a):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if OWNER_TOKEN:   # passed through the environment so it is never in a command line or a saved config
        basic = base64.b64encode(f"x-access-token:{OWNER_TOKEN}".encode()).decode()
        # the empty first value drops any login already configured, or GitHub receives two and refuses
        key = "http.https://github.com/.extraheader"
        env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0=key, GIT_CONFIG_VALUE_0="",
                   GIT_CONFIG_KEY_1=key, GIT_CONFIG_VALUE_1=f"AUTHORIZATION: basic {basic}")
    # run outside this checkout, so the login actions/checkout saved here is not picked up
    p = subprocess.run(["git", *a], capture_output=True, text=True, env=env, cwd=tempfile.gettempdir())
    if p.returncode:
        raise RuntimeError(f"git {a[0]} failed: {p.stderr[-300:]}")
    return p.stdout


def clone_url(name):
    return f"https://github.com/{USER}/{name}.git"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def wanted_ref(ref):
    return not (ref.startswith("refs/pull/") and ref.endswith("/merge"))   # GitHub rewrites these constantly


def archive_code(repo, bucket, have, tmp):
    name, url = repo["name"], clone_url(repo["name"])
    refs = sorted(line for line in git("ls-remote", url).splitlines() if wanted_ref(line.split("\t")[1]))
    if not refs:
        return 0   # empty repository
    ident = digest(refs)
    if any(p.startswith("bundles/") and p.endswith(f"-{ident}.bundle") for p in have):
        return 0
    mirror, bundle = os.path.join(tmp, "repo.git"), os.path.join(tmp, "repo.bundle")
    git("clone", "--quiet", "--mirror", url, mirror)
    for ref in git("-C", mirror, "for-each-ref", "--format=%(refname)").split():
        if not wanted_ref(ref):
            git("-C", mirror, "update-ref", "-d", ref)
    git("-C", mirror, "bundle", "create", bundle, "--all")
    git("-C", mirror, "bundle", "verify", bundle)
    bucket.add(bundle, f"{USER}/{name}/bundles/{today()}-{ident}.bundle")
    return 1


def archive_metadata(repo, releases, bucket, have):
    name = repo["name"]
    base = f"/repos/{USER}/{urllib.parse.quote(name)}"
    data = {"repository": repo, "releases": releases,
            "issues": pages(f"{base}/issues?state=all"),
            "comments": pages(f"{base}/issues/comments"),
            "review_comments": pages(f"{base}/pulls/comments")}
    # only real edits count: stars and download counters must not create a new copy every day
    ident = digest([[repo.get("description"), repo.get("default_branch")],
                    [[r["id"], r["tag_name"], r.get("name"), r.get("body"), [a["id"] for a in r.get("assets", [])]] for r in releases],
                    [[[i["id"], i.get("updated_at")] for i in data[k]] for k in ("issues", "comments", "review_comments")]])
    if any(p.startswith("metadata/") and p.endswith(f"-{ident}.json") for p in have):
        return 0
    bucket.add(json.dumps(data, ensure_ascii=False).encode(), f"{USER}/{name}/metadata/{today()}-{ident}.json")
    return 1


def archive_assets(repo, releases, bucket, have, tmp):
    added = 0
    for release in releases:
        for asset in release.get("assets", []):
            tag = release["tag_name"].replace("/", "~")
            rel = f"releases/{tag}/{asset['id']}-{asset['name'].replace('/', '_')}"
            if rel in have:
                continue
            local = os.path.join(tmp, "asset")
            download(asset["url"] if repo.get("private") else asset["browser_download_url"], local)
            bucket.add(local, f"{USER}/{repo['name']}/{rel}")
            added += 1
    return added


class Bucket:
    def __init__(self, bucket_id):
        from huggingface_hub import HfApi
        self.api, self.id = HfApi(), bucket_id   # signs in through HF_OIDC_RESOURCE (Trusted Publishers) or HF_TOKEN

    def is_private(self):
        return self.api.bucket_info(self.id).private is True

    def totals(self):
        info = self.api.bucket_info(self.id)
        return info.size, info.total_files

    def files(self, prefix):
        return {f.path[len(prefix):]: f.size for f in self.api.list_bucket_tree(self.id, prefix=prefix.rstrip("/"), recursive=True)
                if f.type == "file" and f.path.startswith(prefix)}

    def add(self, source, dest):
        self.api.batch_bucket_files(self.id, add=[(source, dest)])


def describe(name, files, failed):
    """What is stored for one repository."""
    bundles = [p for p in files if p.startswith("bundles/")]
    return {"name": name, "bytes": sum(files.values()), "bundles": len(bundles),
            "details": sum(p.startswith("metadata/") for p in files), "assets": sum(p.startswith("releases/") for p in files),
            "last": max((p.split("/")[1][:10] for p in bundles), default=""), "failed": failed,
            "paths": sorted([p, size] for p, size in files.items())[-600:]}


def write_status(bucket, repos, saved, failed, note=""):
    """The report for the site. It is public, so: no error text, and only a count for removed repositories."""
    if not STATUS:
        return
    try:
        with open(STATUS, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        old = {}
    now = int(datetime.now(timezone.utc).timestamp())
    report = {**old, "bucket": BUCKET, "user": USER, "updated": now, "ok": not (failed or note), "limit_bytes": int(LIMIT_GB * 1000**3)}
    try:
        report["bytes"], report["files"] = bucket.totals()
        if repos:
            stored = {p.split("/")[0] for p in bucket.files(f"{USER}/")}
            report["removed"] = len(stored - {r["name"] for r in repos} - EXCLUDE)
            report["repos"] = [describe(r["name"], bucket.files(f"{USER}/{r['name']}/"), r["name"] in failed)
                               for r in repos if not r.get("private")]
            report["private"] = sum(bool(r.get("private")) for r in repos)
    except Exception as e:
        log(f"::warning title=backup report::{type(e).__name__}: {e}")
    run_info = {"ts": now, "ok": report["ok"], "saved": saved, "failed": sorted(failed), "bytes": report.get("bytes", 0), "url": RUN_URL, "note": note}
    report["runs"] = ([run_info] + old.get("runs", []))[:90]
    with open(STATUS, "w", encoding="utf-8") as fh:
        json.dump(report, fh)


def run(bucket):
    try:
        return backup(bucket)
    except Exception:
        write_status(bucket, [], 0, [], "The run stopped before finishing")
        raise


def backup(bucket):
    # a public bucket would keep serving whatever was removed from GitHub, including leaked secrets
    if not bucket.is_private():
        log(f"::error::{BUCKET} is not private. Nothing was uploaded.")
        write_status(bucket, [], 0, [], "The bucket was not private, so nothing was uploaded")
        return 1
    if OWNER_TOKEN:
        found = [r for r in pages("/user/repos?affiliation=owner&visibility=all") if r["owner"]["login"].lower() == USER.lower()]
    else:
        found = [r for r in pages(f"/users/{USER}/repos?type=owner") if not r.get("private")]
    repos = [r for r in found if r["name"] not in EXCLUDE]
    log(f"{len(repos)} repositories (excluding {sorted(EXCLUDE)})")
    failed, saved, hidden = [], 0, 0
    for repo in repos:
        name = repo["name"]
        # logs and the report are public: a private repository is only ever a number there
        if repo.get("private"):
            hidden += 1
        label = f"private repository {hidden}" if repo.get("private") else name
        try:
            have = bucket.files(f"{USER}/{name}/")
            with tempfile.TemporaryDirectory() as tmp:
                releases = pages(f"/repos/{USER}/{urllib.parse.quote(name)}/releases")
                code = archive_code(repo, bucket, have, tmp)
                meta = archive_metadata(repo, releases, bucket, have)
                assets = archive_assets(repo, releases, bucket, have, tmp)
            saved += code + meta + assets
            log(f"  {label:<32} code {'saved' if code else 'unchanged'}, details {'saved' if meta else 'unchanged'}, {assets} new release files")
        except Exception as e:   # one broken repository must not stop the others
            failed.append(label)
            log(f"::warning title=archive {label}::{type(e).__name__}" + ("" if repo.get("private") else f": {e}"))
    log(f"done: {len(repos) - len(failed)} archived, {len(failed)} failed")
    write_status(bucket, repos, saved, failed)
    return 1 if failed else 0


if __name__ == "__main__":
    if not (BUCKET and USER):
        sys.exit("set ARCHIVE_BUCKET and ARCHIVE_USER")
    sys.exit(run(Bucket(BUCKET)))
