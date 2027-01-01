#!/usr/bin/env python3
"""打包: puts the 新版提醒 into the app right before it is compiled (TB P2APP-50), without AI.

Usage:  app-update.py <project dir> <job id> <windows|macos|android>

The installed app then asks GET /api/app-update/<job id> on the site whether a newer version is listed in 社区分享 and shows
a small card: download / skip this version / later. Only the build machine's copy is changed, never the source zip.

  Tauri project   templates/app-update/update.js goes into the built front end (beforeBuildCommand runs inject.mjs after the
                  app's own build), the CSP may reach the site, and the window may open the download page.
  native Android  templates/app-update/P2aUpdate.java, started by a <provider> in the launcher module's manifest.

No dependency is added. When the project does not look as expected nothing is changed and the app is packaged as before.
Repository variable DISABLE_APP_UPDATE=1 turns it off.
"""
import json
import os
import re
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates/app-update"
HOSTS = ["https://prompt2app.cn", "https://prompt2app.dev"]


class Skip(Exception):
    pass


def merge(base, patch):
    """Tauri's platform files (tauri.windows.conf.json …) are a JSON merge patch on tauri.conf.json."""
    if not isinstance(patch, dict):
        return patch
    out = dict(base) if isinstance(base, dict) else {}
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge(out.get(k), v)
    return out


def at(conf, *keys):
    for k in keys:
        conf = conf.get(k) if isinstance(conf, dict) else None
    return conf


def allow_hosts(csp):
    """The same policy with the site in connect-src; policies that do not limit connections are returned as they are."""
    if isinstance(csp, dict):
        names = {k.lower(): k for k in csp}
        key = names.get("connect-src") or names.get("default-src")
        if not key:
            return csp
        src = csp[key].split() if isinstance(csp[key], str) else list(csp[key])
        src = [s for s in src if s != "'none'"]
        return {**csp, names.get("connect-src", "connect-src"): src + [h for h in HOSTS if h not in src]}
    parts = [p.split() for p in csp.split(";") if p.strip()]
    found = {p[0].lower(): p for p in parts}
    if "connect-src" not in found:
        if "default-src" not in found:
            return csp
        found["connect-src"] = ["connect-src", *found["default-src"][1:]]
        parts.append(found["connect-src"])
    p = found["connect-src"]
    p[:] = [s for s in p if s != "'none'"]
    p += [h for h in HOSTS if h not in p]
    return "; ".join(" ".join(p) for p in parts)


def has_opener(tauri):
    """tauri-plugin-opener as a dependency on every platform: its permission exists then (an unknown one fails the build)."""
    try:
        import tomllib
    except ImportError:
        return False
    cargo = tomllib.loads((tauri / "Cargo.toml").read_text(encoding="utf-8"))
    dep = cargo.get("dependencies", {}).get("tauri-plugin-opener")
    return dep is not None and not (isinstance(dep, dict) and dep.get("optional"))


