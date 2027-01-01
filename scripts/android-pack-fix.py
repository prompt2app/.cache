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

And one of the generated shell (2026-12-29): an app with a dark-only theme kit (app-premium, app-aurora, app-neon) on a
phone in light mode got black clock and battery icons on its near-black page. Its MainActivity asks for light icons.
Also of the shell (2027-01-01): the keyboard covered the inputs at the bottom of the page (a rename sheet, a chat box).
The app draws edge to edge, where Android no longer shrinks the window for the keyboard, and the page is not told either
(seen with WebView 133: no visualViewport change, `interactive-widget` ignored). MainActivity shrinks the web view.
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


# Theme kits (templates/themes) are copied to src/theme.css unchanged; a dark-only one has no light/dark switch.
EDGE = "    enableEdgeToEdge()\n"
EDGE_DARK = """    enableEdgeToEdge(
      androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
      androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT))
"""


def dark_system_bars(project):
    try:
        with open(os.path.join(project, "src", "theme.css"), encoding="utf-8") as f:
            css = f.read()
    except OSError:
        return
    if "Prompt2App 界面主题" not in css or "prefers-color-scheme" in css or not re.search(r"color-scheme:\s*dark\s*;", css):
        return
    for root, _, files in os.walk(os.path.join(project, "src-tauri", "gen", "android", "app", "src", "main", "java")):
        if "MainActivity.kt" not in files:
            continue
        path = os.path.join(root, "MainActivity.kt")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if text.count(EDGE) == 1:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace(EDGE, EDGE_DARK))
            print("android-pack-fix: dark-only theme, light status bar icons")


# The keyboard inset is taken out of what the web view gets, so that a WebView that does handle it cannot do it twice;
# the navigation bar's bottom inset too while the keyboard covers that bar (env(safe-area-inset-bottom) would leave a gap).
# ADJUST_RESIZE: below Android 11 the keyboard's height is only reported in this mode.
CREATE = "    super.onCreate(savedInstanceState)\n"
KEYBOARD = """    // Added by the factory: the page ends above the keyboard.
    @Suppress("DEPRECATION")
    window.setSoftInputMode(android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
    androidx.core.view.ViewCompat.setOnApplyWindowInsetsListener(findViewById(android.R.id.content)) { view, insets ->
      val ime = androidx.core.view.WindowInsetsCompat.Type.ime()
      val bottom = insets.getInsets(ime).bottom
      if (view.paddingBottom != bottom) view.setPadding(0, 0, 0, bottom)
      if (bottom == 0) insets else {
        val builder = androidx.core.view.WindowInsetsCompat.Builder(insets)
          .setInsets(ime, androidx.core.graphics.Insets.NONE)
        val bars = androidx.core.view.WindowInsetsCompat.Type.navigationBars()
        val nav = insets.getInsets(bars)
        builder.setInsets(bars, androidx.core.graphics.Insets.of(nav.left, nav.top, nav.right, 0)).build()
      }
    }
"""


def keyboard_resize(project):
    for root, _, files in os.walk(os.path.join(project, "src-tauri", "gen", "android", "app", "src", "main", "java")):
        if "MainActivity.kt" not in files:
            continue
        path = os.path.join(root, "MainActivity.kt")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if text.count(CREATE) == 1 and "setOnApplyWindowInsetsListener" not in text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace(CREATE, CREATE + KEYBOARD))
            print("android-pack-fix: the page shrinks for the keyboard")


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
    for fix in (main, lambda: dark_system_bars(sys.argv[1]), lambda: keyboard_resize(sys.argv[1])):
        try:
            fix()
        except Exception as e:  # never fail the pack for the fixer itself
            print(f"::warning::android-pack-fix: {e}")
