#!/usr/bin/env python3
"""Collects the installers and source zip, stores them in the site's private storage (scripts/store.py; the
GitHub release job-<id> only as a fallback),
and reports the final state to the prompt2app Worker through scripts/callback.sh.

Runs at the end of the build-app workflow. Partial success is normal: if one platform
failed, the other installers and the source are still published and reported.

Environment:
  JOB_ID, SLUG, PLATFORMS (csv of requested platforms)
  WINDOWS_RESULT / MACOS_RESULT / ANDROID_RESULT / WEB_RESULT (needs.<job>.result: success|failure|cancelled|skipped).
  The web job builds both uni-app targets; a target counts as ok only if its zip artifact exists.
  GITHUB_REPOSITORY, GH_TOKEN (used by the gh CLI)
  ARTIFACT_DIR (default: artifacts, filled by actions/download-artifact)
  MODE ("rebuild": PLATFORMS lists only the recompiled platforms; the source zip already is in the
       release and is not uploaded again, unless PACK_CHANGED=true (打包设置 changed the icon / name); the done callback says rebuild=true so the Worker merges;
       "revise": only the code changed; windows/macos/android/mini-program did not build on purpose and are
       reported "unbuilt" (the user packages them later); the H5 website is built for the online preview)
"""
import json
import os
import time
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import store

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = Path(os.environ.get("ARTIFACT_DIR", "artifacts"))
OUT = Path("dist-release")
RESULT_VARS = {"windows": "WINDOWS_RESULT", "macos": "MACOS_RESULT", "android": "ANDROID_RESULT", "h5": "WEB_RESULT", "weixin": "WEB_RESULT"}
LABELS = {"windows": "Windows", "macos": "Mac", "android": "安卓", "h5": "网站（PC + 手机）", "weixin": "微信小程序"}
PLATFORM_ORDER = ("windows", "macos", "android", "h5", "weixin")
DESKTOP = ("windows", "macos", "android")  # installers: not built by a revise run

# (artifact folder, file glob, friendly suffix, file kind for the Worker)
RULES = {
    "windows": [
        ("bin-windows", "*-setup.exe", "windows-x64-setup.exe", "windows-setup"),
        ("bin-windows", "*.msi", "windows-x64.msi", "windows-msi"),
        ("bin-windows", "*-windows-portable.zip", "windows-portable.zip", "windows-portable"),
    ],
    "macos": [("bin-macos", "*.dmg", "macos-universal.dmg", "macos-dmg")],
    "android": [("bin-android", "*.apk", "android.apk", "android-apk")],
    "h5": [("bin-h5", "*-h5.zip", "h5.zip", "h5-zip")],
    "weixin": [("bin-weixin", "*-weixin-miniprogram.zip", "weixin-miniprogram.zip", "weixin-zip")],
}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, **kw)


def read_meta(source_zip, slug):
    """Returns (app.json dict, version) from the source zip without extracting it.

    The version comes from the Tauri config when there is one, else from app.json ("version"), else 1.0.0.
    """
    with zipfile.ZipFile(source_zip) as z:
        names = z.namelist()
        app_name = next((n for n in names if n.count("/") == 1 and n.endswith("/app.json")), None)
        conf_name = next((n for n in names if n.endswith("src-tauri/tauri.conf.json") and n.count("/") == 2), None)
        if not app_name:
            raise RuntimeError("app.json missing from source.zip")
        app = json.loads(z.read(app_name).decode("utf-8"))
        version = str(app.get("version") or "1.0.0")
        if conf_name:
            version = json.loads(z.read(conf_name).decode("utf-8")).get("version") or version
    return app, version


def whats_new(source_zip, version):
    """The top entry of the app's CHANGELOG.md when it is this version's: up to five plain lines for the 新版提醒 of installed
    apps (the site's src/appupdate.js). Empty when there is none."""
    try:
        with zipfile.ZipFile(source_zip) as z:
            name = next((n for n in z.namelist() if n.count("/") == 1 and n.endswith("/CHANGELOG.md")), None)
            text = z.read(name).decode("utf-8", "replace") if name else ""
    except (OSError, zipfile.BadZipFile):
        return ""
    m = re.search(r"^##[ \t]+([^\n]*)\n(.*?)(?=^##[ \t]|\Z)", text, re.M | re.S)
    if not m or not re.search(r"(?<![\d.])" + re.escape(version) + r"(?![\d.])", m.group(1)):
        return ""
    lines = []
    for line in m.group(2).splitlines():
        if re.match(r"(?:[-*+]|\d+[.)])[ \t]+", line):  # top-level items only: no headings, no details below them
            line = re.sub(r"^(?:[-*+]|\d+[.)])[ \t]+", "", line)
            line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
            line = re.sub(r"\*\*|__|`", "", line).strip()
            if line:
                lines.append("· " + (line if len(line) <= 70 else line[:69] + "…"))
    return "\n".join(lines[:5])


