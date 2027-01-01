#!/usr/bin/env python3
"""Mac pack: declare the system permissions a Tauri app uses, before `tauri build`.

Usage:  mac-perms.py <project dir>     (the folder that holds src-tauri/)

The Mac app is signed with the hardened runtime. There macOS refuses the microphone, camera, location … without even
asking the user when the signature has no matching entitlement, and kills an app that asks without a usage text in
Info.plist. This looks at what the code uses and fills in what is missing in
  src-tauri/Entitlements.plist (tauri.conf.json bundle.macOS.entitlements) and src-tauri/Info.plist (Tauri merges it).
What the project already declares is kept as it is. Prints what it added.
"""
import json
import os
import plistlib
import re
import sys

SKIP = {"node_modules", "target", "dist", "gen", ".git", "uniapp", "docs", "icons"}
E = "com.apple.security."
# name, what in the code means it is used, entitlements, {Info.plist key: (Chinese, English)}
RULES = [
    ("microphone", r"\bcpal\b|\brodio::(?:microphone|Microphone)|tauri[-_]plugin[-_]mic|AVAudioRecorder|AVAudioEngine|AVCaptureDevice\w*Audio"
                   r"|with_captures_microphone|getUserMedia\s*\(\s*\{[^}]*\baudio\s*:(?!\s*false)|new\s+\(?(?:window\.)?(?:webkit)?SpeechRecognition|SFSpeechRecognizer",
     [E + "device.audio-input"], {"NSMicrophoneUsageDescription": ("需要使用麦克风来录音", "needs the microphone to record sound")}),
    ("speech recognition", r"(?:webkit)?SpeechRecognition\s*\(|SFSpeechRecognizer",
     [], {"NSSpeechRecognitionUsageDescription": ("需要把你说的话转成文字", "needs speech recognition to turn your voice into text")}),
    ("camera", r"\bnokhwa\b|tauri[-_]plugin[-_](?:camera|barcode)|AVCaptureDevice\w*Video|getUserMedia\s*\(\s*\{[^}]*\bvideo\s*:(?!\s*false)",
     [E + "device.camera"], {"NSCameraUsageDescription": ("需要使用摄像头来拍摄", "needs the camera to take pictures and video")}),
    ("system audio", r"AudioHardwareCreateProcessTap|CATapDescription",
     [E + "device.audio-input"], {"NSAudioCaptureUsageDescription": ("需要录制电脑正在播放的声音", "needs to record the sound playing on this Mac")}),
    ("location", r"navigator\.geolocation|CLLocationManager",
     [E + "personal-information.location"], {"NSLocationUsageDescription": ("需要获取你的位置", "needs your location"),
                                             "NSLocationWhenInUseUsageDescription": ("需要获取你的位置", "needs your location")}),
    ("bluetooth", r"\bbtleplug\b|\bbluest\b|CBCentralManager|navigator\.bluetooth",
     [E + "device.bluetooth"], {"NSBluetoothAlwaysUsageDescription": ("需要使用蓝牙连接设备", "needs Bluetooth to connect to devices")}),
    ("calendars", r"\bEKEventStore\b",
     [E + "personal-information.calendars"], {k: ("需要读写日历和提醒事项", "needs your calendars and reminders") for k in
                                              ("NSCalendarsUsageDescription", "NSCalendarsFullAccessUsageDescription",
                                               "NSRemindersUsageDescription", "NSRemindersFullAccessUsageDescription")}),
    ("contacts", r"\bCNContactStore\b",
     [E + "personal-information.addressbook"], {"NSContactsUsageDescription": ("需要读取通讯录", "needs your contacts")}),
    ("photos", r"\bPHPhotoLibrary\b|\bPHAsset\b",
     [E + "personal-information.photos-library"], {"NSPhotoLibraryUsageDescription": ("需要访问照片图库", "needs your photo library")}),
    ("control of other apps", r"\bosascript\b|\bNSAppleScript\b|\bOSAScript\b",
     [E + "automation.apple-events"], {"NSAppleEventsUsageDescription": ("需要控制其他应用来完成操作", "needs to control other apps to do this")}),
]


def code(root):
    out = []
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in files:
            p = os.path.join(dp, f)
            if (f == "Cargo.toml" or f.endswith((".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte", ".html", ".swift", ".m", ".mm"))) and os.path.getsize(p) < 2_000_000:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    s = fh.read()
                # comments say what the code does not do as often as what it does
                out.append(re.sub(r"(?m)^\s*#.*$", "", s) if f == "Cargo.toml" else re.sub(r"/\*.*?\*/|(?m:^\s*//[^\n]*$)", "", s, flags=re.S))
    return "\n".join(out)


def load(path):
    if not os.path.exists(path):
        return {}
    with open(path, "rb") as f:
        return plistlib.load(f)


def save(path, data):
    with open(path, "wb") as f:
        plistlib.dump(data, f, sort_keys=False)


def main(root):
    tauri = os.path.join(root, "src-tauri")
    conf_path = os.path.join(tauri, "tauri.conf.json")
    if not os.path.isfile(conf_path):
        print("mac-perms: no src-tauri/tauri.conf.json, nothing to do")
        return
    with open(conf_path, encoding="utf-8") as f:
        conf = json.load(f)
    text = code(root)
    # getUserMedia(constraints): what it asks for stands somewhere else
    kinds = {n for n, k in (("microphone", "audio"), ("camera", "video"))
             if "getUserMedia" in text and re.search(r"\b" + k + r"\s*:\s*(?:true|\{)", text)}
    used = [r for r in RULES if r[0] in kinds or re.search(r[1], text)]
    if not used:
        print("mac-perms: the code uses nothing that needs a permission")
        return
    name = str(conf.get("productName") or "App")
    zh = bool(re.search(r"[\u4e00-\u9fff]", name)) or bool(re.search(r"<html[^>]*\blang=[\"']zh", text, re.I))
    mac = conf.setdefault("bundle", {}).setdefault("macOS", {})
    ent_rel = mac.get("entitlements") or "Entitlements.plist"
    ent_path, info_path = os.path.join(tauri, ent_rel), os.path.join(tauri, "Info.plist")
    ent, info, added = load(ent_path), load(info_path), []
    for _, _, ents, texts in used:
        for k in ents:
            if k not in ent:
                ent[k] = True
                added.append(k)
        for k, (cn, en) in texts.items():
            if not info.get(k):
                info[k] = f"「{name}」{cn}" if zh else f"{name} {en}."
                added.append(k)
    if ent:
        save(ent_path, ent)
        if mac.get("entitlements") != ent_rel:
            mac["entitlements"] = ent_rel
            with open(conf_path, "w", encoding="utf-8") as f:
                json.dump(conf, f, ensure_ascii=False, indent=2)
                f.write("\n")
    if info:
        save(info_path, info)
    print(f"mac-perms: uses {', '.join(r[0] for r in used)}; added {', '.join(added) or 'nothing (all declared)'}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
