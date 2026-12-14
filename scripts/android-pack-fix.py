#!/usr/bin/env python3
"""Fixes Android namespaces of the app's own plugin modules before the APK build (pack job only, not written back).

Usage:  python3 scripts/android-pack-fix.py <project-dir>

Two mistakes AI-written Tauri plugins made that fail the whole APK build although the code is fine:
  - a namespace segment that is a Java keyword (2026-12-13: `dev.prompt2app.musicdav.native` ->
    "Namespace ... is not a valid Java package name as 'native' is a Java keyword")
  - the plugin's namespace equal to the app's (tauri.conf.json identifier) -> manifest merger
    "'dev.prompt2app.dualorderguard' is used in multiple modules and/or libraries"
The namespace only names the generated R / BuildConfig classes, not the Kotlin package of the plugin code, so
renaming it is safe for a plugin that does not import its own R class (a Tauri plugin practically never does).
Always exits 0: a fix that cannot be made leaves the build to fail as it would have.
"""
import json
import os
import re
import sys

JAVA_KEYWORDS = set("""
abstract assert boolean break byte case catch char class const continue default do double else enum extends final
finally float for goto if implements import instanceof int interface long native new package private protected public
return short static strictfp super switch synchronized this throw throws transient try void volatile while true false
null
""".split())

NS_RE = re.compile(r'''(\bnamespace\s*=?\s*)(["'])([^"']+)\2''')


def fix_segments(ns):
    out = []
    for seg in ns.split("."):
        seg = re.sub(r"[^A-Za-z0-9_]", "_", seg)
        if not seg:
            continue
        if seg[0].isdigit():
            seg = "_" + seg
        if seg in JAVA_KEYWORDS:
            seg += "_"
        out.append(seg)
    return ".".join(out)


def app_namespace(src):
    for name in ("tauri.conf.json", "tauri.android.conf.json"):
        p = os.path.join(src, name)
        try:
            with open(p, encoding="utf-8") as f:
                ident = json.load(f).get("identifier")
            if ident:
                return fix_segments(ident.replace("-", "_"))
        except Exception:
            pass
    return None


def main():
    src = os.path.join(sys.argv[1], "src-tauri")
    if not os.path.isdir(src):
        return
    app_ns = app_namespace(src)
    seen = set()
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("gen", "target", "node_modules", "build", ".tauri")]
        if os.path.basename(root) != "android":
            continue
        for name in ("build.gradle.kts", "build.gradle"):
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as f:
                text = f.read()
            module = re.sub(r"[^a-z0-9]", "", os.path.basename(os.path.dirname(root)).lower()) or "plugin"

            def repl(m):
                old = m.group(3)
                new = fix_segments(old)
                if new == app_ns or new in seen:
                    new = f"{new}.{module}plugin"
                seen.add(new)
                if new != old:
                    print(f"android-pack-fix: {os.path.relpath(path, sys.argv[1])}: namespace {old} -> {new}")
                return f"{m.group(1)}{m.group(2)}{new}{m.group(2)}"

            fixed = NS_RE.sub(repl, text, count=1)
            if fixed != text:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(fixed)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # never fail the pack for the fixer itself
        print(f"::warning::android-pack-fix: {e}")
