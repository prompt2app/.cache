#!/usr/bin/env python3
"""A dev session: pictures of a 补充 are fetched with our user-agent, a big file goes to the private storage, and a source
over the limit names what is big."""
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
    session.MAX_SOURCE = 1024 * 1024
    text = session.too_big_message(path)
    assert "1 MB 的上限" in text and "public/drawio/shapes（1 MB）" in text and "重发还会失败" in text, text
    assert "联网" not in text, text  # never against a request for offline use
    print(text)

    # Over MAX_UPLOAD: stored, then noted with the Worker; taken back when the round is gone meanwhile.
    calls = []
    session.MAX_UPLOAD = 1024
    session.store.put_file = lambda tag, p: calls.append(("put", tag, p.name)) or True
    session.store.delete = lambda tag: calls.append(("delete", tag))
    answer = [200, {"ok": True}]
    session.post_json = lambda url, obj: calls.append(("note", url, obj["name"], len(obj["sha256"]))) or answer
    assert session.upload_file("https://x", "j1", path) is True
    assert calls == [("put", "job-j1", path.name), ("note", "https://x/api/factory/jobs/j1/stored", path.name, 64)], calls
    answer[:] = [409, {"error": "x"}]
    assert session.upload_file("https://x", "j1", path) is False and calls[-1] == ("delete", "job-j1"), calls

    assert session.publish.preview_fits(path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("demo-web/index.html", b"0" * (81 * 1024 * 1024))
    assert not session.publish.preview_fits(path)
    # The H5 site is what the preview shows; the web preview only without one.
    small = Path(tmp) / "small.zip"
    with zipfile.ZipFile(small, "w") as z:
        z.writestr("demo-h5/index.html", "x")
    big = lambda h5, web: session.publish.preview_too_big([{"kind": "h5-zip", "name": p.name} for p in h5], tmp, web)
    assert big([path], []) and big([], [path]) and big([path], [small])
    assert not big([small], [path]) and not big([], []) and not big([], [small])
    small.write_bytes(b"not a zip")
    assert not big([small], [])
print("ok")
