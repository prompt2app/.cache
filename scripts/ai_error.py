#!/usr/bin/env python3
"""Did a Claude Code run end because the AI service failed (not because the code was hard)?

    python3 scripts/ai_error.py <agent.raw.log> [byte offset]   -> prints {"kind": ..., "detail": ...} or nothing

kind: "auth"  the account / key was refused (401 / 403, disabled, suspended: what a banned account looks like)
      "quota" out of credit or rate limited (402 / 429)
      "down"  the service did not answer (5xx, overloaded, connection errors)
Used by build-app.yml and scripts/session.py to move a run to the next model the Worker listed (src/engine.js), and
reported to the Worker as `ai_errors` so that service is skipped for a while.

Only the run's own end counts: a run whose result event is a success is never an AI error, whatever the log says
(the app's code and tests can print 403 too). Read: the result event, "API Error" texts of the agent, api_retry
events, and the last lines that are not JSON (the CLI's own stderr).
"""
import json
import re
import sys

AUTH = re.compile(r"\b(401|403)\b|authentication_error|permission_error|invalid[ _-]?(x-)?api[ _-]?key|"
                  r"account (has been |is )?(disabled|suspended|banned|deactivated)|organization (has been )?disabled|"
                  r"oauth token|token (has )?expired|unauthori[sz]ed|forbidden", re.I)
QUOTA = re.compile(r"\b(402|429)\b|rate[ _]limit|quota|credit balance|insufficient[ _](balance|credit|funds|quota)|"
                   r"billing|usage limit|(rate|usage|spend(ing)?) limit exceeded", re.I)
DOWN = re.compile(r"\b5\d\d\b|overloaded|connection (error|refused|reset)|econnreset|etimedout|timed? ?out|"
                  r"fetch failed|socket hang up|service unavailable|bad gateway|upstream", re.I)


def classify(text):
    for kind, rx in (("auth", AUTH), ("quota", QUOTA), ("down", DOWN)):
        if rx.search(text):
            return kind
    return None


def check(path, start=0):
    try:
        with open(path, "rb") as f:
            f.seek(start)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    result = None
    api_texts, plain = [], []
    for line in lines:
        s = line.strip()
        if not s:
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            plain.append(s)
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type")
        if t == "result":
            result = ev
        elif t == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                txt = c.get("text") if isinstance(c, dict) else None
                if isinstance(txt, str) and txt.lstrip().startswith("API Error"):
                    api_texts.append(txt[:500])
        elif t == "system" and ev.get("subtype") == "api_retry":
            api_texts.append(f"{ev.get('error_status', '')} {ev.get('error', '')}"[:500])
    if result is not None:
        # Some CLIs return a successful result event even when the selected model is unavailable.
        text = str(result.get("result") or "").strip()
        if re.fullmatch(r"There's an issue with the selected model \([^)]+\)\. It may not exist or you may not have access to it\.", text):
            return {"kind": "down", "detail": text[:300]}
        sub = str(result.get("subtype") or "")
        if not result.get("is_error") and sub == "success":
            return None
        if sub == "error_max_turns":
            return None  # the agent worked until the turn limit: not a service failure
        # Only a run that ENDED on an API error: retries the CLI got past (api_retry) and then failed for another
        # reason are not a service failure.
        if not text.lstrip().startswith("API Error"):
            return None
        texts = [text] + api_texts[-3:]
    else:
        # No result event: the CLI died. Only its last words and the agent's API errors count.
        texts = api_texts[-3:] + plain[-20:]
        if not any(re.search(r"api error|error", t, re.I) for t in texts):
            return None
    joined = "\n".join(texts)
    kind = classify(joined)
    return {"kind": kind, "detail": joined.strip()[-300:]} if kind else None


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: ai_error.py <agent.raw.log> [offset]")
    got = check(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    if got:
        print(json.dumps(got, ensure_ascii=False))
