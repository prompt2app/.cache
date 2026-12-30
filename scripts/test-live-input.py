#!/usr/bin/env python3
"""scripts/live-input.py and the cost of a run with several turns (scripts/usage.py). Run: python3 scripts/test-live-input.py"""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage  # noqa: E402
live = importlib.import_module("live-input")

JOB = "11111111-1111-4111-8111-111111111111"


def cost(events):
    with tempfile.NamedTemporaryFile("w", suffix=".log") as f:
        f.write("".join(json.dumps(e) + "\n" for e in events))
        f.flush()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            usage.main(f.name)
    return json.loads(out.getvalue())["usage"]["cost_usd"]


def result(c, sid="s"):
    return {"type": "result", "session_id": sid, "total_cost_usd": c, "usage": {"output_tokens": 5}}


REPLAY = {"type": "user", "isReplay": True, "message": {"content": "x"}}


class Test(unittest.TestCase):
    def test_cost(self):
        self.assertAlmostEqual(cost([REPLAY, result(1), REPLAY, result(1.5)]), 1.5)  # a second turn of one run
        self.assertAlmostEqual(cost([REPLAY, result(1), result(1.5)]), 2.5)  # the repair run (--continue) is a run of its own
        self.assertAlmostEqual(cost([result(1), result(2)]), 3)
        self.assertAlmostEqual(cost([REPLAY, result(1), REPLAY, result(1.5, "t")]), 2.5)  # another model, a new conversation

    def test_check(self):
        env = {"CALLBACK_URL": f"https://x.dev/api/callback/{JOB}", "CALLBACK_SECRET": "k", "JOB_ID": JOB}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(live.main(["check"]), 0)
            with mock.patch.dict(os.environ, {"CALLBACK_SECRET": ""}):
                self.assertEqual(live.main(["check"]), 1)
            with mock.patch.object(live.session, "INJECT", False):
                self.assertEqual(live.main(["check"]), 1)

    def test_request(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "REQUEST.md")
            p.write_text("做一个记账本\n", encoding="utf-8")
            a = live.Added(p)
            for t in ("加导出", "用蓝色", "加导出"):
                a.append(t)
            s = p.read_text(encoding="utf-8")
            self.assertEqual((s.count("加导出"), s.count("用蓝色"), s.count(live.HEAD)), (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
