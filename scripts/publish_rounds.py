#!/usr/bin/env python3
"""Publish job of dev-session.yml: stores every finished round of a dev session under job-<id> in the site's private
storage (scripts/store.py; a release job-<id> only when that fails).

The session job keeps each round's files in rounds/<id>/ (source zip, icon, H5 zip; see scripts/session.py) and the
Worker serves them from its own copy meanwhile. This job runs no AI-written code, so it alone holds a token that can
write releases.

The artifact is written by the session job, where AI-written code runs, so it is never trusted for WHAT to publish:
  1. Ask the Worker (signed GET /api/factory/sessions/<SESSION_ID>/rounds) which rounds of THIS session are done and
     not deleted, with the name and sha256 of every file the Worker accepted for each:
       {"rounds":[{"id":"<uuid>","version":"1.2.0","files":[{"name":"...","sha256":"<hex>"}]}]}
     SESSION_ID comes from the workflow input, not from the artifact. No list (error, endpoint missing): nothing is
     published and the Worker keeps its copies (downloads and fetch-source.sh keep working from there).
  2. Per listed round: every listed file must be in the artifact (rounds/<id>/<name>) with the same sha256; folders
     and files the Worker did not list are ignored. One mismatch skips the whole round.
  3. Create release job-<id> with those files. When it already exists (an earlier, partial run of this job), only
     the files it lacks are uploaded; nothing is ever overwritten (no --clobber).
  4. Tell the Worker {"published":true} on the round's callback; a non-200 answer counts as a failure. When the Worker
     answers {"deleted":true} (the round was deleted meanwhile), the release just made is deleted again.

Usage:  publish_rounds.py <rounds dir>
Env:    ORIGIN (Worker origin), SESSION_ID, CALLBACK_SECRET, GITHUB_REPOSITORY, GH_TOKEN
A failing round is reported and skipped; the others are still published. Exit code 1 when anything failed.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session import FILE_NAME, UUID, get_json, post_json  # noqa: E402  (signed requests, same scheme)
import store  # noqa: E402

SHA256 = re.compile(r"^[0-9a-f]{64}$")
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def listed_rounds(origin, sid):
    """The Worker's rounds of this session: [(id, version, [(name, sha256)])], or None when it gave no list."""
    status, data = get_json(origin, f"/api/factory/sessions/{sid}/rounds")
    if status != 200 or not isinstance(data, dict) or not isinstance(data.get("rounds"), list):
        print(f"::error::the Worker gave no round list ({status}); nothing is published, the Worker keeps its copies")
        return None
    out = []
    for r in data["rounds"]:
        if not isinstance(r, dict) or not UUID.match(str(r.get("id") or "")):
            print(f"::warning::ignoring a bad round entry: {str(r)[:120]}")
            continue
        files = []
        for f in r.get("files") or []:
            name = str((f or {}).get("name") or "") if isinstance(f, dict) else ""
            digest = str((f or {}).get("sha256") or "").lower() if isinstance(f, dict) else ""
            if FILE_NAME.match(name) and SHA256.match(digest):
                files.append((name, digest))
            else:
                print(f"::warning::round {r['id']}: ignoring a bad file entry {str(f)[:120]}")
        version = str(r.get("version") or "")
        out.append((r["id"], version if SEMVER.match(version) else "", files))
    return out


def round_dir(base, jid):
    # download-artifact puts the artifact's top folders under <base>; accept <base>/rounds/<id> too.
    for d in (base / jid, base / "rounds" / jid):
        if d.is_dir() and not d.is_symlink():
            return d
    return None


def verified_files(base, jid, files):
    """The artifact's copies of the listed files, each checked against the Worker's sha256. None on any mismatch."""
    d = round_dir(base, jid)
    if d is None:
        print(f"::warning::round {jid}: not in the artifact")
        return None
    paths = []
    for name, digest in files:
        p = d / name
        if p.is_symlink() or not p.is_file():
            print(f"::warning::round {jid}: {name} is missing from the artifact")
            return None
        if sha256_of(p) != digest:
            print(f"::warning::round {jid}: {name} differs from the file the Worker accepted")
            return None
        paths.append(p)
    return paths


