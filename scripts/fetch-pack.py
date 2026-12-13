#!/usr/bin/env python3
"""Downloads a job's private rules pack from the prompt2app Worker into a directory outside the workspace.

Usage:  scripts/fetch-pack.py <dest-dir> [pack]        (pack defaults to "video")
Env:    CALLBACK_URL     the job's callback URL; the Worker origin is taken from it
        CALLBACK_SECRET  HMAC key shared with the Worker
        JOB_ID

Sends GET /api/factory/jobs/<JOB_ID>/<pack>-pack, signed like scripts/fetch-images.sh: HMAC-SHA256 over
"<unix time>.<nonce>.GET <path>", a one-time nonce, valid for 5 minutes. The signature is masked in the Actions log.
The Worker answers {"settings": {...}, "canary": "...", "files": {"NAME": "text", ...}} and lets a job fetch it only
a few times.

PACK_OPTIONAL=1 (the clone pack, asked for on every new app): the Worker's 404 "not a clone job" is not an error,
the script prints one line and exits 3, nothing written.

Writes every file plus settings.json and canary.txt into <dest-dir> (mode 600, directory 700). This repository and
its logs are public: nothing of the content is ever printed, only names and sizes. Exit 1 with a clear message when
the pack cannot be fetched.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
RESERVED = {"settings.json", "canary.txt"}
TRIES = 3


def signed_headers(secret, path):
    ts = str(int(time.time()))
    nonce = secrets.token_hex(16)
    sig = hmac.new(secret.encode(), f"{ts}.{nonce}.GET {path}".encode(), hashlib.sha256).hexdigest()
    print(f"::add-mask::{sig}", flush=True)
    return {"X-P2A-Timestamp": ts, "X-P2A-Nonce": nonce, "X-P2A-Signature": f"sha256={sig}"}


def fail(msg):
    print(f"::error::{msg}", flush=True)
    sys.exit(1)


def fetch(origin, path, secret):
    """Returns the parsed pack, or raises RuntimeError with a short reason (no content)."""
    req = urllib.request.Request(origin + path, headers={**signed_headers(secret, path), "accept": "application/json",
                                                        "user-agent": "prompt2app-factory"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        # The Worker's error bodies are short plain-text reasons, never pack content.
        reason = e.read(200).decode("utf-8", "replace").strip().replace("\n", " ")
        raise RuntimeError(f"HTTP {e.code} {reason}".strip()) from None
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"network error: {type(e).__name__}") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("the answer is not JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict) or not data["files"]:
        raise RuntimeError("the answer has no files")
    if not isinstance(data.get("settings"), dict):
        raise RuntimeError("the answer has no settings")
    if not isinstance(data.get("canary"), str) or len(data["canary"]) < 8:
        raise RuntimeError("the answer has no canary")
    for name, text in data["files"].items():
        if not isinstance(name, str) or not NAME_RE.match(name) or name in RESERVED or not isinstance(text, str):
            raise RuntimeError("the answer has a bad file entry")
    return data


def write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)


def main():
    if len(sys.argv) not in (2, 3):
        print("usage: fetch-pack.py <dest-dir> [pack]", file=sys.stderr)
        return 2
    dest = Path(sys.argv[1])
    pack = sys.argv[2] if len(sys.argv) == 3 else "video"
    if not re.match(r"^[a-z]{1,20}$", pack):
        print("pack must be a lowercase word", file=sys.stderr)
        return 2
    url, secret, job = os.environ.get("CALLBACK_URL", ""), os.environ.get("CALLBACK_SECRET", ""), os.environ.get("JOB_ID", "")
    if not url or not secret or not re.match(r"^[0-9a-f-]{36}$", job):
        fail("拿不到制作规则：CALLBACK_URL / CALLBACK_SECRET / JOB_ID 没有设置")
    origin = url.split("/api/callback/", 1)[0].rstrip("/")
    path = f"/api/factory/jobs/{job}/{pack}-pack"

    data, why = None, ""
    for attempt in range(1, TRIES + 1):
        try:
            data = fetch(origin, path, secret)
            break
        except RuntimeError as e:
            why = str(e)
            print(f"{pack} pack: attempt {attempt} failed ({why})", flush=True)
            # 4xx other than a clock/nonce problem will not get better by trying again (410 = fetched too often).
            m = re.match(r"HTTP (\d+)", why)
            if m and 400 <= int(m.group(1)) < 500 and int(m.group(1)) not in (401, 408, 409, 429):
                break
            if attempt < TRIES:
                time.sleep(3 * attempt)
    if data is None and os.environ.get("PACK_OPTIONAL") == "1" and why.startswith("HTTP 404"):
        print(f"{pack} pack: none for this job", flush=True)
        return 3
    if data is None:
        fail(f"拿不到制作规则（{why[:200]}），没法开始制作")

    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)
    total = 0
    for name, text in data["files"].items():
        write_private(dest / name, text)
        total += len(text.encode("utf-8"))
    write_private(dest / "settings.json", json.dumps(data["settings"], ensure_ascii=False, indent=2))
    write_private(dest / "canary.txt", data["canary"])
    print(f"{pack} pack: {len(data['files'])} files, {total} bytes -> {dest}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