def extract_icon(source_zip, slug, version):
    """Copies the app's icon out of the source zip as <slug>-<version>-icon.png (shown on the result page).

    Looks at the Tauri icon source first, then the uni-app logo, Tauri's generated icons, then a native Android launcher icon
    (res/mipmap-*/ic_launcher*.png, largest density). Returns the file entry or None.
    """
    with zipfile.ZipFile(source_zip) as z:
        names = {n.split("/", 1)[1] if "/" in n else n: n for n in z.namelist()}
        # app-icon.png can be over the size limit: Tauri's own 512 px icon then.
        rels = ["app-icon.png", "src-tauri/app-icon.png", "uniapp/src/static/logo.png",
                "src-tauri/icons/icon.png", "src-tauri/icons/Square310x310Logo.png"]
        # Native Android: the launcher icon, largest density first.
        dens = ["xxxhdpi", "xxhdpi", "xhdpi", "hdpi", "mdpi"]
        for d in dens:
            for base in ("ic_launcher.png", "ic_launcher_round.png", "ic_launcher_foreground.png"):
                rels += sorted(r for r in names if r.endswith(f"/res/mipmap-{d}/{base}") and "/build/" not in r)
        for rel in rels:
            if rel in names:
                data = z.read(names[rel])
                if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) <= 1_500_000:
                    name = f"{slug}-{version}-icon.png"
                    (OUT / name).write_bytes(data)
                    return {"name": name, "kind": "icon", "platform": "", "size": len(data)}
    return None


def collect_ppt(slug, version):
    """PPT jobs (app_kind=ppt): the deck, its PDF and one JPG per slide (artifact bin-ppt, scripts/ppt-render.sh)."""
    src = ARTIFACTS / "bin-ppt"
    if not src.is_dir():
        return []
    found = []
    for name, out, kind in (("deck.pptx", f"{slug}-{version}.pptx", "pptx"), ("deck.pdf", f"{slug}-{version}.pdf", "pdf")):
        if (src / name).is_file():
            shutil.copy2(src / name, OUT / out)
            found.append({"name": out, "kind": kind, "platform": "", "size": (src / name).stat().st_size})
    for i, f in enumerate(sorted(src.glob("slide-*.jpg"))[:40], 1):
        out = f"{slug}-{version}-slide-{i:02d}.jpg"
        shutil.copy2(f, OUT / out)
        found.append({"name": out, "kind": "slide", "platform": "", "size": f.stat().st_size})
    return found


def collect_doc(slug, version):
    """Document jobs (app_kind=doc): the .docx, its PDF, the first pages as JPGs and CHANGES.md (artifact bin-doc)."""
    src = ARTIFACTS / "bin-doc"
    if not src.is_dir():
        return []
    found = []
    for name, out, kind in (("doc.docx", f"{slug}-{version}.docx", "docx"), ("deck.pdf", f"{slug}-{version}.pdf", "pdf"),
                            ("CHANGES.md", f"{slug}-{version}-changes.md", "changes")):
        if (src / name).is_file():
            shutil.copy2(src / name, OUT / out)
            found.append({"name": out, "kind": kind, "platform": "", "size": (src / name).stat().st_size})
    for i, f in enumerate(sorted(src.glob("slide-*.jpg"))[:40], 1):
        out = f"{slug}-{version}-page-{i:02d}.jpg"
        shutil.copy2(f, OUT / out)
        found.append({"name": out, "kind": "slide", "platform": "", "size": f.stat().st_size})
    return found


