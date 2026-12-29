#!/usr/bin/env python3
"""scripts/review-fix.py with a fake AI, fake gates and a fake store: python3 scripts/test-review-fix.py (about 20 s)."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
BUILD = (ROOT / ".github/workflows/build-app.yml").read_text(encoding="utf-8")
SHOTS = (ROOT / ".github/workflows/screenshots.yml").read_text(encoding="utf-8")
JOB = "11111111-2222-3333-4444-555555555555"
UPLOAD = b"\x89PNG private rent list " * 20
BUG = {"kind": "contradiction", "problem": "逾期账单仍写旧日期", "steps": "12 月 29 日生成账单", "expected": "写明已逾期",
       "actual": "请在 12 月 10 日前付清", "evidence": "页面显示"}
REVIEW = {"core_checks": [{"status": "verified", "evidence": "账单能生成"}], "features": 9, "ui": 8, "missing": [], "ui_issues": [],
          "stable_issues": [], "summary": "能用", "user_tips": []}

CLAUDE = r'''#!/usr/bin/env python3
import json, os, pathlib, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
fix = "--continue" in sys.argv
with open(os.environ["CALLS"], "a") as f:
    f.write(json.dumps({"fix": fix, "prompt": prompt, "cwd": os.getcwd(), "files": sorted(str(p) for p in pathlib.Path(".").rglob("*") if p.is_file()),
                        "model": sys.argv[sys.argv.index("--model") + 1], "key": os.environ.get("CALLBACK_SECRET", ""), "effort": os.environ.get("MODEL_EFFORT", "")}) + "\n")
if fix:
    talk = pathlib.Path(os.environ["TALK"]); talk.write_text(talk.read_text() + "fix\n")
    exec(os.environ.get("FIX", ""))
else:
    s = pathlib.Path("shots")
    (s / "review.json").write_text(os.environ["REVIEW_JSON"])
    (s / "01.png").write_bytes(b"\x89PNG" + b"x" * 6000)
    (s / "shots.json").write_text(json.dumps([{"file": "01.png", "caption": "首页"}]))
    exec(os.environ.get("CHECK", ""))
    (s / "fixes.json").write_text(os.environ["FIXES"])
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 1, "usage": {"input_tokens": 7, "output_tokens": 3}}))
'''
STUBS = {
    "verify-app.sh": '#!/bin/bash\necho "front=${ONLY_FRONT:-} key=${CALLBACK_SECRET:-}${GPT_AUTH_TOKEN:-}" >> "$GATES"\nsleep "${GATE_SLEEP:-0}"\n! grep -rq BROKEN "$1/src"\n',
    "web-preview.sh": '#!/bin/bash\nset -e\nls -A "$1" > "$BUILT"\nmkdir -p "$RUNNER_TEMP/z/app-web"; cp "$1/index.html" "$RUNNER_TEMP/z/app-web/"; cd "$RUNNER_TEMP/z"; zip -qr "$3" .\n',
    "callback.sh": '#!/bin/bash\necho "$1" >> "$CALLBACKS"\n',
    "store.py": 'import os, pathlib, shutil\nD = pathlib.Path(os.environ["STORE"])\ndef put(tag, paths):\n    for p in paths: shutil.copy(p, D)\n    return True\n'
                'def get(tag, name, out):\n    return (D / name).is_file() and bool(shutil.copy(D / name, out))\n',
}


class ReviewFix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        (self.t / "scripts").mkdir()
        shutil.copytree(ROOT / "agent", self.t / "agent", ignore=shutil.ignore_patterns("qqy-skills", "skills"))
        for name in ("review-fix.py", "is-website.py", "memory.py", "usage.py", "claude-run.sh", "ai-env.sh", "ai_error.py",
                     "gateway-rules.md", "gpt-compact.md", "serve-static.mjs"):
            shutil.copy2(SCRIPTS / name, self.t / "scripts")
        for name, text in STUBS.items():
            # web-preview.sh runs without our environment: its own paths are written in.
            text = text.replace("$BUILT", str(self.t / "built"))
            self.tool(self.t / "scripts" / name, text)
        (self.t / "scripts/fix-lockfile.mjs").write_text("")
        bin_ = self.t / "bin"
        self.tool(bin_ / "claude", CLAUDE)
        for name in ("npm", "npx", "pnpm"):
            self.tool(bin_ / name, "#!/bin/bash\nexit 0\n")
        self.work = self.t / "work"
        for name, data in {
            "app.json": b'{"name": "\xe6\x94\xb6\xe7\xa7\x9f\xe5\x8a\xa9\xe6\x89\x8b", "slug": "rent", "version": "1.0.0"}', "index.html": b"<p>rent</p>",
            "package.json": b"{}", "README.md": b"rent", "src/bill.ts": b"pay before 12-10", "src-tauri/tauri.conf.json": b'{"version": "1.0.0"}',
            "src-tauri/src/lib.rs": b"fn main() {}", "REQUEST.md": "做一个收租助手\n".encode(), "CLAUDE.md": b"rules", "ref-1.png": UPLOAD,
            "requirements/doc-1.md": b"room list of a real landlord, 13800000000", "node_modules/x/index.js": b"x", "src-tauri/target/big": b"x",
        }.items():
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).write_bytes(data)
        self.temp = self.t / "temp"
        self.temp.mkdir()
        home = self.t / "home"
        talk = home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.work)) / f"{JOB}.jsonl"
        talk.parent.mkdir(parents=True)
        talk.write_text("built\n")
        self.talk = talk
        (self.t / "store").mkdir()
        self.env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(home), "RUNNER_TEMP": str(self.temp), "JOB_ID": JOB, "PLATFORMS": "android",
                    "CALLBACK_SECRET": "cb-key", "CALLBACK_URL": f"https://x/api/callback/{JOB}", "GPT_BASE_URL": "http://ai", "GPT_AUTH_TOKEN": "ai-key",
                    "CLAUDE_MODEL": "gpt-6.3-astra", "MODEL_EFFORT": "gpt-6.3-astra:max", "FIXES": "[]", "REVIEW_JSON": json.dumps(REVIEW),
                    "CALLS": str(self.t / "calls"), "GATES": str(self.t / "gates"), "CALLBACKS": str(self.t / "callbacks"),
                    "STORE": str(self.t / "store"), "TALK": str(talk), "MIN_FIX_SECS": "1"}
        self.before = self.tree()

    def tool(self, path, text):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def tree(self, folder=None):
        folder = folder or self.work
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
                if p.is_file() and not {"node_modules", "target"} & set(p.relative_to(folder).parts)}

    def cmd(self, *args, **env):
        r = subprocess.run(["python3", str(self.t / "scripts/review-fix.py"), *map(str, args)], cwd=self.t, env={**self.env, **env},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("账单", r.stdout + r.stderr)  # a public log
        return r

    def check(self, **env):
        """What build-app.yml does with an app whose gates passed. Returns the outcome."""
        self.env.update(env)
        self.cmd("tools")
        self.cmd("start", "work")
        self.out = self.cmd("finish", "work").stdout
        self.cmd("settle", "work")
        self.assertFalse((self.temp / "review-fix/ws").exists())  # the uploads' copy is gone
        self.assertEqual(sorted(p.name for p in self.t.glob("work*")), ["work"])
        return json.loads((self.temp / "review-fix/result.json").read_text())["outcome"]

    def lines(self, name):
        p = self.t / name
        return p.read_text().splitlines() if p.exists() else []

    def calls(self):
        return [json.loads(x) for x in self.lines("calls")]

    def package(self):
        """The real "Package source" step of build-app.yml."""
        script = re.search(r"      - name: Package source\n        if: steps\.refusal.*?        run: \|\n(.*?)\n\n", BUILD, re.S).group(1)
        script = "\n".join(line[10:] for line in script.splitlines())
        for name in ("clean-build-dirs.sh", "source-size-check.py"):
            shutil.copy2(SCRIPTS / name, self.t / "scripts")
        subprocess.run(["bash", "-e", "-c", script], cwd=self.t, env={**self.env, "SLUG": "rent", "MODE": "", "VERSION": ""}, check=True, capture_output=True)
        return self.t / "source.zip"

    # ---- the cases ----

    def test_nothing_wrong_is_delivered_as_it_is(self):
        self.assertEqual(self.check(), "clean")
        self.assertEqual(self.tree(), self.before)
        calls = self.calls()
        self.assertEqual([c["fix"] for c in calls], [False])  # one review, no fix run
        self.assertEqual(self.lines("gates"), [])
        # The reviewer sees the uploads, the build of the preview does not.
        self.assertIn("uploads/ref-1.png", calls[0]["files"])
        self.assertIn("uploads/requirements/doc-1.md", calls[0]["files"])
        self.assertNotIn("app/ref-1.png", calls[0]["files"])
        self.assertFalse([n for n in self.lines("built") if n.startswith(("ref-", "requirements"))])
        # No callback key (it could change the model that is billed), no "max" thinking.
        self.assertEqual((calls[0]["key"], calls[0]["effort"], calls[0]["model"]), ("", "", "gpt-6.3-astra"))

    def test_clear_error_is_fixed_once(self):
        fix = "pathlib.Path('src/bill.ts').write_text('overdue 19 days')"
        self.assertEqual(self.check(FIXES=json.dumps([BUG]), FIX=fix), "fixed")
        self.assertEqual({**self.before, "src/bill.ts": b"overdue 19 days"}, self.tree())
        self.assertEqual([c["fix"] for c in self.calls()], [False, True])
        self.assertIn(BUG["expected"], self.calls()[1]["prompt"])
        self.assertEqual(self.lines("gates"), ["front=1 key="])  # front end only, no keys for the app's code
        self.assertIn("AI 正在改", self.lines("callbacks")[-1])
        self.assertEqual(self.talk.read_text(), "built\nfix\n")
        self.assertFalse((self.t / "agent.raw.log").exists())  # what usage.py bills

    def test_rust_change_runs_every_gate(self):
        fix = "pathlib.Path('src-tauri/src/lib.rs').write_text('fn main() { }')"
        self.assertEqual(self.check(FIXES=json.dumps([BUG]), FIX=fix), "fixed")
        self.assertEqual(self.lines("gates"), ["front= key="])

    def test_bad_fixes_are_undone(self):
        cases = {
            "gate": "pathlib.Path('src/bill.ts').write_text('BROKEN'); pathlib.Path('README.md').unlink()",
            "version": "pathlib.Path('app.json').write_text('{\"name\":\"x\",\"slug\":\"rent\",\"version\":\"1.0.1\"}')",
            "upload": "pathlib.Path('src/list.png').write_bytes(pathlib.Path('ref-1.png').read_bytes())",
            "too many": "[pathlib.Path(f'src/n{i}.ts').write_text('x') for i in range(40)]",
            "refused": "pathlib.Path('REFUSED.md').write_text('no')",
            "crash": "pathlib.Path('src/bill.ts').write_text('half'); sys.exit(1)",
        }
        for name, fix in cases.items():
            with self.subTest(name):
                self.assertEqual(self.check(FIXES=json.dumps([BUG]), FIX=fix), "undone")
                self.assertEqual(self.tree(), self.before)
                self.assertEqual(self.talk.read_text(), "built\n")

    def test_out_of_time_is_undone(self):
        fix = "pathlib.Path('src/bill.ts').write_text('half')"
        for name, env in {"fix": {"FIX": fix + "; time.sleep(30)"}, "gates": {"FIX": fix, "GATE_SLEEP": "30"}}.items():
            with self.subTest(name):
                self.assertEqual(self.check(FIXES=json.dumps([BUG]), REVIEW_FIX_SECS="7", VERIFY_SECS="2", **env), "undone")
                self.assertEqual(self.tree(), self.before)

    def test_no_time_left_starts_no_fix(self):
        self.assertEqual(self.check(FIXES=json.dumps([BUG]), REVIEW_FIX_SECS="60"), "no_time")
        self.assertEqual([c["fix"] for c in self.calls()], [False])

    def test_unusable_reviews_deliver(self):
        cases = {"text": "我觉得很好", "object": '{"fixes": []}', "taste": json.dumps([{**BUG, "kind": "style"}]),
                 "no proof": json.dumps([{**BUG, "evidence": ""}]), "numbers": "[1, 2]"}
        for name, answer in cases.items():
            with self.subTest(name):
                self.assertEqual(self.check(FIXES=answer), "none")
                self.assertEqual(self.tree(), self.before)
        self.assertFalse(any(c["fix"] for c in self.calls()))
        self.assertIn("no review", self.cmd("keep", self.package()).stdout)

    def test_slow_review_is_stopped(self):
        t = time.time()
        self.assertEqual(self.check(CHECK="time.sleep(50)", REVIEW_SECS="4"), "none")
        self.assertLess(time.time() - t, 30)
        self.assertEqual(self.tree(), self.before)

    def test_cut_off_fix_is_undone_by_settle(self):
        self.env.update(FIXES=json.dumps([BUG]), FIX="pathlib.Path('src/bill.ts').write_text('half'); time.sleep(50)")
        self.cmd("tools")
        self.cmd("start", "work")
        p = subprocess.Popen(["python3", "scripts/review-fix.py", "finish", "work"], cwd=self.t, env=self.env, stdout=subprocess.DEVNULL)
        for _ in range(200):
            if (self.work / "src/bill.ts").read_text() == "half":
                break
            time.sleep(0.1)
        p.kill()  # as a cancelled step
        p.wait()
        self.cmd("settle", "work")
        self.assertEqual(self.tree(), self.before)

    def test_repair_starts_a_new_review(self):
        self.cmd("tools")
        self.cmd("start", "work", CHECK="time.sleep(50)")
        self.cmd("stop")
        (self.work / "src/bill.ts").write_text("repaired")
        self.assertIn("outcome=clean", self.cmd("finish", "work").stdout)

    def test_kinds_left_out(self):
        for name, change, env in (
            ("website", lambda: (self.work / "REQUEST.md").write_text("界面主题：杂志画报"), {}),
            ("native", lambda: ((self.work / "src-tauri/tauri.conf.json").unlink(), (self.work / "gradlew").write_text("")), {}),
            ("late", lambda: None, {"MEMORY_COMPACT_UNTIL": str(int(time.time()) + 60)})):
            with self.subTest(name):
                change()
                self.cmd("start", "work", **env)
                self.cmd("finish", "work", **env)
                self.assertEqual(self.calls(), [])
            self.work.joinpath("REQUEST.md").write_text("x")

    def test_model_stays_in_the_jobs_list(self):
        self.check(CLAUDE_MODEL="deepseek-flash", DEEPSEEK_API_KEY="k", FALLBACK_MODELS="gemini-helium")  # GPT stopped or full
        self.assertEqual(self.calls()[-1]["model"], "deepseek-flash")
        self.check(CLAUDE_MODEL="deepseek-flash", FALLBACK_MODELS="gpt-6.3-astra")
        self.assertEqual(self.calls()[-1]["model"], "gpt-6.3-astra")

    def test_uploads_never_reach_the_source_and_the_review_is_used_once(self):
        self.assertEqual(self.check(), "clean")
        source = self.package()
        with zipfile.ZipFile(source) as z:
            names, data = z.namelist(), [z.read(n) for n in z.namelist()]
        self.assertIn("rent/src/bill.ts", names)
        self.assertFalse([n for n in names if re.search(r"ref-|requirements|REQUEST|shots|review|fixes|uploads|checked", n)])
        self.assertFalse([d for d in data if UPLOAD in d or b"13800000000" in d])
        self.cmd("keep", source)
        env = {"MODEL_INPUT": "gpt-6.3-astra"}
        other = self.t / "other.zip"
        other.write_bytes(source.read_bytes() + b"x")
        self.assertIn("reused=false", self.cmd("take", other, self.t / "ws0", **env).stdout)
        self.assertIn("reused=false", self.cmd("take", source, self.t / "ws0", MODEL_INPUT="deepseek-flash").stdout)
        self.assertEqual(self.cmd("take", source, self.t / "ws1", **env).stdout, "reused=true\n")
        self.assertEqual(json.loads((self.t / "ws1/shots/review.json").read_text()), REVIEW)
        self.assertTrue((self.t / "ws1/shots/01.png").is_file())
        self.assertIn("reused=false", self.cmd("take", source, self.t / "ws2", **env).stdout)  # 重新评审

    def test_a_fixed_app_is_scored_again(self):
        self.check(FIXES=json.dumps([BUG]), FIX="pathlib.Path('src/bill.ts').write_text('overdue')")
        source = self.package()
        self.cmd("keep", source)
        self.assertIn("reused=false", self.cmd("take", source, self.t / "ws", MODEL_INPUT="gpt-6.3-astra").stdout)
        self.assertIn(BUG["problem"], (self.t / "ws/EARLIER.md").read_text())
        self.assertFalse((self.t / "ws/shots").exists())


class Wiring(unittest.TestCase):
    def test_switch(self):
        self.assertIn("REVIEW_FIX: ${{ !inputs.mode && vars.DISABLE_REVIEW_FIX != '1' && '1' || '' }}", BUILD)
        steps = [s for s in re.split(r"\n(?=      - )", BUILD) if re.search(r"run: python3 scripts/review-fix\.py", s)]
        self.assertEqual([re.search(r"run: python3 scripts/review-fix\.py (\w+)", s).group(1) for s in steps],
                         ["tools", "start", "stop", "finish", "settle", "keep"])
        for s in steps:
            self.assertRegex(s, r"\n        if: .*env\.REVIEW_FIX == '1' && steps\.prep\.outputs\.clone != 'true'")
        self.assertIn("if: inputs.review == '1' && vars.DISABLE_REVIEW_FIX != '1'", SHOTS)

    def test_front_end_only_gates(self):
        for only, want in (("1", ["install --no-frozen-lockfile", "build", "run --if-present test"]), ("", ["install --no-frozen-lockfile", "build"])):
            with tempfile.TemporaryDirectory() as t:
                t = Path(t)
                for name, text in {"app/app.json": '{"name":"x"}', "app/README.md": "x", "app/LICENSE": "x", "app/src-tauri/tauri.conf.json": "{}",
                                   "app/src-tauri/src/lib.rs": "", "bin/pnpm": f'#!/bin/bash\necho "$*" >> {t}/ran\n', "bin/cargo": f"#!/bin/bash\necho cargo $1 >> {t}/ran\n"}.items():
                    (t / name).parent.mkdir(parents=True, exist_ok=True)
                    (t / name).write_text(text)
                    (t / name).chmod(0o755)
                r = subprocess.run([str(SCRIPTS / "verify-app.sh"), str(t / "app"), str(t / "log")], capture_output=True,
                                   env={"PATH": f"{t}/bin:{os.environ['PATH']}", "PLATFORMS": "macos", "ONLY_FRONT": only})
                self.assertEqual(r.returncode, 0, (t / "log").read_text())
                ran = (t / "ran").read_text().splitlines()
                self.assertEqual(ran[:len(want)], want)
                self.assertEqual("cargo build" in ran, not only)


if __name__ == "__main__":
    unittest.main()
