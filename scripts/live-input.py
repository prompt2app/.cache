#!/usr/bin/env python3
"""补充 while a NEW app is being written: Claude Code with stream-json input, so what the user adds on the page reaches the
AI that is already working (the 修改 rounds of a dev session do the same: scripts/session.py run_stream, reused here).

    live-input.py check                       exit 0 when it can be used in this job
    live-input.py <log> <claude args> ...     runs `claude <args>` with the -p text as the first message; its output is
                                              appended to <log>; exit code of Claude Code

scripts/claude-run.sh calls it when LIVE_INPUT=1 (build-app.yml, the step that builds a new app); otherwise, or when the
check fails, Claude Code is started the plain way. Runs in the workspace. While it runs it tells the Worker every 5 s
that its AI takes 补充 (POST /api/factory/jobs/<id>/alive) and writes the ones it gets into the conversation; they are
also added to REQUEST.md, so a second model (claude-run.sh) and the repair run know them too.
"""
import os
import re
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session  # noqa: E402

CALLBACK = re.compile(r"^(https?://[^/]+)/api/callback/([0-9a-f-]{36})$")
TIMEOUT = 85 * 60  # the job itself ends after 90 minutes
HEAD = "## Added by the user while the app was being built (part of the same request)"
NOTE = ("The user added this to the request while you are building the app. It belongs to the same request: first say in one "
        "short sentence, in the user's language, that you have it and what you will do; then build it together with the "
        "rest. When you have written ref-brief.json, update it at once so that it covers this too (the user sees it on "
        "the page; do not name that file to the user). Mention it in your closing summary.\n\n<supplement>\n{text}\n</supplement>")


class Added(list):
    """session.round_supps: each 补充 handed to the AI is written to REQUEST.md as well (once)."""

    def __init__(self, request):
        super().__init__()
        self.request = request

    def append(self, text):
        super().append(text)
        try:
            old = self.request.read_text(encoding="utf-8", errors="replace")
            if f"\n- {text}\n" in old:
                return
            with open(self.request, "a", encoding="utf-8") as f:
                f.write(("" if HEAD in old else f"\n\n{HEAD}\n") + f"\n- {text}\n")
        except OSError as err:
            session.log(f"::warning::REQUEST.md: {type(err).__name__}")


class Run(session.Session):
    """Only what run_stream needs: no dev session, no git snapshot."""

    def __init__(self, origin, work):
        self.origin, self.work = origin, work
        self.cancel = threading.Event()
        self.proc_lock, self.alive_lock = threading.Lock(), threading.Lock()
        self.proc = None
        self.injecting, self.acks, self.supp_queue, self.supp_seen = False, [], [], set()
        self.round_supps = Added(work / "REQUEST.md")

    def budget(self, wanted):
        return wanted


def job():
    m = CALLBACK.match(os.environ.get("CALLBACK_URL", ""))
    if not m or not os.environ.get("CALLBACK_SECRET") or m.group(2) != os.environ.get("JOB_ID", ""):
        return None
    return m.groups()


def main(argv):
    found = job()
    if argv[:1] == ["check"]:
        return 0 if found and session.INJECT else 1
    log, args = argv[0], argv[1:]
    i = args.index("-p")
    prompt = args[i + 1]
    cmd = ["claude", "-p", "--input-format", "stream-json", "--replay-user-messages", *args[:i], *args[i + 2:]]
    session.SUPPLEMENT_NOTE = NOTE
    # Not into the agent's log: scripts/ai_error.py reads its plain lines as Claude Code's own errors.
    notes = open(os.path.join(os.environ.get("RUNNER_TEMP") or os.path.dirname(log), "live-input.log"), "a", encoding="utf-8")
    session.log = lambda msg: print(msg, file=notes, flush=True)
    run = Run(found[0], Path.cwd())

    def stop(*_):  # the step was cancelled: Claude Code runs in a process group of its own
        if run.proc:
            run.kill(run.proc)
        os._exit(143)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    done = threading.Event()
    threading.Thread(target=run.watch_alive, args=(found[1], done), daemon=True).start()
    try:
        return run.run_stream(cmd, prompt, TIMEOUT, log, dict(os.environ))
    except session.Cancelled:
        return 143
    finally:
        done.set()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
