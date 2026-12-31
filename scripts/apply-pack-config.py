#!/usr/bin/env python3
"""打包设置: applies what the user set in the 打包 dialog to a Tauri or native Android source zip, without AI.

Usage:  apply-pack-config.py <source.zip> <slug> <config.json> [<icon image>]

config.json: {"name": "...", "icon": true, "server_url": "https://..."}   (each key optional)
  name  the app's display name: tauri.conf.json productName (installer, window list, Android launcher label) and
        app.json name (what the site shows).
  icon  the picture becomes app-icon.png and every icon is generated from it (`tauri icon` for Tauri, or Pillow
        legacy + adaptive launcher resources for a native Android Gradle project). An opaque picture is an
        edge-to-edge icon: the Android adaptive foreground is made full bleed here as well (tauri icon would
        shrink it into the middle and leave a ring of plain background colour on the launcher), and the
        adaptive background colour is taken from the picture's border. A picture with transparency keeps the
        tauri icon layout on a white background.
  server_url  the app's own server: written to .env.production for the VITE_ variable(s) the front end already reads
        its default server address from, so users do not have to type it in. Nothing in the code is changed.

The zip is rewritten in place (same top folder). Prints one line per change; exits non-zero when nothing could
be applied, so the pack stops instead of shipping the old icon/name the user asked to change.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageStat

ICON = 1024
# Android legacy launcher icon sizes (48 dp at mdpi .. xxxhdpi).
LEGACY = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
# Android adaptive icon foreground sizes (108 dp at mdpi .. xxxhdpi).
FOREGROUND = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}
# The launcher icon as plain PNGs, for app code that draws it (use_plain_icon_in_code).
PLAIN, PLAIN_ROUND = "p2a_ic_launcher_plain", "p2a_ic_launcher_plain_round"
ANDROID_SKIP_DIRS = {"build", ".gradle", ".cxx", "node_modules", "target", ".git"}


class BadImageError(Exception):
    pass


def square_icon(path):
    """The picture centre-cropped to a square, ICON px. Returns (image, opaque)."""
    try:
        im = ImageOps.exif_transpose(Image.open(path))
        im = im.convert("RGBA")
    except Exception as e:
        raise BadImageError(str(e)) from e
    w, h = im.size
    side = min(w, h)
    if side < 1:
        raise BadImageError("empty image")
    im = im.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
    im = im.resize((ICON, ICON), Image.LANCZOS)
    opaque = im.getchannel("A").getextrema()[0] >= 250
    return (im.convert("RGB") if opaque else im), opaque


def border_colour(im):
    """Average colour of the outer 4 % of an opaque icon, as #RRGGBB."""
    s = im.width
    b = max(1, s // 25)
    mask = Image.new("L", im.size, 255)
    ImageDraw.Draw(mask).rectangle([b, b, s - 1 - b, s - 1 - b], fill=0)
    r, g, bl = (int(round(c)) for c in ImageStat.Stat(im.convert("RGB"), mask).mean[:3])
    return f"#{r:02X}{g:02X}{bl:02X}"


def full_bleed_foreground(icon, size):
    """Adaptive foreground: the launcher shows the middle 72 of 108 dp. The icon fills slightly more than that
    (no ring of background colour under any mask shape); the outer band is a blurred extension of it."""
    canvas = icon.resize((size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(max(2, size // 24)))
    inner = round(size * 300 / 432)
    fg = icon.resize((inner, inner), Image.LANCZOS)
    mask = Image.new("L", (inner, inner), 0)
    d = ImageDraw.Draw(mask)
    feather = max(2, inner // 30)
    for i in range(feather):
        d.rectangle([i, i, inner - 1 - i, inner - 1 - i], outline=int(255 * (i + 1) / feather))
    d.rectangle([feather, feather, inner - 1 - feather, inner - 1 - feather], fill=255)
    off = (size - inner) // 2
    canvas.paste(fg, (off, off), mask)
    return canvas


def transparent_foreground(icon, size):
    """Adaptive foreground for an icon with transparency: centered inside the 66 % safe zone."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = round(size * 66 / 108)
    fg = icon.convert("RGBA").resize((inner, inner), Image.LANCZOS)
    off = (size - inner) // 2
    canvas.paste(fg, (off, off), fg)
    return canvas


def circle_icon(icon, size):
    """Circular-masked legacy round launcher icon."""
    im = icon.convert("RGBA").resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def tauri_cli_spec(root):
    """npx package spec matching the project's @tauri-apps/cli major (2 when unknown)."""
    try:
        pkg = json.load(open(os.path.join(root, "package.json"), encoding="utf-8"))
        v = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}.get("@tauri-apps/cli", "")
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", v)
        if m:
            return f"@tauri-apps/cli@{m.group(0)}"
    except (OSError, ValueError):
        pass
    return "@tauri-apps/cli@2"


def is_native_android(root):
    return (
        os.path.isfile(os.path.join(root, "gradlew"))
        and (
            os.path.isfile(os.path.join(root, "settings.gradle"))
            or os.path.isfile(os.path.join(root, "settings.gradle.kts"))
        )
    )


def find_native_android_manifest(root):
    """Locate the application module's src/main/AndroidManifest.xml."""
    candidates = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in ANDROID_SKIP_DIRS)
        if "AndroidManifest.xml" not in files:
            continue
        full = os.path.join(dirpath, "AndroidManifest.xml")
        rel = os.path.relpath(full, root).replace(os.sep, "/")
        if not (rel == "AndroidManifest.xml" or rel.endswith("/src/main/AndroidManifest.xml") or rel == "src/main/AndroidManifest.xml"):
            continue
        try:
            text = open(full, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        has_launcher = "android.intent.category.LAUNCHER" in text
        is_app_mod = rel == "app/src/main/AndroidManifest.xml"
        candidates.append((0 if has_launcher else 1, 0 if is_app_mod else 1, len(rel), full))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][3]


def parse_manifest_icons(manifest_path):
    """Extract (res_type, res_name) for android:icon and android:roundIcon from <application>."""
    text = open(manifest_path, encoding="utf-8", errors="replace").read()
    m_app = re.search(r"<application\b[^>]*>", text, re.S)
    tag = m_app.group(0) if m_app else text
    m_icon = re.search(r'\bandroid:icon\s*=\s*["\']@(mipmap|drawable)/([A-Za-z0-9_]+)["\']', tag)
    m_round = re.search(r'\bandroid:roundIcon\s*=\s*["\']@(mipmap|drawable)/([A-Za-z0-9_]+)["\']', tag)
    icon_ref = (m_icon.group(1), m_icon.group(2)) if m_icon else ("mipmap", "ic_launcher")
    round_ref = (m_round.group(1), m_round.group(2)) if m_round else None
    return icon_ref, round_ref


def same_res_name(filename, res_name):
    base, ext = os.path.splitext(filename)
    if base == res_name and ext:
        return True
    return filename == f"{res_name}.9.png"


def has_resource(res_dir, res_type, res_name):
    if not os.path.isdir(res_dir):
        return False
    for entry in os.listdir(res_dir):
        if entry != res_type and not entry.startswith(f"{res_type}-"):
            continue
        sub = os.path.join(res_dir, entry)
        if not os.path.isdir(sub):
            continue
        for fn in os.listdir(sub):
            if same_res_name(fn, res_name):
                return True
    return False


def replace_resource_icon(res_dir, res_type, res_name, icon, is_round=False):
    """Replace all configuration variants of <res_type>/<res_name> with legacy PNGs + v26 adaptive icon XML."""
    if os.path.isdir(res_dir):
        for entry in os.listdir(res_dir):
            if entry != res_type and not entry.startswith(f"{res_type}-"):
                continue
            sub = os.path.join(res_dir, entry)
            if not os.path.isdir(sub):
                continue
            for fn in os.listdir(sub):
                if same_res_name(fn, res_name):
                    os.remove(os.path.join(sub, fn))
    for density, size in LEGACY.items():
        d = os.path.join(res_dir, f"{res_type}-{density}")
        os.makedirs(d, exist_ok=True)
        img = circle_icon(icon, size) if is_round else icon.resize((size, size), Image.LANCZOS)
        img.save(os.path.join(d, f"{res_name}.png"), optimize=True)
    anydpi = os.path.join(res_dir, f"{res_type}-anydpi-v26")
    os.makedirs(anydpi, exist_ok=True)
    with open(os.path.join(anydpi, f"{res_name}.xml"), "w", encoding="utf-8") as f:
        f.write(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '  <background android:drawable="@color/p2a_ic_launcher_bg" />\n'
            '  <foreground android:drawable="@mipmap/p2a_ic_launcher_fg" />\n'
            '</adaptive-icon>\n'
        )


def use_plain_icon_in_code(module_dir, refs, res_dir, icon):
    """Points Kotlin / Java code that shows the launcher icon itself at a plain PNG copy of it.

    The launcher icon becomes an adaptive icon (XML) here. Compose painterResource() and BitmapFactory cannot read
    one: the build passes, and the app crashes the moment that screen opens (2026-12-31: an app whose first screen
    showed its icon did not start any more after its icon was changed). refs: [(res_type, res_name, is_round)].
    Returns the changed files."""
    changed, used = [], set()
    src = os.path.join(module_dir, "src")
    for dirpath, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in ANDROID_SKIP_DIRS)
        for f in sorted(files):
            if not f.endswith((".kt", ".java")):
                continue
            path = os.path.join(dirpath, f)
            with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:
                text = fh.read()
            new = text
            for res_type, res_name, is_round in refs:
                plain = PLAIN_ROUND if is_round else PLAIN
                # R.mipmap.ic_launcher, also com.example.R.mipmap.ic_launcher; not android.R and not ic_launcher_round.
                new, n = re.subn(rf"(?<![\w])(?<!android\.)R\.{res_type}\.{res_name}(?!\w)", f"R.mipmap.{plain}", new)
                if n:
                    used.add(is_round)
            if new != text:
                with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
                    fh.write(new)
                changed.append(os.path.relpath(path, module_dir).replace(os.sep, "/"))
    # Copies an earlier 打包设置 made are refreshed too: the code already points at them.
    for is_round, name in ((False, PLAIN), (True, PLAIN_ROUND)):
        if is_round in used or has_resource(res_dir, "mipmap", name):
            for density, size in LEGACY.items():
                d = os.path.join(res_dir, f"mipmap-{density}")
                os.makedirs(d, exist_ok=True)
                img = circle_icon(icon, size) if is_round else icon.resize((size, size), Image.LANCZOS)
                img.save(os.path.join(d, f"{name}.png"), optimize=True)
    return changed


def apply_icon_native_android(root, picture):
    manifest = find_native_android_manifest(root)
    if not manifest:
        print("::error::unsupported-project: native Android project has no AndroidManifest.xml")
        return False
    res_dir = os.path.join(os.path.dirname(manifest), "res")
    os.makedirs(res_dir, exist_ok=True)
    icon, opaque = square_icon(picture)
    icon.save(os.path.join(root, "app-icon.png"), optimize=True)

    icon_ref, round_ref = parse_manifest_icons(manifest)
    if round_ref is None and icon_ref == ("mipmap", "ic_launcher") and has_resource(res_dir, "mipmap", "ic_launcher_round"):
        round_ref = ("mipmap", "ic_launcher_round")

    colour = border_colour(icon) if opaque else "#FFFFFF"
    for density, size in FOREGROUND.items():
        d = os.path.join(res_dir, f"mipmap-{density}")
        os.makedirs(d, exist_ok=True)
        fg = full_bleed_foreground(icon, size) if opaque else transparent_foreground(icon, size)
        fg.save(os.path.join(d, "p2a_ic_launcher_fg.png"), optimize=True)
    values = os.path.join(res_dir, "values")
    os.makedirs(values, exist_ok=True)
    with open(os.path.join(values, "p2a_ic_launcher_bg.xml"), "w", encoding="utf-8") as f:
        f.write(
            '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
            f'  <color name="p2a_ic_launcher_bg">{colour}</color>\n</resources>\n'
        )

    replace_resource_icon(res_dir, icon_ref[0], icon_ref[1], icon, is_round=False)
    if round_ref and round_ref != icon_ref:
        replace_resource_icon(res_dir, round_ref[0], round_ref[1], icon, is_round=True)
    refs = [(*icon_ref, False)] + ([(*round_ref, True)] if round_ref and round_ref != icon_ref else [])
    module_dir = os.path.dirname(os.path.dirname(os.path.dirname(manifest)))
    changed = use_plain_icon_in_code(module_dir, refs, res_dir, icon)
    if changed:
        print(f"icon: the app's own screens show a plain PNG of the new icon ({', '.join(changed)})")

    rel_res = os.path.relpath(res_dir, root).replace(os.sep, "/")
    print(
        f"icon: native Android launcher icon updated ({rel_res}: {icon_ref[0]}/{icon_ref[1]}, "
        f"{'edge to edge' if opaque else 'transparent, white background'})"
    )
    return True


def apply_icon(root, picture):
    if os.path.isfile(os.path.join(root, "src-tauri", "tauri.conf.json")):
        icon, opaque = square_icon(picture)
        icon.save(os.path.join(root, "app-icon.png"), optimize=True)
        subprocess.run(["npx", "--yes", tauri_cli_spec(root), "icon", "app-icon.png"], cwd=root, check=True,
                       stdout=subprocess.DEVNULL)
        android = os.path.join(root, "src-tauri", "icons", "android")
        if os.path.isdir(android):
            colour = "#FFFFFF"
            if opaque:
                colour = border_colour(icon)
                for density, size in FOREGROUND.items():
                    d = os.path.join(android, f"mipmap-{density}")
                    if os.path.isdir(d):
                        full_bleed_foreground(icon, size).save(os.path.join(d, "ic_launcher_foreground.png"), optimize=True)
            values = os.path.join(android, "values")
            os.makedirs(values, exist_ok=True)
            with open(os.path.join(values, "ic_launcher_background.xml"), "w", encoding="utf-8") as f:
                f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
                        f'  <color name="ic_launcher_background">{colour}</color>\n</resources>\n')
        print(f"icon: app-icon.png and all icons regenerated ({'edge to edge' if opaque else 'transparent, white background'})")
        return True
    if is_native_android(root):
        done = apply_icon_native_android(root, picture)
        # Its Windows / Mac version (desktop/, a Tauri project) gets the same icon.
        desktop = os.path.join(root, "desktop")
        if done and os.path.isfile(os.path.join(desktop, "src-tauri", "tauri.conf.json")):
            return apply_icon(desktop, picture)
        return done
    print("::error::unsupported-project: neither a Tauri project nor a native Android project")
    return False


def set_json_key(path, key, value):
    """Sets one top-level string key, keeping the rest of the file as it is (indent and order)."""
    text = open(path, encoding="utf-8").read()
    data = json.loads(text)
    data[key] = value
    indent = 2
    m = re.search(r'\n([ \t]+)"', text)
    if m:
        indent = m.group(1) if "\t" in m.group(1) else len(m.group(1))
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=indent) + ("\n" if text.endswith("\n") else ""))


