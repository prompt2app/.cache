#!/usr/bin/env python3
"""scripts/live-shots.py without a browser: when the app counts as started, which pictures go out, what never does.
Run: python3 scripts/test-live-shots.py (needs Pillow)"""
import importlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["RUNNER_TEMP"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
L = importlib.import_module("live-shots")
from PIL import Image  # noqa: E402


def put(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class T(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp())
        self.sent = []

    def shots(self):
        s = L.Shots(self.w, self.w / "stop")
        s.post = self.sent.append
        return s

    def test_ready(self):
        put(self.w / "uniapp/package.json", "{}")
        put(self.w / "uniapp/src/pages.json", '{"pages": [{"path": "pages/index/index"}]}')
        put(self.w / "uniapp/src/pages/index/index.vue", "template")
        s = self.shots()
        self.assertFalse(s.ready(L.hashes(self.w, L.CODE)))  # the template only
        put(self.w / "uniapp/src/pages.json", '{ // mine\n"pages": [{"path": "pages/home/home"}, {"path": "pages/me/me"},]}')
        self.assertFalse(s.ready(L.hashes(self.w, L.CODE)))  # its first page is not written yet
        put(self.w / "uniapp/src/pages/home/home.vue", "mine")
        self.assertTrue(s.ready(L.hashes(self.w, L.CODE)))
        self.assertEqual(s.routes(), ["pages/home/home", "pages/me/me"])

    def test_art(self):
        noise = lambda size: Image.effect_noise(size, 90).convert("RGB")  # noqa: E731
        noise((400, 300)).save(self.w / "ref-1.png")  # the user's own upload
        noise((300, 300)).save(self.w / "there-before.png")
        s = self.shots()
        (self.w / "public").mkdir()
        noise((600, 400)).save(self.w / "public/hero.png")
        noise((90, 90)).save(self.w / "public/tiny.png")
        Image.new("RGB", (2400, 2400), "blue").save(self.w / "public/flat.png")
        put(self.w / "public/half.png", "x" * 9000)
        for p in (self.w / "public").iterdir():
            os.utime(p, (time.time() - 9,) * 2)
        s.look_art()
        self.assertEqual([i["n"] for i in self.sent[0]["images"]], ["a1"])
        self.assertEqual(self.sent[1], {"live": {"art": [{"n": 1}]}})
        s.look_art()
        self.assertEqual(len(self.sent), 2)  # nothing new: nothing sent

    def test_stand_in(self):
        r = self.w.resolve()
        put(r / "src/game/play.ts", "")
        msg = '\x1b[31mCould not resolve "../utils/quiz" from "src/game/play.ts"\x1b[39m'
        self.assertTrue(L.stand_in(r, msg))
        self.assertIn("export default no", (r / "src/utils/quiz.ts").read_text())
        self.assertFalse(L.stand_in(r, msg))  # there now: no endless loop
        self.assertTrue(L.stand_in(r, 'src/game/play.ts (1:9): "ask" is not exported by "src/utils/quiz.ts", imported by "src/game/play.ts".'))
        self.assertIn("export { no as ask }", (r / "src/utils/quiz.ts").read_text())
        for no in ('Could not load ./a.css?vue&type=style (imported by src/game/play.ts): ENOENT', 'Could not resolve "three" from "src/game/play.ts"',
                   'Could not resolve "../../../../x" from "src/game/play.ts"', "Unexpected token"):
            self.assertFalse(L.stand_in(r, no), no)

    def test_no_keys(self):
        os.environ["CALLBACK_SECRET"] = "k"
        L.BOX.mkdir(parents=True, exist_ok=True)
        self.assertTrue(self.shots().run(["sh", "-c", 'test -z "$CALLBACK_SECRET"'], 10, self.w))
        self.assertEqual(self.shots().run(["sh", "-c", "exit 4"], 10, self.w), 4)
        put(self.w / "stop", "")
        self.assertFalse(self.shots().run(["sleep", "5"], 10, self.w))  # the AI is done: dropped


if __name__ == "__main__":
    unittest.main()
