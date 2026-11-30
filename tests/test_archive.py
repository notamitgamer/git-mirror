#!/usr/bin/env python3
"""Run the archive against a local repository and a pretend bucket (no network)."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.dont_write_bytecode = True
import archive  # noqa: E402

TMP = tempfile.mkdtemp()
SOURCE = os.path.join(TMP, "source")


def git(*a, cwd=SOURCE):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=bob", "-c", "user.email=bob@example.com", *a], check=True, capture_output=True)


def commit(text):
    with open(os.path.join(SOURCE, "file"), "w") as fh:
        fh.write(text)
    git("add", "file")
    git("commit", "-qm", text)


os.makedirs(SOURCE)
git("init", "-q", "-b", "main")
commit("one")
git("tag", "v1")


class Bucket:
    def __init__(self, private=True):
        self.private, self.store = private, {}

    def is_private(self):
        return self.private

    def totals(self):
        return sum(map(len, self.store.values())), len(self.store)

    def files(self, prefix):
        return {p[len(prefix):]: len(v) for p, v in self.store.items() if p.startswith(prefix)}

    def add(self, source, dest):
        assert dest not in self.store, "an existing file was overwritten"
        self.store[dest] = source if isinstance(source, bytes) else open(source, "rb").read()


releases = [{"id": 1, "tag_name": "release/1", "assets": [{"id": 7, "name": "app.bin", "browser_download_url": "x"}]}]


def pages(path):
    if path.startswith("/users/"):
        return [{"name": "demo"}, {"name": "skipped"}]
    return releases if path.endswith("/releases") else []


archive.USER, archive.EXCLUDE, archive.pages = "bob", {"skipped"}, pages
archive.BUCKET = "pretend/bucket"
archive.STATUS = ""   # never the real report, even when the workflow has set one
# the pretend runs must not put error or warning marks on the real workflow run
archive.log = lambda *a: print("  (test)", *(str(x).replace("::", "") for x in a))
archive.clone_url = lambda name: SOURCE
archive.download = lambda url, dest: open(dest, "wb").write(b"asset")
failures = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        failures.append(what)


public = Bucket(private=False)
check(archive.run(public) == 1 and not public.store, "a public bucket gets nothing")
bucket = Bucket()
check(archive.run(bucket) == 0 and len(bucket.store) == 3, "first run saves code, details and the release file")
check("bob/demo/releases/release~1/7-app.bin" in bucket.store and not any("skipped" in p for p in bucket.store), "paths and exclusions")
check(archive.run(bucket) == 0 and len(bucket.store) == 3, "nothing changed, nothing added")
commit("two")
archive.run(bucket)
bundles = sorted(p for p in bucket.store if p.endswith(".bundle"))
check(len(bundles) == 2, "a change adds a copy and keeps the old one")
restored = []
for i, path in enumerate(bundles):
    file, out = os.path.join(TMP, f"{i}.bundle"), os.path.join(TMP, f"restore{i}")
    open(file, "wb").write(bucket.store[path])
    subprocess.run(["git", "clone", "-q", file, out], check=True, capture_output=True)
    restored.append(open(os.path.join(out, "file")).read())
check(sorted(restored) == ["one", "two"], "both copies restore with git clone")
archive.STATUS = os.path.join(TMP, "status.json")
bucket.store["bob/gone/bundles/2026-01-01-x.bundle"] = b"old"
archive.run(bucket)
archive.run(Bucket(private=False))
report = json.load(open(archive.STATUS))
check(len(report["runs"]) == 2 and not report["ok"] and report["runs"][1]["ok"] and report["removed"] == 1, "report keeps a history")
check(report["repos"][0]["bundles"] == 2 and "gone" not in json.dumps(report), "report counts copies and never names removed repositories")
# private repositories are saved, but their names never reach the log or the report
lines = []
archive.log = lambda *a: lines.append(" ".join(map(str, a)))
archive.OWNER_TOKEN = "t"
owner = {"owner": {"login": "bob"}}
archive.pages = lambda path: [{"name": "demo", **owner}, {"name": "topsecret", "private": True, **owner},
                              {"name": "brokensecret", "private": True, **owner}] if path.startswith("/user/") else []
archive.clone_url = lambda name: "/nowhere/" + name if name == "brokensecret" else SOURCE
archive.run(bucket)
public_text = "\n".join(lines) + open(archive.STATUS).read()
check(any(p.startswith("bob/topsecret/bundles/") for p in bucket.store), "private repositories are saved")
check("secret" not in public_text and "nowhere" not in public_text, "private names never appear in logs or the report")
check(json.load(open(archive.STATUS))["private"] == 2, "report counts private repositories")
# only one login may reach GitHub, even when one is already configured
seen = {}
real_run = subprocess.run
archive.subprocess.run = lambda cmd, **kw: seen.update(kw) or real_run(["git", "version"], capture_output=True, text=True)
archive.git("version")
archive.subprocess.run = real_run
env = seen["env"]
check(env["GIT_CONFIG_VALUE_0"] == "" and env["GIT_CONFIG_VALUE_1"].startswith("AUTHORIZATION: basic ") and seen["cwd"] != os.getcwd(), "one login only")
print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