def release_assets(tag, repo):
    """Asset names of release tag, or None when it does not exist."""
    r = subprocess.run(["gh", "release", "view", tag, "--repo", repo, "--json", "assets"], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    try:
        return {a.get("name") for a in json.loads(r.stdout).get("assets") or []}
    except (ValueError, AttributeError):
        return set()


def publish_round(jid, version, paths, repo):
    tag = f"job-{jid}"
    names = [p.name for p in paths]
    # The site's private storage first (scripts/store.py): only the files it lacks, never overwriting.
    stored = store.names(tag)
    if stored is not None:
        missing = [str(p) for p in paths if p.name not in stored]
        if not missing or store.put(tag, missing):
            return True
    print(f"::warning::round {jid}: private storage failed, publishing to the release instead")
    existing = release_assets(tag, repo)
    if existing is None:
        src = next((n for n in names if n.endswith("-source.zip")), "")
        slug = src[: -len(f"-{version}-source.zip")] if version and src.endswith(f"-{version}-source.zip") else ""
        slug = slug if re.match(r"^[a-z0-9-]{1,60}$", slug) else "app"
        notes = f"{slug} {version}，由 prompt2app 自动生成。\n\n" + "\n".join(f"- {n}" for n in names)
        created = subprocess.run([
            "gh", "release", "create", tag, *map(str, paths), "--repo", repo,
            "--title", f"{slug} {version} ({jid[:8]})".replace("  ", " "), "--notes", notes, "--latest=false",
        ])
        if created.returncode == 0:
            return True
        existing = release_assets(tag, repo)
        if existing is None:
            return False
    # The release exists (a partial earlier run, or created meanwhile): add only what it lacks, never overwrite.
    missing = [str(p) for p in paths if p.name not in existing]
    if not missing:
        return True
    return subprocess.run(["gh", "release", "upload", tag, *missing, "--repo", repo]).returncode == 0


def main():
    base = Path(sys.argv[1] if len(sys.argv) > 1 else "rounds")
    origin = os.environ.get("ORIGIN", "").rstrip("/")
    sid = os.environ.get("SESSION_ID", "")
    if not re.match(r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?$", origin):
        print("::error::ORIGIN is missing or malformed")
        return 1
    if not UUID.match(sid):
        print("::error::SESSION_ID is missing or malformed")
        return 1
    repo = os.environ["GITHUB_REPOSITORY"]
    rounds = listed_rounds(origin, sid)
    if rounds is None:
        return 1
    listed = {jid for jid, _, _ in rounds}
    for parent in (base, base / "rounds"):
        if parent.is_dir():
            for d in parent.iterdir():
                if d.is_dir() and UUID.match(d.name) and d.name not in listed:
                    print(f"::notice::{d.name} is in the artifact but not a done round of this session; skipped")
    bad = 0
    done = 0
    for jid, version, files in rounds:
        if not files:
            print(f"::warning::round {jid}: the Worker lists no files")
            bad += 1
            continue
        paths = verified_files(base, jid, files)
        if paths is None or not publish_round(jid, version, paths, repo):
            print(f"::warning::round {jid}: not published; the Worker keeps its copy")
            bad += 1
            continue
        status, data = post_json(f"{origin}/api/callback/{jid}", {"published": True})
        if status != 200:
            print(f"::warning::round {jid}: published, but the Worker answered {status} {data}; it keeps its copy")
            bad += 1
            continue
        if isinstance(data, dict) and data.get("deleted"):
            # Deleted while the session ran: its files must not stay (stored or, after a fallback, in a release).
            removed = store.delete(f"job-{jid}")
            if release_assets(f"job-{jid}", repo) is not None:
                removed = subprocess.run(["gh", "release", "delete", f"job-{jid}", "--repo", repo, "--cleanup-tag", "--yes"]).returncode == 0 and removed
            print(f"round {jid}: deleted meanwhile, files removed again (ok={removed})")
            if not removed:
                bad += 1
            continue
        done += 1
        print(f"published round {jid}")
    print(f"{done} round(s) published, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