def collect_video(slug, version):
    """AI生剧 jobs (app_kind=video): the final mp4, its poster, one keyframe JPG per shot and the script (artifact
    bin-video). Keyframes are kind "slide" so the result page shows them like PPT slides."""
    src = ARTIFACTS / "bin-video"
    if not src.is_dir():
        return []
    found = []
    for name, out, kind in (("final.mp4", f"{slug}-{version}.mp4", "mp4"), ("poster.jpg", f"{slug}-{version}-poster.jpg", "poster"),
                            ("script.md", f"{slug}-{version}-script.md", "script")):
        if (src / name).is_file() and (src / name).stat().st_size > 0:
            shutil.copy2(src / name, OUT / out)
            found.append({"name": out, "kind": kind, "platform": "", "size": (src / name).stat().st_size})
    # Shot ids are two digits plus an optional letter for an inserted shot (03a comes after 03, before 04).
    shots = sorted(((int(m.group(1)), m.group(2)), f) for f in src.glob("shot-*.jpg")
                   if (m := re.fullmatch(r"([0-9]{1,3})([a-z]?)", f.stem[5:])))
    for (n, sfx), f in shots[:40]:  # the shot id is kept (shot-03 is 「第 3 镜」)
        out = f"{slug}-{version}-shot-{n:02d}{sfx}.jpg"
        shutil.copy2(f, OUT / out)
        found.append({"name": out, "kind": "slide", "platform": "", "size": f.stat().st_size})
    return found


def is_native_android(source_zip):
    """A native Android project (Gradle at the app root, no Tauri): only the APK can be built from it."""
    with zipfile.ZipFile(source_zip) as z:
        names = set(z.namelist())
    app_json = next((n for n in names if n.count("/") == 1 and n.endswith("/app.json")), "")
    top = app_json[: -len("app.json")]
    has = lambda rel: top + rel in names
    return bool(top) and has("gradlew") and (has("settings.gradle") or has("settings.gradle.kts")) and not has("src-tauri/tauri.conf.json")


def project_parts(source_zip):
    """Platforms besides Android that a native Android project has a project for: desktop/ (Tauri), uniapp/."""
    with zipfile.ZipFile(source_zip) as z:
        names = set(z.namelist())
    app_json = next((n for n in names if n.count("/") == 1 and n.endswith("/app.json")), "")
    top = app_json[: -len("app.json")]
    parts = set()
    if top and top + "desktop/src-tauri/tauri.conf.json" in names:
        parts |= {"windows", "macos"}
    if top and top + "uniapp/package.json" in names:
        parts |= {"h5", "weixin"}
    return parts


def android_only(source_zip):
    """No Windows / Mac build can come out of it: the workflow asks for no runner."""
    return is_native_android(source_zip) and "windows" not in project_parts(source_zip)


def platform_outcome(platform, result):
    if result == "skipped":
        return "skipped"
    return "ok" if result == "success" else "failed"


def pet_metadata(app):
    """Older Android projects predate the explicit artwork descriptor."""
    if isinstance(app.get("petPreview"), dict) and app["petPreview"].get("idle"):
        return True
    text = " ".join(str(app.get(k, "")) for k in ("name", "tagline", "description", "features"))
    return bool(re.search(r"桌宠|桌面宠物|デスクトップペット|\b(?:desktop|floating|screen) pet\b", text, re.I))


def default_pet_art(z, top):
    # No guesses from arbitrary pictures, user uploads, launcher icons or alternate characters.
    manifest = f"{top}/app/src/main/AndroidManifest.xml"
    if manifest not in z.namelist() or z.getinfo(manifest).file_size > 256 * 1024:
        return None
    if b"android.permission.SYSTEM_ALERT_WINDOW" not in z.read(manifest):
        return None
    pattern = re.compile(r"app/src/main/(?:res/drawable(?:-nodpi)?|assets)/(?:character|pet_idle|pet_default|pet)\.(?:png|webp|gif|jpe?g)")
    matches = {n[len(top)+1:] for n in z.namelist() if n.startswith(top + "/") and pattern.fullmatch(n[len(top)+1:])}
    return matches.pop() if len(matches) == 1 else None


