#!/usr/bin/env python3
"""打包自动修复 (2026-12-14): checks that a pack-fix revise changed only what the compile errors point at.

Usage:  packfix-guard.py <parent-dir> <work-dir> <REQUEST.md>
Exit 0: the change stays inside the allowed set. Exit 1: it does not; the reasons are printed (one per line).

A pack-fix revise is a 修改 the platform sends by itself when a user's 打包 failed on compile errors (the Worker's
src/packfix.js; REQUEST.md has a line `#p2a-packfix`). Its AI may only fix those errors, never the app's features.
Allowed:
  - build configuration (Cargo.toml / Cargo.lock, Gradle files, package.json and lock files, tsconfig, vite config,
    tauri.conf.json, capabilities, AndroidManifest.xml, proguard rules, build.rs, uni-app manifest.json) and
    CHANGELOG.md, README.md, app.json (the version);
  - a source file the compiler errors name (its path, or its file name when the name is not a generic one such as
    lib.rs / main.rs / index.ts), changed or added;
  - at most MAX_LINES changed lines in source files in total.
Not allowed: deleting a source file, changing a source file the errors do not name, pictures.
Build output and caches (node_modules, target, gen, build, .gradle, ...) are ignored.
"""
import difflib
import os
import re
import sys

MAX_LINES = int(os.environ.get("PACKFIX_MAX_LINES", "200"))
SKIP_DIRS = {"node_modules", "dist", "target", "gen", "build", ".gradle", ".cxx", ".svelte-kit", ".vite", "unpackage",
             ".git", ".idea", ".vscode", "__pycache__", ".claude"}
SKIP_FILES = {".DS_Store", "CLAUDE.md", "REQUEST.md"}
CONFIG_NAMES = {
    "Cargo.toml", "Cargo.lock", "build.rs", "package.json", "pnpm-lock.yaml", "package-lock.json", "yarn.lock",
    "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "gradle.properties",
    "gradle-wrapper.properties", "proguard-rules.pro", "AndroidManifest.xml", "tauri.conf.json", "app.json",
    "CHANGELOG.md", "README.md", "manifest.json", "rust-toolchain", "rust-toolchain.toml", "libs.versions.toml", "pnpm-workspace.yaml", ".npmrc",
}
CONFIG_RE = re.compile(r"^(tsconfig.*\.json|vite\.config\.[cm]?[jt]s|tauri\.[a-z]+\.conf\.json)$")
GENERIC = {"lib.rs", "main.rs", "mod.rs", "index.ts", "index.tsx", "index.js", "main.ts", "main.tsx", "main.js",
           "App.tsx", "App.vue", "App.jsx", "build.gradle", "MainActivity.kt", "MainActivity.java", "index.vue"}
TEXT_EXT = {".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".kt", ".kts", ".java", ".swift",
            ".css", ".scss", ".html", ".json", ".toml", ".xml", ".gradle", ".py", ".md", ".yaml", ".yml", ".pro"}


def files_of(root):
    out = {}
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for n in names:
            if n in SKIP_FILES or n.startswith("ref-"):
                continue
            p = os.path.join(d, n)
            if os.path.islink(p):
                continue
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if rel.startswith("requirements/"):
                continue
            out[rel] = p
    return out


def read(p):
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return b""


def is_config(rel):
    name = rel.rsplit("/", 1)[-1]
    return name in CONFIG_NAMES or bool(CONFIG_RE.match(name)) or "/capabilities/" in f"/{rel}"


def error_text(request_path):
    """The change-request part of REQUEST.md (the earlier request is context and may name any file)."""
    t = read(request_path).decode("utf-8", "replace")
    i = t.find("## Change request")
    j = t.find("## Earlier request")
    if i >= 0:
        t = t[i:j if j > i else len(t)]
    return t.replace("\\", "/")


def named(rel, text):
    parts = rel.split("/")
    for k in range(2, len(parts) + 1):  # any path suffix of 2+ segments: src/lib.rs, pages/Settings.tsx
        if "/".join(parts[-k:]) in text:
            return True
    name = parts[-1]
    return name not in GENERIC and re.search(r"(^|[^A-Za-z0-9_.-])" + re.escape(name) + r"($|[^A-Za-z0-9_-])", text) is not None


def changed_lines(a, b):
    la = a.decode("utf-8", "replace").splitlines()
    lb = b.decode("utf-8", "replace").splitlines()
    n = 0
    for line in difflib.unified_diff(la, lb, lineterm="", n=0):
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith(("+", "-")):
            n += 1
    return n


def main():
    if len(sys.argv) != 4:
        print("usage: packfix-guard.py <parent-dir> <work-dir> <REQUEST.md>", file=sys.stderr)
        return 2
    parent, work, req = sys.argv[1:]
    text = error_text(req)
    old, new = files_of(parent), files_of(work)
    problems, lines, touched = [], 0, []
    for rel in sorted(set(old) | set(new)):
        a = read(old[rel]) if rel in old else None
        b = read(new[rel]) if rel in new else None
        if a == b:
            continue
        touched.append(rel)
        if is_config(rel):
            continue
        if b is None:
            problems.append(f"deleted a source file: {rel}")
            continue
        if not named(rel, text):
            problems.append(f"changed a file the compile errors do not name: {rel}")
            continue
        ext = os.path.splitext(rel)[1].lower()
        if ext not in TEXT_EXT:
            problems.append(f"changed a binary file: {rel}")
            continue
        lines += changed_lines(a or b"", b)
    if lines > MAX_LINES:
        problems.append(f"changed {lines} source lines (at most {MAX_LINES} for a compile fix)")
    print("packfix guard: changed " + (", ".join(touched) if touched else "nothing"))
    if not touched:
        problems.append("nothing was changed")
    for p in problems:
        print(f"packfix guard: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