def tauri_changes(app, job, platform):
    tauri = app / "src-tauri"
    base_file, own_file = tauri / "tauri.conf.json", tauri / f"tauri.{platform}.conf.json"
    confs = {base_file: json.loads(base_file.read_text(encoding="utf-8"))}
    if own_file.exists():
        confs[own_file] = json.loads(own_file.read_text(encoding="utf-8"))
    elif any(tauri.glob(f"tauri.{platform}.conf.json5")) or (tauri / "Tauri.toml").exists():
        raise Skip("config format")
    conf = merge(confs[base_file], confs.get(own_file, {}))

    dist = at(conf, "build", "frontendDist")
    if not isinstance(dist, str) or "://" in dist:
        raise Skip("the front end is not a folder of the project")
    windows = at(conf, "app", "windows")
    if windows is not None and not isinstance(windows, list):
        raise Skip("windows")
    first = next((w for w in windows or [] if w.get("label", "main") == "main"), (windows or [{}])[0])
    if first.get("transparent"):
        raise Skip("the main window is transparent (a pet, an overlay)")
    url = first.get("url") or "index.html"
    page = re.split(r"[?#]", url)[0].lstrip("/") or "index.html"
    if "://" in url or ".." in page.split("/"):
        raise Skip("the main window shows a website")
    if not page.endswith((".html", ".htm")):
        page = "index.html"  # a route of a single-page app
    label = first.get("label", "main")

    # Set a key in the file that decides it: the platform's own one when it has the key.
    def put(value, *keys):
        target = confs.get(own_file) if at(confs.get(own_file, {}), *keys) is not None else confs[base_file]
        for k in keys[:-1]:
            target = target.setdefault(k, {})
        target[keys[-1]] = value

    work = tauri / "p2a-update"
    run = f"node {(work / 'inject.mjs').as_posix()}"
    if re.search(r"\s", work.as_posix()):
        raise Skip("space in the path")
    before = at(conf, "build", "beforeBuildCommand")
    if isinstance(before, dict):
        if before.get("wait") is False or not before.get("script"):
            raise Skip("beforeBuildCommand")
        put({**before, "script": f"{before['script']} && {run}"}, "build", "beforeBuildCommand")
    else:
        put(f"{before} && {run}" if before else run, "build", "beforeBuildCommand")
    csp = at(conf, "app", "security", "csp")
    if csp:
        put(allow_hosts(csp), "app", "security", "csp")

    out = {}
    if has_opener(tauri):
        name = "p2a-update"
        listed = at(conf, "app", "security", "capabilities")
        if listed:
            put([*listed, name], "app", "security", "capabilities")
        out[tauri / "capabilities" / f"{name}.json"] = json.dumps(
            {"identifier": name, "description": "Opens the download page of a new version", "windows": [label], "permissions": ["opener:default"]}, indent=2)
    js = (TEMPLATES / "update.js").read_text(encoding="utf-8")
    out[work / "update.js"] = js.replace("__P2A_CONFIG__", json.dumps({"job": job, "platform": platform, "label": label}))
    out[work / "inject.mjs"] = (TEMPLATES / "inject.mjs").read_text(encoding="utf-8")
    out[work / "inject.json"] = json.dumps({"dist": (tauri / dist).resolve().as_posix(), "page": page})
    for f, c in confs.items():
        out[f] = json.dumps(c, ensure_ascii=False, indent=2) + "\n"
    return out


def android_changes(app, job):
    found = []
    for m in sorted(app.glob("**/src/main/AndroidManifest.xml")):
        rel = m.relative_to(app).parts
        if len(rel) <= 6 and not {"build", "node_modules", "desktop", "uniapp"} & set(rel):
            text = m.read_text(encoding="utf-8")
            if "android.intent.category.LAUNCHER" in re.sub(r"<!--.*?-->", "", text, flags=re.S):
                found.append((m, text))
    if len(found) != 1:
        raise Skip(f"{len(found)} launcher manifests")
    manifest, text = found[0]
    if text.count("</application>") != 1 or "<application" not in text:
        raise Skip("manifest")
    internet = re.search(r"<uses-permission\b[^>]*android\.permission\.INTERNET\"[^>]*>", text)
    if internet and "remove" in internet.group(0):
        raise Skip("the app removes the network permission on purpose")
    provider = ('    <provider android:name="dev.prompt2app.update.P2aUpdate" android:authorities="${applicationId}.p2aupdate" '
                'android:exported="false" />\n    ')
    text = text.replace("</application>", provider + "</application>")
    if not internet:
        i = re.search(r"<application\b", text).start()
        text = text[:i] + '<uses-permission android:name="android.permission.INTERNET" />\n\n    ' + text[i:]
    java = (TEMPLATES / "P2aUpdate.java").read_text(encoding="utf-8").replace("__P2A_JOB__", job)
    return {manifest: text, manifest.parent / "java/dev/prompt2app/update/P2aUpdate.java": java}


def main():
    app, job, platform = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
    if os.environ.get("DISABLE_APP_UPDATE") == "1":
        print("app update check: turned off")
        return
    if not re.fullmatch(r"[0-9a-f-]{36}", job) or platform not in ("windows", "macos", "android"):
        raise SystemExit("usage: app-update.py <project dir> <job id> <windows|macos|android>")
    try:
        # Everything is worked out first, then written: a project is never left half changed by an unexpected file.
        if (app / "src-tauri/tauri.conf.json").exists():
            changes = tauri_changes(app, job, platform)
        elif platform == "android":
            changes = android_changes(app, job)
        else:
            raise Skip("no project for it")
    except Skip as why:
        print(f"app update check: not added ({why})")
        return
    for f, text in changes.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")
    print(f"app update check: added for {platform}")


if __name__ == "__main__":
    main()
