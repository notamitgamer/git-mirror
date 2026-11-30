#!/usr/bin/env python3
"""Bring a repository back from the backup bucket.

    pip install -r requirements-archive.txt
    hf auth login
    python restore.py                      list what is stored
    python restore.py mojic                restore the newest copy into ./mojic
    python restore.py mojic 2026-11-30     restore the newest copy made on or before that date
"""
import os
import subprocess
import sys
import tempfile

from huggingface_hub import HfApi

BUCKET = os.environ.get("ARCHIVE_BUCKET", "notamitgamer/git-archive")
USER = os.environ.get("ARCHIVE_USER") or BUCKET.split("/")[0]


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
    main(*sys.argv[1:3])
