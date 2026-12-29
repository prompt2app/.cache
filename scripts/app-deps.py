#!/usr/bin/env python3
"""The app's compiled dependencies in the site's private storage (scripts/app-deps.sh; the site's src/depscache.js).

  app-deps.py get   <windows|macos> <out>    exit 0 downloaded, 3 none stored, 1 failed
  app-deps.py put   <windows|macos> <file>
  app-deps.py strip <src-tauri dir> <log>    deletes what the app's own crates left in target/, before it is packed
  app-deps.py built <log>                    prints how many third-party crates were compiled

Env: JOB_ID, CALLBACK_URL or ORIGIN, CALLBACK_SECRET.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import store

CRATE = re.compile(r"^\s*Compiling (\S+) v\S+( \(.*\))?\s*$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def crates(log):
    """(third-party, the app's own) crates compiled; cargo prints a path after the version of local ones."""
    theirs, own = [], set()
    for line in Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
        m = CRATE.match(ANSI.sub("", line))
        if m:
            own.add(m[1]) if m[2] and "://" not in m[2] else theirs.append(m[1])
    return theirs, own


def url_path(platform):
    return f"/api/factory/jobs/{os.environ['JOB_ID']}/deps/{platform}"


def get(platform, out):
    path = url_path(platform)
    status, data = store.request("GET", path, f"GET {path}", None, timeout=120, tries=2)
    if status == 200:
        Path(out).write_bytes(data)
        return 0
    if status == 404:
        return 3
    store.log(f"::warning::app dependencies not read: HTTP {status}")
    return 1


def put(platform, file):
    path, file = url_path(platform), Path(file)
    status, data = store.request("POST", path, f"POST {path} create", b"", query="mpu=create", tries=2)
    if status != 200:
        store.log(f"::warning::app dependencies not stored: HTTP {status}")
        return 1
    upload = json.loads(data)["upload_id"]
    q = quote(upload, safe="")

    def part(n):
        with file.open("rb") as f:
            f.seek((n - 1) * store.PART_BYTES)
            chunk = f.read(store.PART_BYTES)
        status, data = store.request("PUT", path, f"PUT {path} {upload} {n}", chunk, query=f"mpu={q}&part={n}",
                                     headers={"Content-Type": "application/octet-stream"}, timeout=120, tries=2)
        return json.loads(data) if status == 200 else None

    count = max(1, -(-file.stat().st_size // store.PART_BYTES))
    with ThreadPoolExecutor(4) as pool:
        parts = list(pool.map(part, range(1, count + 1)))
    if all(parts):
        body = json.dumps({"parts": parts}).encode()
        sha = hashlib.sha256(body).hexdigest()
        status, _ = store.request("POST", path, f"POST {path} complete {upload} {sha}", body, query=f"mpu={q}&complete=1",
                                  headers={"Content-Type": "application/json"}, tries=2)
        if status == 200:
            return 0
    store.request("DELETE", path, f"DELETE {path} {upload}", None, query=f"mpu={q}", tries=1)
    store.log("::warning::app dependencies not stored")
    return 1


def strip(src, log):
    names = set(crates(log)[1])
    meta = json.loads(subprocess.run(["cargo", "metadata", "--no-deps", "--offline", "--format-version", "1"], cwd=src, check=True,
                                     stdout=subprocess.PIPE).stdout)
    for p in meta["packages"]:
        names.add(p["name"])
        names.update(t["name"] for t in p["targets"])
    names = {n for name in names for n in (name, name.replace("-", "_"))}
    if not names:
        raise SystemExit("no crate of the app found")
    own = re.compile(r"^(?:lib)?(?:" + "|".join(re.escape(n) for n in sorted(names)) + r")(?:-[0-9a-f]{16})?(?:\..*)?$")
    gone = 0
    for release in [*Path(src, "target").glob("release"), *Path(src, "target").glob("*/release")]:
        for part in ("deps", "build", ".fingerprint"):
            for f in (release / part).glob("*"):
                if own.match(f.name):
                    shutil.rmtree(f) if f.is_dir() and not f.is_symlink() else f.unlink()
                    gone += 1
    print(f"left out {gone} files of the app itself")
    return 0


def main(argv):
    if argv[1:2] == ["get"]:
        return get(argv[2], argv[3])
    if argv[1:2] == ["put"]:
        return put(argv[2], argv[3])
    if argv[1:2] == ["strip"]:
        return strip(argv[2], argv[3])
    if argv[1:2] == ["built"]:
        print(len(crates(argv[2])[0]))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
