#!/usr/bin/env python3
"""A dev session: pictures of a 补充 are fetched with our user-agent, and a source over the limit names what is big."""
import importlib.util
import os
import sys
import tempfile
import threading
import types
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("session", HERE / "session.py")
session = importlib.util.module_from_spec(spec)
spec.loader.exec_module(session)
cls = next(c for c in vars(session).values() if isinstance(c, type) and hasattr(c, "supplement_images"))


class Site(BaseHTTPRequestHandler):
    def do_GET(self):  # like Cloudflare: urllib's own name is refused
        ok = not self.headers.get("user-agent", "").startswith("Python-urllib") and self.headers.get("X-P2A-Signature")
        self.send_response(200 if ok else 403)
        self.send_header("content-type", "image/png")
        self.end_headers()
        self.wfile.write(b"png" if ok else b"error code: 1010")

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=server.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as tmp:
    me = types.SimpleNamespace(work=Path(tmp), api=lambda p: f"http://127.0.0.1:{server.server_port}{p}")
    assert cls.supplement_images(me, "job", 2, 3) == ["ref-2.png", "ref-3.png"]
    assert (Path(tmp) / "ref-3.png").read_bytes() == b"png"

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "demo-1.0.0-source.zip"
    with zipfile.ZipFile(path, "w") as z:
        for i in range(200):
            z.writestr(f"demo/public/drawio/shapes/{i % 20}/{i}.js", os.urandom(5000))
        z.writestr("demo/models/voice.onnx", os.urandom(500_000))
        z.writestr("demo/src/App.vue", "x")
    names = [n for n, _ in session.big_parts(path)]
    assert names == ["public/drawio/shapes", "models/voice.onnx"], names
    session.MAX_UPLOAD = 1024 * 1024
    text = session.too_big_message(path)
    assert "1 MB 的上限" in text and "public/drawio/shapes（1 MB）" in text and "重发还会失败" in text, text
    print(text)
print("ok")
