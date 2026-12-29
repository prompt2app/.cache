#!/usr/bin/env python3
"""A dev session round's package(): the source zip is read while it exists, and the platform states are right."""
import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("session", HERE / "session.py")
session = importlib.util.module_from_spec(spec)
spec.loader.exec_module(session)
cls = next(c for c in vars(session).values() if isinstance(c, type) and hasattr(c, "package"))


def run(files, plats):
    with tempfile.TemporaryDirectory() as tmp:
        work, rounds = Path(tmp) / "work", Path(tmp) / "rounds"
        meta = {"name": "Demo", "slug": "demo", "version": "1.7.0", "description": "x"}
        for rel, text in {"app.json": json.dumps(meta), **files}.items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text, encoding="utf-8")
        me = types.SimpleNamespace(work=work, rounds=rounds)
        _, slug, version, out, states = cls.package(me, "job", plats, False)
        assert (slug, version) == ("demo", "1.7.0"), (slug, version)
        assert (rounds / "job" / out[0]["name"]).stat().st_size > 0
        return states


TAURI = {"src-tauri/tauri.conf.json": "{}"}
GRADLE = {"gradlew": "", "settings.gradle": ""}
assert run(TAURI, ["windows"]) == {"windows": "unbuilt"}
assert run(GRADLE, ["android", "windows"]) == {"android": "unbuilt", "windows": "skipped"}
assert run({**GRADLE, "desktop/src-tauri/tauri.conf.json": "{}"}, ["android", "windows"]) == {"android": "unbuilt", "windows": "unbuilt"}
print("ok")
