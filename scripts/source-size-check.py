#!/usr/bin/env python3
"""Warns (never fails) when an app folder about to become the source zip is suspiciously big.

Usage: source-size-check.py <app dir>. Counts what the zip would hold (skips node_modules, target, .DS_Store, like
the zip -x list) and, over SOURCE_WARN_FILES files or SOURCE_WARN_MB megabytes, prints a ::warning:: line plus the
10 folders holding the most files, so stray build output (2026-12-07 dashlink: 8669 CMake/cargo cache files in
src-tauri/projection-engine/build) is easy to spot. Exits 0, except over SOURCE_MAX_MB (when set): then it lists the
biggest files, writes a "failed" callback body naming them to $SOURCE_FAIL_JSON (when set) and exits 3. The cap is
against runaway sources (a 58 MB sherpa-onnx aar was fine; whole AI models / videos inside the app are not).
"""
import json
import os
import sys
from collections import Counter

MAX_FILES = int(os.environ.get("SOURCE_WARN_FILES") or 5000)
MAX_MB = int(os.environ.get("SOURCE_WARN_MB") or 200)
HARD_MB = int(os.environ.get("SOURCE_MAX_MB") or 0)  # 0 = no cap
SKIP_DIRS = {"node_modules", "target"}
DEPTH = 5  # folders deeper than this are counted into their ancestor at this depth


def main():
    if len(sys.argv) < 2 or not os.path.isdir(sys.argv[1]):
        return
    root = sys.argv[1]
    files = size = 0
    per_dir = Counter()
    big = []  # (size, path) of files over 5 MB
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
        parts = [] if rel == "." else rel.split("/")
        for n in filenames:
            if n == ".DS_Store":
                continue
            files += 1
            try:
                fs = os.lstat(os.path.join(dirpath, n)).st_size
            except OSError:
                fs = 0
            size += fs
            if fs > 5 * 1024 * 1024:
                big.append((fs, n if rel == "." else f"{rel}/{n}"))
            for i in range(1, min(len(parts), DEPTH) + 1):
                per_dir["/".join(parts[:i])] += 1
    mb = size / 1024 / 1024
    if HARD_MB and mb > HARD_MB:
        big.sort(reverse=True)
        print(f"::error::source is {mb:.0f} MB, over the {HARD_MB} MB limit; biggest files:")
        for fs, path in big[:10]:
            print(f"  {fs / 1024 / 1024:>8.1f} MB  {path}")
        names = "、".join(f"{os.path.basename(path)}（{fs / 1024 / 1024:.0f}MB）" for fs, path in big[:3])
        msg = (f"这个应用的源码有 {mb:.0f}MB，超过了 {HARD_MB}MB 的上限，没有保存。"
               + (f"主要是这些大文件：{names}。" if names else "")
               + "请在修改里说明：把这类大文件（AI 模型、视频、数据包等）改成首次运行时下载，或者在应用设置里让用户自己导入，不要放进项目里。")
        out = os.environ.get("SOURCE_FAIL_JSON")
        if out:
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"status": "failed", "message": msg}, f, ensure_ascii=False)
        return 3
    if files <= MAX_FILES and mb <= MAX_MB:
        print(f"source zip: {files} files, {mb:.1f} MB")
        return
    print(f"::warning::source zip is large: {files} files, {mb:.1f} MB (warn over {MAX_FILES} files or {MAX_MB} MB)"
          " - build output or caches left in the app folder?")
    print("folders with the most files:")
    for d, n in per_dir.most_common(10):
        print(f"  {n:>7}  {d}/")


if __name__ == "__main__":
    try:
        code = main()
    except Exception as err:  # a size check must never break packaging
        print(f"source size check failed: {err!r}")
        code = 0
    sys.exit(code or 0)