def apply_name(root, name):
    done = False
    for conf in (os.path.join(root, "src-tauri", "tauri.conf.json"), os.path.join(root, "desktop", "src-tauri", "tauri.conf.json")):
        if os.path.isfile(conf):
            set_json_key(conf, "productName", name)
            done = True
    appjson = os.path.join(root, "app.json")
    if os.path.isfile(appjson):
        set_json_key(appjson, "name", name)
        done = True
    print(f"name: {name}" if done else "name: no tauri.conf.json or app.json, skipped")
    return done


SERVER_VAR = re.compile(r"\bimport\.meta\.env\.(VITE_\w*(?:PLATFORM|SERVER|API)\w*(?:URL|BASE|HOST|ORIGIN))\b")


def apply_server_url(root, url):
    """Sets the default server address of a Tauri app's front end (the folder that has package.json and src/)."""
    if not os.path.isfile(os.path.join(root, "src-tauri", "tauri.conf.json")):
        print("::error::no-server-setting: not a Tauri project")
        return False
    names = set()
    for dirpath, dirs, files in os.walk(os.path.join(root, "src")):
        dirs[:] = [d for d in dirs if d != "node_modules"]
        for f in files:
            if f.endswith((".ts", ".js", ".vue", ".tsx", ".jsx")):
                names.update(SERVER_VAR.findall(open(os.path.join(dirpath, f), encoding="utf-8", errors="replace").read()))
    if not names:
        print("::error::no-server-setting: the front end reads no VITE_ server address")
        return False
    path = os.path.join(root, ".env.production")
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.isfile(path) else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() not in names]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines + [f"{n}={url}" for n in sorted(names)]) + "\n")
    print(f"server_url: {', '.join(sorted(names))}")
    return True


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    zip_path, slug, cfg_path = sys.argv[1:4]
    picture = sys.argv[4] if len(sys.argv) > 4 else ""
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    name = str(cfg.get("name") or "").strip()
    if name and (len(name) > 30 or re.search(r"[\x00-\x1f<>\"\\]", name)):
        print("::error::app name rejected")
        return 1
    server_url = str(cfg.get("server_url") or "").strip()
    if server_url and not re.fullmatch(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+(:\d{1,5})?", server_url):
        print("::error::server_url rejected")
        return 1
    want_icon = bool(cfg.get("icon"))
    if want_icon and not (picture and os.path.isfile(picture)):
        print("::error::icon requested but the picture was not downloaded")
        return 1

    if not name and not want_icon and not server_url:
        print("nothing to apply")
        return 0
    work = tempfile.mkdtemp()
    try:
        modes = {}
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                n = info.filename
                if n.startswith("/") or ".." in n.split("/"):
                    print("::error::unsafe path in source.zip")
                    return 1
                mode = (info.external_attr >> 16) & 0o777
                if mode and not info.is_dir():
                    modes[n] = mode
            z.extractall(work)
        for n, mode in modes.items():
            full = os.path.join(work, n)
            if os.path.isfile(full) and not os.path.islink(full):
                os.chmod(full, mode | 0o600)
        root = os.path.join(work, slug)
        changed = []
        if name and apply_name(root, name):
            changed.append("name")
        if want_icon:
            try:
                if apply_icon(root, picture):
                    changed.append("icon")
            except BadImageError as e:
                print(f"::error::bad-image: {e}")
                return 1
        if server_url and apply_server_url(root, server_url):
            changed.append("server_url")
        if (name and "name" not in changed) or (want_icon and "icon" not in changed) or (server_url and "server_url" not in changed):
            print("::error::could not apply every setting")
            return 1
        out = zip_path + ".new"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for dirpath, _, files in os.walk(root):
                for f in sorted(files):
                    full = os.path.join(dirpath, f)
                    z.write(full, os.path.relpath(full, work))
        os.replace(out, zip_path)
        print("applied: " + ", ".join(changed))
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
