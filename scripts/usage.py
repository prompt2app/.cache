#!/usr/bin/env python3
"""Prints the AI usage of a job as a callback body: {"usage": {cost_usd, input, output, cache_read, cache_write}}.

Reads the Claude Code stream-json log (agent.raw.log) and adds up every "result" event (the main run and the repair
run each end with one). A 补充 written into a running AI (scripts/session.py run_stream) can start another turn in the same
run: that turn's total_cost_usd is the run's cost so far, so only what it adds counts. Prints nothing when the log has no result, so the caller can skip the callback.
The Worker charges a run past the free daily count from this (src/jobs.js chargeJob).

Usage: python3 scripts/usage.py agent.raw.log
"""
import json
import sys


def main(path):
    total = {"cost_usd": 0.0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    found = False
    last = None  # (session id, cost) of the result before
    replayed = False  # a message was written into the run since then
    try:
        lines = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line.startswith("{") or ('"result"' not in line and '"isReplay"' not in line):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "user" and ev.get("isReplay"):
            replayed = True
        if ev.get("type") != "result":
            continue
        found = True
        u = ev.get("usage") or {}
        # A resumed session can echo the previous cost without any new usage.
        if any(int(u.get(k) or 0) > 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")):
            cost = float(ev.get("total_cost_usd") or 0)
            same = last and replayed and last[0] == ev.get("session_id") and cost >= last[1]
            total["cost_usd"] += cost - last[1] if same else cost
            last = (ev.get("session_id"), cost)
            replayed = False
        total["input"] += int(u.get("input_tokens") or 0)
        total["output"] += int(u.get("output_tokens") or 0)
        total["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        total["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
    if found:
        total["cost_usd"] = round(total["cost_usd"], 6)
        print(json.dumps({"usage": total}))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "agent.raw.log")
