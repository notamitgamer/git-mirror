#!/usr/bin/env python3
"""Bring a repository back from the backup bucket.

    pip install -r requirements-archive.txt
    python restore.py login                          sign in once
    python restore.py                                list what is stored
    python restore.py mojic                          clone the newest copy into ./mojic
    python restore.py mojic 2026-11-30               clone the newest copy made on or before that date
    python restore.py files mojic                    list every file stored for a repository
    python restore.py download mojic                 download all of them into ./mojic-backup
    python restore.py get mojic metadata/<file>      download one of them
"""
import os
import subprocess
import sys
import tempfile

from huggingface_hub import HfApi, login

BUCKET = os.environ.get("ARCHIVE_BUCKET", "notamitgamer/git-archive")
USER = os.environ.get("ARCHIVE_USER") or BUCKET.split("/")[0]


def fetch(command, name, path=""):
    """files / download / get: work with any stored file, not only code copies."""
    api, root = HfApi(), f"{USER}/{name}/"
    stored = {f.path[len(root):]: f.size for f in api.list_bucket_tree(BUCKET, prefix=root[:-1], recursive=True)
              if f.type == "file" and f.path.startswith(root)}
    if command == "get":
        stored = {p: n for p, n in stored.items() if p == path}
    if not stored:
        sys.exit("nothing found")
    if command == "files":
        print("\n".join(f"{size:>12}  {p}" for p, size in sorted(stored.items())))
        return
    pairs = [(root + p, os.path.basename(p) if command == "get" else os.path.join(f"{name}-backup", *p.split("/"))) for p in stored]
    for _, local in pairs:
        os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
    api.download_bucket_files(BUCKET, pairs, raise_on_missing_files=True)
    print(f"downloaded {len(pairs)} file(s)")


def main(name="", until="9999"):
    api = HfApi()
    prefix = f"{USER}/{name}/bundles" if name else USER
    files = [f for f in api.list_bucket_tree(BUCKET, prefix=prefix, recursive=True) if f.path.endswith(".bundle")]
    if not name:
        print("\n".join(sorted({f.path.split("/")[1] for f in files})) or "nothing stored")
        return
    files = [f for f in files if f.path.split("/")[-1][:10] <= until]
    if not files:
        sys.exit(f"no copy of {name} found")
    newest = max(files, key=lambda f: (f.path.split("/")[-1][:10], str(f.uploaded_at or f.mtime or "")))
    with tempfile.TemporaryDirectory() as tmp:
        local = os.path.join(tmp, "repo.bundle")
        api.download_bucket_files(BUCKET, [(newest.path, local)], raise_on_missing_files=True)
        subprocess.run(["git", "clone", local, name], check=True)
    subprocess.run(["git", "-C", name, "remote", "remove", "origin"], check=True)
    print(f"restored {name} from {newest.path.split('/')[-1]}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["login"]:
        login()
    elif args[:1] and args[0] in ("files", "download", "get") and len(args) == (3 if args[0] == "get" else 2):
        fetch(*args)
    else:
        main(*args[:2])
