#!/usr/bin/env python3
"""打包设置 on a native Android app that shows its own launcher icon (scripts/apply-pack-config.py): the launcher icon
becomes an adaptive icon (XML), which Compose painterResource() and BitmapFactory cannot read, so the code must be
pointed at a plain PNG. Run: python3 scripts/test-pack-icon.py (needs Pillow)."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apply-pack-config.py")
KT = ("package a.b\r\nval x = painterResource(R.mipmap.ic_launcher)\r\nval y = a.b.R.mipmap.ic_launcher_round\r\n"
      "val z = android.R.mipmap.ic_launcher\r\nval w = R.mipmap.ic_launcher_big\r\nval v = R.drawable.ic_launcher\r\n")
MANIFEST = ('<manifest><application android:icon="@mipmap/ic_launcher"{r}><activity><intent-filter>'
            '<category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>')


def run(files, picture, tmp):
    src, conf = os.path.join(tmp, "s.zip"), os.path.join(tmp, "c.json")
    with zipfile.ZipFile(src, "w") as z:
        for name, data in files.items():
            z.writestr(f"demo/{name}", data)
    with open(conf, "w") as f:
        json.dump({"icon": True}, f)
    r = subprocess.run([sys.executable, SCRIPT, src, "demo", conf, picture], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    with zipfile.ZipFile(src) as z:
        return {n[5:]: z.read(n) for n in z.namelist() if not n.endswith("/")}, r.stdout


def main():
    with tempfile.TemporaryDirectory() as tmp:
        red, blue = os.path.join(tmp, "red.png"), os.path.join(tmp, "blue.png")
        Image.new("RGB", (300, 300), "#ff0000").save(red)
        Image.new("RGB", (300, 300), "#0000ff").save(blue)
        png = open(red, "rb").read()
        res = "app/src/main/res/"
        base = {"gradlew": "", "settings.gradle.kts": "", "app.json": "{}", "app/src/main/AndroidManifest.xml": MANIFEST.format(r=""),
                res + "mipmap-hdpi/ic_launcher.png": png, res + "mipmap-hdpi/ic_launcher_round.png": png}
        code = "app/src/main/java/a/b/Main.kt"

        out, log = run({**base, code: KT}, red, tmp)
        want = KT.replace("(R.mipmap.ic_launcher)", "(R.mipmap.p2a_ic_launcher_plain)").replace(
            "a.b.R.mipmap.ic_launcher_round", "a.b.R.mipmap.p2a_ic_launcher_plain_round")
        assert out[code].decode() == want, out[code]
        assert b"adaptive-icon" in out[res + "mipmap-anydpi-v26/ic_launcher.xml"]
        for d in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
            for n in ("p2a_ic_launcher_plain", "p2a_ic_launcher_plain_round"):
                assert f"{res}mipmap-{d}/{n}.png" in out
        assert "Main.kt" in log

        # The icon is changed again: the code stays, the plain copy shows the new picture.
        again, _ = run(out, blue, tmp)
        assert again[code].decode() == want
        with open(os.path.join(tmp, "p.png"), "wb") as f:
            f.write(again[res + "mipmap-hdpi/p2a_ic_launcher_plain.png"])
        assert Image.open(os.path.join(tmp, "p.png")).convert("RGB").getpixel((36, 36)) == (0, 0, 255)

        # Code that does not show the icon is left alone, and nothing extra is added.
        plain = "class A { int a = R.string.app_name; }\n"
        out, log = run({**base, "app/src/main/java/a/A.java": plain}, red, tmp)
        assert out["app/src/main/java/a/A.java"].decode() == plain and not any("plain" in n for n in out) and "plain" not in log
    print("test-pack-icon: ok")


if __name__ == "__main__":
    main()
