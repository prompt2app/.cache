#!/usr/bin/env python3
"""Job files in the site's private storage (instead of this repo's public releases).

Usage:
  scripts/store.py put    <tag> <file>...      store files (replacing ones of the same name)
  scripts/store.py list   <tag>                print the stored names, one per line
  scripts/store.py get    <tag> <name> <out>   download one file
  scripts/store.py round  <tag> <name> <out>   download one file of a dev session round that is not published yet
  scripts/store.py delete <tag>                delete every file of the tag

<tag> is what the release used to be called: job-<id> or jeecgfull-<id>.
Env: ORIGIN (site origin; else taken from CALLBACK_URL), CALLBACK_SECRET (HMAC key shared with the site).
Every request is signed like scripts/callback.sh: HMAC-SHA256 over "<unix time>.<nonce>.<raw>", where <raw> names
the method and path (and a SHA-256 where there is a body); see the site's src/factoryfiles.js.
Exit status 0 on success, 1 on failure (callers fall back to the release).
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

SINGLE_MAX = 90 * 1024 * 1024  # one request; the site takes up to 95 MB
PART_BYTES = 64 * 1024 * 1024  # multipart parts (R2: >= 5 MB, all the same size but the last)
TAG = re.compile(r"^(?:job|jeecgfull)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,160}$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def origin():
    o = os.environ.get("ORIGIN", "").rstrip("/")
    if not o:
        cb = os.environ.get("CALLBACK_URL", "")
        o = cb.split("/api/callback/")[0] if "/api/callback/" in cb else ""
    return o


def configured():
    return bool(origin() and os.environ.get("CALLBACK_SECRET"))


def request(method, path, raw, body=None, query="", headers=None, timeout=600, tries=4):
    """(status, bytes). Signs `raw`; retries network errors and 5xx (with a fresh nonce each time)."""
    secret = os.environ["CALLBACK_SECRET"].encode()
    url = origin() + path + (("?" + query) if query else "")
    status, data = 0, b""
    for attempt in range(tries):
        ts, nonce = str(int(time.time())), secrets.token_hex(16)
        sig = hmac.new(secret, f"{ts}.{nonce}.{raw}".encode(), hashlib.sha256).hexdigest()
        h = {"X-P2A-Timestamp": ts, "X-P2A-Nonce": nonce, "X-P2A-Signature": f"sha256={sig}",
             "User-Agent": "p2a-factory"}
        h.update(headers or {})
        payload = body() if callable(body) else body
        if payload is not None:
            h["Content-Length"] = str(len(payload))
        req = urllib.request.Request(url, data=payload, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            status, data = e.code, e.read()
            if status < 500:
                return status, data
        except (urllib.error.URLError, OSError) as e:
            status, data = 0, str(e).encode()
        if attempt + 1 < tries:
            time.sleep(min(30, 3 * (2 ** attempt)))
    return status, data


def put_file(tag, path):
    path = Path(path)
    name = path.name
    if not NAME.match(name):
        log(f"::warning::bad file name {name!r}, not stored")
        return False
    url_path = f"/api/factory/store/{tag}/{name}"
    size = path.stat().st_size
    if size <= SINGLE_MAX:
        body = path.read_bytes()
        sha = hashlib.sha256(body).hexdigest()
        status, data = request("PUT", url_path, f"PUT {url_path} {sha}", body, headers={"X-P2A-Sha256": sha,
                               "Content-Type": "application/octet-stream"})
        if status == 200:
            return True
        log(f"::warning::storing {name} failed: HTTP {status} {data[:200]!r}")
        return False
    status, data = request("POST", url_path, f"POST {url_path} create", b"", query="mpu=create")
    if status != 200:
        log(f"::warning::storing {name} failed to start: HTTP {status} {data[:200]!r}")
        return False
    upload_id = json.loads(data)["upload_id"]
    q_id = urllib.request.quote(upload_id, safe="")
    parts = []
    with path.open("rb") as f:
        n = 0
        while True:
            chunk = f.read(PART_BYTES)
            if not chunk:
                break
            n += 1
            status, data = request("PUT", url_path, f"PUT {url_path} {upload_id} {n}", chunk,
                                   query=f"mpu={q_id}&part={n}", headers={"Content-Type": "application/octet-stream"})
            if status != 200:
                log(f"::warning::storing {name} part {n} failed: HTTP {status} {data[:200]!r}")
                request("DELETE", url_path, f"DELETE {url_path} {upload_id}", None, query=f"mpu={q_id}", tries=2)
                return False
            parts.append(json.loads(data))
    done = json.dumps({"parts": parts}).encode()
    sha = hashlib.sha256(done).hexdigest()
    status, data = request("POST", url_path, f"POST {url_path} complete {upload_id} {sha}", done,
                           query=f"mpu={q_id}&complete=1", headers={"Content-Type": "application/json"})
    if status != 200:
        log(f"::warning::storing {name} failed to finish: HTTP {status} {data[:200]!r}")
        return False
    return True


def put(tag, paths):
    """True when every file was stored."""
    if not configured():
        log("::warning::ORIGIN/CALLBACK_URL or CALLBACK_SECRET missing: files not stored")
        return False
    ok = True
    for p in paths:
        if put_file(tag, p):
            print(f"stored {tag}/{Path(p).name}", flush=True)
        else:
            ok = False
    return ok


def names(tag):
    """Stored names of a tag, or None when the site could not be asked."""
    if not configured():
        return None
    path = f"/api/factory/store/{tag}"
    status, data = request("GET", path, f"GET {path}", None)
    if status != 200:
        log(f"::warning::listing {tag} failed: HTTP {status}")
        return None
    return [f["name"] for f in json.loads(data)["files"]]


def get(tag, name, out):
    if not configured() or not NAME.match(name):
        return False
    path = f"/api/factory/store/{tag}/{name}"
    status, data = request("GET", path, f"GET {path}", None)
    if status != 200:
        return False
    Path(out).write_bytes(data)
    return True


def get_round(tag, name, out):
    """A dev session round keeps its files on the site until the session ends; only then are they put in the storage."""
    if not configured() or not NAME.match(name) or not tag.startswith("job-"):
        return False
    path = f"/api/factory/jobs/{tag[len('job-'):]}/files/{name}"
    status, data = request("GET", path, f"GET {path}", None)
    if status != 200:
        return False
    Path(out).write_bytes(data)
    return True


def delete(tag):
    if not configured():
        return False
    path = f"/api/factory/store/{tag}"
    status, _ = request("DELETE", path, f"DELETE {path}", None)
    return status == 200


def main(argv):
    if len(argv) < 3 or argv[1] not in ("put", "list", "get", "round", "delete") or not TAG.match(argv[2]):
        log(__doc__)
        return 2
    cmd, tag = argv[1], argv[2]
    if cmd == "put":
        return 0 if argv[3:] and put(tag, argv[3:]) else 1
    if cmd == "list":
        found = names(tag)
        if found is None:
            return 1
        print("\n".join(found))
        return 0
    if cmd == "get":
        return 0 if len(argv) == 5 and get(tag, argv[3], argv[4]) else 1
    if cmd == "round":
        return 0 if len(argv) == 5 and get_round(tag, argv[3], argv[4]) else 1
    return 0 if delete(tag) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