def pet_preview(source, app, slug, version):
    """Optional native preview. Only copy declared Android images, never project HTML or scripts."""
    if not pet_metadata(app) or not is_native_android(source):
        return []
    name = f"{slug}-{version}-pet-web-preview.zip"
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,160}", name):
        return []
    try:
        images = {}
        with zipfile.ZipFile(source) as z:
            top = next(n.split("/")[0] for n in z.namelist() if n.count("/") == 1 and n.endswith("/app.json"))
            spec = app.get("petPreview")
            if not isinstance(spec, dict) or not spec.get("idle"):
                spec = {"idle": default_pet_art(z, top)}
            for action in ("idle", "tap", "feed", "talk"):
                path = spec.get(action)
                if not isinstance(path, str) or not re.fullmatch(
                        r"[\w-]+/src/main/(?:res/(?:drawable|raw)[\w-]*|assets)/(?:[\w-]+/)*[\w-]+\.(?:png|webp|gif|jpg|jpeg)", path):
                    continue
                try:
                    entry = z.getinfo(f"{top}/{path}")
                except KeyError:
                    continue
                if not 0 < entry.file_size <= 2 * 1024 * 1024:
                    continue
                data = z.read(entry)
                if data.startswith((b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"\xff\xd8\xff")) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
                    images[action] = (action + Path(path).suffix, data)
        if "idle" not in images:
            return []
        html = (ROOT / "scripts/pet-preview.html").read_text(encoding="utf-8")
        html = html.replace("/*ASSETS*/{}", json.dumps({k: v[0] for k, v in images.items()}))
        with zipfile.ZipFile(OUT / name, "w", zipfile.ZIP_DEFLATED) as out:
            out.writestr("index.html", html)
            for filename, data in images.values():
                out.writestr(filename, data)
        return [{"name": name, "kind": "web-preview", "platform": "", "size": (OUT / name).stat().st_size}]
    except (KeyError, OSError, RuntimeError, zipfile.BadZipFile):
        print("::warning::pet preview unavailable")
        return []


def preview_fits(path):
    """Can the site show this website zip in the online preview? Its limits (src/sites.js: MAX_ZIP_BYTES, MAX_SITE_BYTES,
    MAX_FILES): over them the preview would be an error page or lack files."""
    mb = 1024 * 1024
    with zipfile.ZipFile(path) as z:
        files = [i for i in z.infolist() if not i.is_dir()]
    return Path(path).stat().st_size <= 40 * mb and sum(i.file_size for i in files) <= 80 * mb and len(files) <= 3000


def preview_too_big(files, folder, web):
    """Is the website the online preview would show (the H5 site, else the web preview: zips in `web`) over its limits?"""
    try:
        return any(not preview_fits(p) for p in [Path(folder) / f["name"] for f in files if f["kind"] == "h5-zip"] or web)
    except (OSError, zipfile.BadZipFile):
        return False


def collect_web_preview(slug, version):
    """Tauri apps: the front end built for the browser (artifact bin-webpreview, job webpreview). Shown in the /app/
    page's online preview only (the Worker keeps it out of the download lists); no platform status."""
    found = []
    for src in sorted((ARTIFACTS / "bin-webpreview").glob("*-web-preview.zip"))[:1]:
        if not preview_fits(src):
            continue
        name = f"{slug}-{version}-web-preview.zip"
        shutil.copy2(src, OUT / name)
        found.append({"name": name, "kind": "web-preview", "platform": "", "size": src.stat().st_size})
    return found


def collect(platform, slug, version):
    """Copies the platform's installers into OUT under friendly names."""
    found = []
    for folder, pattern, suffix, kind in RULES[platform]:
        for src in sorted((ARTIFACTS / folder).glob(pattern)):
            name = f"{slug}-{version}-{suffix}"
            shutil.copy2(src, OUT / name)
            found.append({"name": name, "kind": kind, "platform": platform, "size": src.stat().st_size})
    return found


def publish_release(job_id, slug, version, names):
    """Stores the files in the site's private storage (scripts/store.py), once more after a pause when that fails.
    Never in a public release: the run fails instead."""
    tag = f"job-{job_id}"
    paths = [str(OUT / n) for n in names]
    if not paths or store.put(tag, paths):
        return
    time.sleep(60)
    if store.put(tag, paths):
        return
    raise SystemExit("::error::private storage failed")


def report(body):
    # The body goes through scripts/callback.sh so every update is signed the same way.
    subprocess.run([str(ROOT / "scripts" / "callback.sh"), json.dumps(body, ensure_ascii=False)], check=False)


