#!/usr/bin/env python3
"""Optional: keep a private backup of the account's public repositories in a Hugging Face bucket.

For each repository:  <user>/<repo>/bundles/<date>-<id>.bundle   full history, every branch and tag
                      <user>/<repo>/metadata/<date>-<id>.json    details, releases, issues and comments
                      <user>/<repo>/releases/<tag>/<id>-<file>   release files

Nothing in the bucket is ever deleted or overwritten. A new copy is added only when something changed,
so a repository that is removed or force-pushed keeps its earlier copies. Restore: git clone <file>.bundle
"""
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


def log(*a):
    print(*a, flush=True)


def request(url, accept="application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": "git-mirror-archive"}
    if GH_TOKEN and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {GH_TOKEN}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120)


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
    p = subprocess.run(["git", *a], capture_output=True, text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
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
            download(asset["browser_download_url"], local)
            bucket.add(local, f"{USER}/{repo['name']}/{rel}")
            added += 1
    return added


class Bucket:
    def __init__(self, bucket_id):
        from huggingface_hub import HfApi
        self.api, self.id = HfApi(), bucket_id   # signs in through HF_OIDC_RESOURCE (Trusted Publishers) or HF_TOKEN

    def is_private(self):
        return self.api.bucket_info(self.id).private is True

    def files(self, prefix):
        return {f.path[len(prefix):] for f in self.api.list_bucket_tree(self.id, prefix=prefix.rstrip("/"), recursive=True)
                if f.type == "file" and f.path.startswith(prefix)}

    def add(self, source, dest):
        self.api.batch_bucket_files(self.id, add=[(source, dest)])


def run(bucket):
    # a public bucket would keep serving whatever was removed from GitHub, including leaked secrets
    if not bucket.is_private():
        log(f"::error::{BUCKET} is not private. Nothing was uploaded.")
        return 1
    repos = [r for r in pages(f"/users/{USER}/repos?type=owner") if r["name"] not in EXCLUDE and not r.get("private")]
    log(f"{len(repos)} repositories (excluding {sorted(EXCLUDE)})")
    failed = 0
    for repo in repos:
        name = repo["name"]
        try:
            have = bucket.files(f"{USER}/{name}/")
            with tempfile.TemporaryDirectory() as tmp:
                releases = pages(f"/repos/{USER}/{urllib.parse.quote(name)}/releases")
                code = archive_code(repo, bucket, have, tmp)
                meta = archive_metadata(repo, releases, bucket, have)
                assets = archive_assets(repo, releases, bucket, have, tmp)
            log(f"  {name:<32} code {'saved' if code else 'unchanged'}, details {'saved' if meta else 'unchanged'}, {assets} new release files")
        except Exception as e:   # one broken repository must not stop the others
            failed += 1
            log(f"::warning title=archive {name}::{type(e).__name__}: {e}")
    log(f"done: {len(repos) - failed} archived, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    if not (BUCKET and USER):
        sys.exit("set ARCHIVE_BUCKET and ARCHIVE_USER")
    sys.exit(run(Bucket(BUCKET)))
