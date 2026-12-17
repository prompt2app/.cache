#!/usr/bin/env python3
"""Publishes one platform's files as soon as that platform is built, so the user can download it
before the slower platforms finish (publish.py still sends the final done callback with every file).

Usage:  publish_platform.py <windows|macos|android|web>
        ("web" covers h5 and weixin, which one job builds.)

Runs in its own small job after the platform's build job: the build jobs run AI-written code and keep a
read-only token; only this job and publish.py may write the job's files (scripts/store.py).

Environment: JOB_ID, SLUG, PLATFORMS, MODE, GITHUB_REPOSITORY, GH_TOKEN, ARTIFACT_DIR (same as publish.py),
plus CALLBACK_URL / CALLBACK_SECRET for scripts/callback.sh. Failures here only print a warning: the
final publish step uploads the same files again.
"""
import os
import sys
import time

import publish
import store


def upload(job_id, slug, version, names):
    tag = f"job-{job_id}"
    paths = [str(publish.OUT / n) for n in names]
    # The site's private storage (scripts/store.py), once more after a pause; never a public release.
    if store.put(tag, paths):
        return
    time.sleep(60)
    if store.put(tag, paths):
        return
    raise SystemExit("::error::private storage failed")


def main():
    group = sys.argv[1] if len(sys.argv) > 1 else ""
    platforms = ["h5", "weixin"] if group == "web" else [group]
    requested = [p for p in os.environ.get("PLATFORMS", "").split(",") if p in publish.RULES]
    platforms = [p for p in platforms if p in requested]
    if not platforms:
        return 0

    source = publish.ARTIFACTS / "source" / "source.zip"
    if not source.exists():
        print("::warning::no source.zip, skipping early publish")
        return 0
    job_id = os.environ["JOB_ID"]
    slug = os.environ.get("SLUG") or "app"
    app, version = publish.read_meta(source, slug)
    slug = "".join(c for c in (app.get("slug") or slug).lower() if c.isalnum() or c == "-")[:60] or slug
    publish.OUT.mkdir(exist_ok=True)

    for platform in platforms:
        files = publish.collect(platform, slug, version)
        if not files:
            continue  # this target failed (the web job reports that itself)
        try:
            upload(job_id, slug, version, [f["name"] for f in files])
        except (subprocess.CalledProcessError, OSError) as err:
            print(f"::warning::early publish of {platform} failed: {err}")
            continue
        publish.report({"status": "building", "platform": platform, "platform_status": "ok", "files": files})
        print(f"published {platform}: {[f['name'] for f in files]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
