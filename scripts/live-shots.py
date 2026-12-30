#!/usr/bin/env python3
"""做到现在的样子: while a NEW app is being written, real pictures of it for the 需求文档 on its page (the Worker's src/brief.js).

    live-shots.py watch <work> <stopfile>     beside the AI (build-app.yml, "Claude Code builds the app"); ends with <stopfile>

First the pictures the AI has drawn for the app, as soon as they are there. Then, every few minutes, the code as it is right
now is copied to $RUNNER_TEMP/live-shots, built there and opened in the browser that scripts/review-fix.py installs; its
screens replace the ones before. The AI's own files are never touched and no AI is called. What does not build, throws an error
or is blank is not shown: the last good pictures stay. Everything runs with the lowest priority and without any key; the keys
stay in this process. Off: repository variable DISABLE_LIVE_SHOTS=1. Best effort: always exits 0.
This log is public: only counts and outcomes.
"""
import base64
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import activity  # noqa: E402
rf = importlib.import_module("review-fix")
is_website = importlib.import_module("is-website").is_website

BOX = rf.TEMP / "live-shots"
FIRST, AFTER_GOOD, AFTER_BAD, MOST_GOOD, MOST = 60, 120, 20, 12, 50  # seconds before / between tries; tries (one that does not build ends in 2 s)
CODE = {".vue", ".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".scss", ".json"}
PICTURE = {".png", ".jpg", ".jpeg", ".webp"}
MAX_ART, MAX_BYTES = 12, 500_000
SKIP = rf.HEAVY | {".git", "dist", "unpackage", "gen", "icons", "docs", "tests", "ref-web", "requirements"}


def sha(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()


def walk(top, kinds):
    for folder, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for n in sorted(names):
            p = Path(folder, n)
            if p.suffix.lower() in kinds and not n.startswith("ref-") and p.is_file() and not p.is_symlink():
                yield p


def hashes(top, kinds):
    out = {}
    for p in walk(top, kinds):
        try:
            out[p.relative_to(top).as_posix()] = sha(p)
        except OSError:
            continue  # being written
    return out


def small(im, side):
    im = im.convert("RGB")
    im.thumbnail((side, side * 3))
    for q in (80, 65, 50, 35):
        out = io.BytesIO()
        im.save(out, "JPEG", quality=q, optimize=True)
        if out.tell() <= MAX_BYTES:
            return out.getvalue()
    return b""


# In the copy only: what the AI already uses but has not written yet does nothing, so the rest can be seen. A missing style
# is not made up (the page would look broken).
MISSING = (re.compile(r"""Could not resolve ["']([^"']+)["'] from ["']([^"']+)["']"""),
           re.compile(r"""Could not load (\S+?) \(imported by ([^)]+)\)"""),
           re.compile(r"""failed to resolve import ["']([^"']+)["'] from ["']([^"']+)["']""", re.I))
NOT_EXPORTED = re.compile(r"""["']([\w$]+)["'] is not exported by ["']([^"']+)["']""")
NOTHING = "new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? [][Symbol.iterator] : typeof k === 'symbol' || k.startsWith('__v') || k === 'then' ? undefined : k === 'length' ? 0 : no), apply: () => no, construct: () => ({}) })"


def stand_in(root, out):
    """Reads the build's message `out` and puts an empty stand-in where a file or an export is missing: True when it did."""
    root = Path(root).resolve()
    out = re.sub(r"\x1b\[[0-9;]*m", "", out)

    def inside(p):
        return p if p.resolve().is_relative_to(root) and "node_modules" not in p.parts else None
    m = NOT_EXPORTED.search(out)
    if m:
        p = inside(root / m.group(2).split("?")[0])
        if not p or p.suffix not in (".ts", ".js", ".mjs") or not p.is_file():
            return False
        text = p.read_text(encoding="utf-8")
        head = "" if "const no: any = " in text else f"\nconst no: any = {NOTHING}\n"
        if p.suffix != ".ts":
            head = head.replace("no: any", "no")
        p.write_text(text + head + f"\nexport {{ no as {m.group(1)} }}\n", encoding="utf-8")
        return True
    for rx in MISSING:
        m = rx.search(out)
        if not m:
            continue
        name, by = m.group(1).split("?")[0], root / m.group(2).split("?")[0]
        if name.startswith("@/"):
            p = root / "src" / name[2:]
        elif name.startswith("."):
            p = by.parent / name
        elif name.startswith(str(root)):
            p = Path(name)
        else:
            return False  # a package
        if p.suffix in (".css", ".scss", ".less", ".json") or not inside(p):
            return False
        if p.suffix not in (".ts", ".js", ".mjs", ".vue", ".png", ".jpg", ".jpeg", ".webp", ".svg"):
            p = p.with_name(p.name + ".ts")
        if p.exists():
            return False
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".vue":
            p.write_text("<template><div></div></template>\n")
        elif p.suffix == ".svg":
            p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
        elif p.suffix in PICTURE:
            from PIL import Image
            Image.new("RGB", (2, 2), "#dfe3ea").save(p)
        else:
            p.write_text("const no%s = %s\nexport default no\n" % (": any" if p.suffix == ".ts" else "", NOTHING))
        return True
    return False


def plain(im):
    """One flat colour, or nearly: nothing to see yet."""
    from PIL import ImageStat
    return max(ImageStat.Stat(im.convert("RGB").resize((160, 160))).stddev) < 6


def alike(a, b):
    from PIL import ImageChops, ImageStat
    if a.size != b.size:
        return False
    return max(ImageStat.Stat(ImageChops.difference(a.convert("RGB").resize((160, 160)), b.convert("RGB").resize((160, 160)))).mean) < 2


class Shots:
    def __init__(self, work, stop):
        self.work, self.stop = Path(work).resolve(), Path(stop).resolve()
        self.secret = os.environ.get("CALLBACK_SECRET", "")
        self.known = set(hashes(self.work, CODE | PICTURE).values()) | set(hashes(HERE.parent / "templates", CODE | PICTURE).values())
        self.art, self.next_art = {}, 1  # sha -> number
        self.tried, self.when, self.tries, self.good, self.n = None, time.time() + FIRST, 0, 0, 0
        self.why = ""  # why the last try showed nothing; for the log, never what the build said
        self.deps = None

    def over(self):
        return self.stop.exists()

    def post(self, body):
        activity.post_brief(body, self.secret)

    # ---- pictures the AI has drawn

    def look_art(self):
        from PIL import Image
        now, new = [], []
        for p in walk(self.work, PICTURE):
            try:
                if p.stat().st_size < 8000 or time.time() - p.stat().st_mtime < 2:
                    continue
                key = sha(p)
                if key in self.known or key in now:
                    continue
                if key not in self.art:
                    if self.next_art > 60 or len(now) >= MAX_ART:
                        continue
                    with Image.open(p) as im:
                        if min(im.size) < 160 or plain(im):
                            self.known.add(key)
                            continue
                        data = small(im, 1200)
                    if not data:
                        continue
                    self.art[key] = self.next_art
                    self.next_art += 1
                    new.append({"n": f"a{self.art[key]}", "d": base64.b64encode(data).decode()})
                now.append(key)
            except (OSError, ValueError, SyntaxError):
                continue  # not finished yet, or no picture
        if new:
            for i in range(0, len(new), 4):
                self.post({"images": new[i:i + 4]})
            self.post({"live": {"art": [{"n": self.art[k]} for k in now]}})
            print(f"live shots: {len(now)} pictures drawn so far", flush=True)

    # ---- the app itself

    def ready(self, code):
        """The AI has written screens of its own: not the template's, not half a project."""
        own = {p for p, h in code.items() if h not in self.known}
        front = rf.front_end(self.work)
        if front == "root":
            return len([p for p in own if p.startswith("src/") or p == "index.html"]) >= 3 and any(p.startswith("src/") and p.endswith((".css", ".vue", ".tsx", ".jsx")) for p in own)
        if front == "uniapp":
            page = (self.routes() or [""])[0]
            return f"uniapp/src/{page}.vue" in own and "uniapp/src/pages.json" in own
        return False

    def routes(self):
        try:
            text = (self.work / "uniapp/src/pages.json").read_text(encoding="utf-8")
            # Comments anywhere but inside a string (the official template has them at the end of a line).
            text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
            return [p["path"] for p in json.loads(re.sub(r",(\s*[}\]])", r"\1", text)).get("pages", []) if p.get("path")]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def tall(self, front):
        """Phone screens, or a computer's window."""
        if os.environ.get("APP_KIND") == "business" or is_website(self.work):
            return False
        want = set(os.environ.get("PLATFORMS", "").split(","))
        return front == "uniapp" or not want & {"windows", "macos"}

    def run(self, cmd, secs, cwd):
        """Low priority, no keys; dropped at once when the AI is done. True, False, or 4 (exit status 4)."""
        until, log = time.time() + secs, BOX / "build.log"
        with open(log, "ab") as out:
            p = rf.subprocess.Popen(["nice", "-n", "15", *map(str, cmd)], cwd=cwd, env={**rf.plain_env(), "NODE_OPTIONS": "--max-old-space-size=3072"},
                                    stdin=rf.subprocess.DEVNULL, stdout=out, stderr=rf.subprocess.STDOUT, start_new_session=True)
        try:
            while p.poll() is None and time.time() < until and not self.over():
                time.sleep(0.5)
            return True if p.poll() == 0 else 4 if p.poll() == 4 else False
        finally:
            rf.kill_group(p.pid)
            p.poll()

    def sync(self):
        """The project as it is now, over the last copy; its installed packages stay."""
        app = BOX / "app"
        app.mkdir(parents=True, exist_ok=True)
        leave = [f"--exclude={x}" for x in ("node_modules", "target", ".git", "dist", "unpackage", "/ref-*", "/requirements", "/CLAUDE.md", "/REQUEST.md")]
        return self.run(["rsync", "-a", "--delete", *leave, f"{self.work}/", f"{app}/"], 60, BOX)

    def build(self, front):
        app = BOX / "app" / ("uniapp" if front == "uniapp" else "")
        deps = sha(app / "package.json")
        if deps != self.deps:
            cmd = ["pnpm", "install", "--no-frozen-lockfile", "--prefer-offline"] if front == "root" else ["npm", "install", "--no-audit", "--no-fund", "--prefer-offline"]
            if front == "root":
                self.run(["node", HERE / "fix-lockfile.mjs", app], 30, app)
            if self.run(cmd, 300, app) is not True and (front == "root" or self.run([*cmd, "--legacy-peer-deps"], 300, app) is not True):
                self.why = "packages did not install"
                return None
            self.deps = deps
        for _ in range(12):
            (BOX / "build.log").unlink(missing_ok=True)
            site = self.bundle(front, app)
            if site or self.over():
                return site
            if not stand_in(app, (BOX / "build.log").read_text(encoding="utf-8", errors="replace")[-20_000:]):
                break
            self.stood += 1
        self.why = f"does not build ({self.stood} stand-ins)"
        return None

    def bundle(self, front, app):
        site = BOX / "site"
        shutil.rmtree(site, ignore_errors=True)
        if front == "root":
            ok = self.run(["node_modules/.bin/vite", "build", "--base", "./", "--outDir", site, "--emptyOutDir", "--logLevel", "error"], 180, app)
        else:
            shutil.rmtree(app / "dist", ignore_errors=True)
            ok = self.run(["npm", "run", "build:h5"], 240, app)
            if ok is True and (app / "dist/build/h5").is_dir():
                shutil.move(str(app / "dist/build/h5"), str(site))
        return site if ok is True and (site / "index.html").is_file() else None

    def shoot(self):
        """One try: True when new pictures went to the page."""
        from PIL import Image
        front = rf.front_end(self.work)
        self.stood = 0
        if self.sync() is not True:
            self.why = "not copied"
            return False
        site = self.build(front)
        if not site or self.over():
            return False
        out = BOX / "out"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        tall = self.tall(front)
        shutil.copy2(HERE / "live-shots.mjs", rf.TOOL / "live-shots.mjs")
        pages = json.dumps(self.routes()[1:6] if front == "uniapp" else [])
        for shape in (["tall", "wide"] if tall else ["wide"]):
            tall = shape == "tall"
            if self.run(["node", rf.TOOL / "live-shots.mjs", site, out, shape, pages], 100, rf.TOOL) != 4:
                break
        good = []
        for p in sorted(out.glob("*.png")):
            with Image.open(p) as im:
                im.load()
                if not plain(im) and not any(alike(im, g) for g in good):
                    good.append(im.copy())
        good = good[:4]
        if not good or self.over():
            self.why = f"built, blank or with an error ({self.stood} stand-ins)"
            return False
        images = []
        for im in good:
            data = small(im, 780 if tall else 1280)
            if data:
                self.n += 1
                images.append({"n": f"s{self.n}", "d": base64.b64encode(data).decode()})
        self.post({"images": images})
        self.post({"live": {"shots": [{"n": int(i["n"][1:]), "tall": tall} for i in images]}})
        self.good += 1
        print(f"live shots: {len(images)} screens (try {self.tries}, {self.stood} stand-ins)", flush=True)
        return True

    def tick(self):
        self.look_art()
        if time.time() < self.when or self.tries >= MOST or self.good >= MOST_GOOD:
            return
        tools = rf.load(rf.S / "tools.json")
        if not (tools or {}).get("ok"):
            return
        code = hashes(self.work, CODE)
        if code == self.tried or not self.ready(code):
            return
        self.tried, self.tries = code, self.tries + 1
        ok = False
        try:
            ok = self.shoot()
        finally:
            if not ok and not self.over():
                print(f"live shots: try {self.tries}: nothing to show yet: {self.why}", flush=True)
            self.when = time.time() + (AFTER_GOOD if ok else AFTER_BAD)


def main(argv):
    if len(argv) != 3 or argv[0] != "watch" or not os.environ.get("CALLBACK_SECRET") or not activity.brief_url():
        return
    BOX.mkdir(parents=True, exist_ok=True)
    s = Shots(argv[1], argv[2])
    while not s.over():
        try:
            s.tick()
        except urllib.error.HTTPError as err:
            print(f"::warning::live shots: HTTP {err.code}", flush=True)
            if err.code == 404:  # a site without it
                return
        except Exception as err:  # noqa: BLE001 - best effort
            print(f"::warning::live shots: {type(err).__name__}", flush=True)
        for _ in range(10):
            if s.over():
                break
            time.sleep(1)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as err:  # noqa: BLE001
        print(f"::warning::live shots stopped: {type(err).__name__}")
    sys.exit(0)