def main():
    job_id = os.environ["JOB_ID"]
    slug = os.environ.get("SLUG") or "app"
    requested = [p for p in os.environ.get("PLATFORMS", "").split(",") if p in RULES]

    source = ARTIFACTS / "source" / "source.zip"
    if not source.exists():
        report({"status": "failed", "message": "源码包没有生成成功"})
        return 1
    app, version = read_meta(source, slug)
    app["whats_new"] = whats_new(source, version)
    slug = "".join(c for c in (app.get("slug") or slug).lower() if c.isalnum() or c == "-")[:60] or slug

    OUT.mkdir(exist_ok=True)
    shutil.copy2(source, OUT / f"{slug}-{version}-source.zip")
    files = [{"name": f"{slug}-{version}-source.zip", "kind": "source-zip", "platform": "", "size": source.stat().st_size}]

    icon = extract_icon(source, slug, version)
    if icon:
        files.append(icon)
    deck = collect_ppt(slug, version)
    if (ARTIFACTS / "bin-ppt").is_dir() and not any(f["kind"] == "pptx" for f in deck):
        report({"status": "failed", "message": "PPT 文件没有生成成功"})
        return 1
    files.extend(deck)
    doc = collect_doc(slug, version)
    if (ARTIFACTS / "bin-doc").is_dir() and not any(f["kind"] == "docx" for f in doc):
        report({"status": "failed", "message": "文档没有生成成功"})
        return 1
    files.extend(doc)
    video = collect_video(slug, version)
    if (ARTIFACTS / "bin-video").is_dir() and not any(f["kind"] == "mp4" for f in video):
        report({"status": "failed", "message": "短剧视频没有生成成功"})
        return 1
    files.extend(video)
    files.extend(collect_web_preview(slug, version))

    mode = os.environ.get("MODE", "")
    native = is_native_android(source)
    parts = project_parts(source) if native else set()
    if native:
        files.extend(pet_preview(source, app, slug, version))
    platform_status = {}
    not_native = []
    for platform in PLATFORM_ORDER:
        if platform not in requested:
            continue
        if native and platform != "android" and platform not in parts:  # the windows / macos / web jobs skip their builds for these
            platform_status[platform] = "skipped"
            not_native.append(platform)
            continue
        if mode == "revise" and platform != "h5":  # 修改 only changes code (plus the H5 site for the preview); the rest waits for 打包
            platform_status[platform] = "unbuilt"
            continue
        outcome = platform_outcome(platform, os.environ.get(RESULT_VARS[platform], "failure"))
        found = collect(platform, slug, version) if outcome == "ok" else []
        if outcome == "ok" and not found:
            outcome = "failed"  # the job passed but produced no installer
        platform_status[platform] = outcome
        files.extend(found)

    rebuild = mode == "rebuild"
    # A pack with 打包设置 (new icon / name, PACK_CHANGED) changed the source: it replaces the one in the release.
    keep_source = rebuild and os.environ.get("PACK_CHANGED", "") != "true"
    upload = [f["name"] for f in files if not (keep_source and f["kind"] == "source-zip")]
    try:
        publish_release(job_id, slug, version, upload)
    except (subprocess.CalledProcessError, OSError) as err:
        report({"status": "failed", "message": f"保存文件失败：{err}"})
        return 1

    failed = [p for p, s in platform_status.items() if s == "failed"]
    unbuilt = [p for p, s in platform_status.items() if s == "unbuilt"]
    message = ""
    if not_native:
        message += "这是原生安卓项目，源码里没有" + "、".join(LABELS.get(p, p) for p in not_native) + "版本，需要的话可以用「增加平台」补做。"
    if unbuilt:
        message += "代码已更新，还没打包：" + "、".join(LABELS.get(p, p) for p in unbuilt) + "。"
    if failed:
        message += "以下版本没有打包成功：" + "、".join(LABELS.get(p, p) for p in failed) + "。其余文件和源码可以正常下载。"
    # Per-platform states travel inside the done callback: the Worker ignores updates after done.
    report({
        "status": "done",
        "message": message,
        "platform_states": platform_status,
        "app": app,
        "files": files,
        "version": version,
        "rebuild": rebuild,
        "preview_too_big": preview_too_big(files, OUT, list((ARTIFACTS / "bin-webpreview").glob("*-web-preview.zip"))),
    })
    print(json.dumps({"release": f"job-{job_id}", "files": [f["name"] for f in files], "platforms": platform_status}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
