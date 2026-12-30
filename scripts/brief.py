#!/usr/bin/env python3
"""Sends the web pages read for a new app (scripts/read-web.sh) to its page: titles, sizes and small copies of the
pictures, shown under 参考素材 in the 需求文档 while the AI works (the Worker's src/brief.js; private to the owner).

Usage:  python3 scripts/brief.py <work-dir>
Env:    CALLBACK_URL, CALLBACK_SECRET
Best effort: always exits 0. The log is public: counts only.
"""
import base64
import io
import json
import os
import sys

import activity

SIDE, MAX_BYTES, BATCH = 1400, 650_000, 2_000_000


def small(path):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((SIDE, SIDE * 2))
    for q in (80, 65, 50, 35):
        out = io.BytesIO()
        im.save(out, "JPEG", quality=q, optimize=True)
        if out.tell() <= MAX_BYTES:
            return out.getvalue()
    return b""


def main():
    work, secret = sys.argv[1], os.environ.get("CALLBACK_SECRET", "")
    if not secret or not activity.brief_url():
        print("::warning::brief: no callback address or key")
        return
    try:
        with open(f"{work}/ref-web/result.json", encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        r = {"pages": [], "failed": sys.argv[2:]}  # stopped half way: nothing counts as read
    pics, batch, size, sent = activity.brief_pics(work), [], 0, 0
    # The pictures first: the page asks for them as soon as it knows of them.
    for i, name in enumerate(pics):
        try:
            data = small(f"{work}/ref-web/{name}")
        except Exception as e:  # noqa: BLE001
            print(f"::warning::brief: a picture was skipped ({type(e).__name__})")
            continue
        if not data:
            continue
        if batch and size + len(data) > BATCH:
            activity.post_brief({"images": batch}, secret)
            batch, size = [], 0
        batch.append({"n": i + 1, "d": base64.b64encode(data).decode()})
        size += len(data)
        sent += 1
    if batch:
        activity.post_brief({"images": batch}, secret)
    sources = [{"url": p["url"], "title": p["title"], "chars": p["chars"], "pics": len(p["images"]), "ok": True} for p in r["pages"]]
    sources += [{"url": u, "title": "", "chars": 0, "pics": 0, "ok": False} for u in r["failed"]]
    activity.post_brief({"sources": sources, "pics": pics}, secret)
    print(f"brief: {len(sources)} pages, {sent} pictures sent")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:  # noqa: BLE001
        print(f"::warning::brief: {type(err).__name__} {getattr(err, 'code', '')}")
    sys.exit(0)
