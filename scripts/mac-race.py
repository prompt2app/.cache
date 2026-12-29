#!/usr/bin/env python3
"""Two requests for a macOS runner, the first one served wins (build-app.yml: macos, macos-2).

GitHub asks for a runner at once and then only every 5 minutes, and gives up after 15: a request that misses the first
round waits 5 or 10 minutes even when machines are free again seconds later. A second request has its own first round.

  mac-race.py wait   up to a minute for `macos` to get a runner; hedge=true when it did not
  mac-race.py pick   until one of the two has a runner; drop=<the other one>, which is then cancelled

Env: GH_TOKEN, GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_OUTPUT. Only the standard library.
"""
import json
import os
import sys
import time
import urllib.request

FIRST, SECOND = "macos", "macos-2"


def jobs():
    url = f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}/jobs?per_page=100"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return {j["name"]: j for j in json.load(r)["jobs"]}


def started(job):
    # A job GitHub gave up on is "completed" too, but never had a runner.
    return bool(job and job.get("runner_name"))


def over(job):
    return bool(job and job.get("status") == "completed")


def need_hedge(all_jobs):
    """True: ask again. False: running. None: keep waiting."""
    first = all_jobs.get(FIRST)
    if started(first):
        return False
    return True if over(first) else None


def loser(all_jobs):
    """The job to cancel, "" when there is none, None: keep waiting."""
    first, second = all_jobs.get(FIRST), all_jobs.get(SECOND)
    if started(first):
        return "" if over(second) else SECOND
    if started(second):
        return "" if over(first) else FIRST
    return "" if over(first) and over(second) else None


def poll(decide, seconds, every, fallback):
    end = time.monotonic() + seconds
    while True:
        try:
            answer = decide(jobs())
        except (OSError, ValueError, KeyError) as err:
            print(f"::warning::could not read the jobs of this run: {err}")
            answer = None
        if answer is not None:
            return answer
        if time.monotonic() >= end:
            return fallback
        time.sleep(every)


def main():
    if sys.argv[1] == "wait":
        line = f"hedge={'true' if poll(need_hedge, 45, 5, True) else 'false'}"
    else:
        line = f"drop={poll(loser, 17 * 60, 10, '')}"
    print(line)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(line + "\n")


if __name__ == "__main__":
    main()
