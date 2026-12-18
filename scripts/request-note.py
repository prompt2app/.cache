#!/usr/bin/env python3
"""The note put before the task when a 修改 continues the app's earlier AI conversation (--continue).

Every round gets the same task text ("Read CLAUDE.md and REQUEST.md ..."); the new request is only in REQUEST.md.
Continuing a conversation that already holds that exact task, gateway models (DeepSeek, GPT) often answered with
their earlier summary without reading the new REQUEST.md: no file changed, the build still passed, and the round
showed the previous round's summary as done (2026-12-07/08, several users). So the request itself goes into the
prompt, marked as new.

Usage: request-note.py <REQUEST.md>   -> prints the note ("" when there is no change request section)
"""
import sys

MAX = 6000
START = "## Change request (do this now)"
END = "## Earlier request"


def note(text):
    i = text.find(START)
    if i < 0:
        return ""
    body = text[i + len(START):]
    j = body.find(END)
    if j >= 0:
        body = body[:j]
    body = body.strip()
    if not body:
        return ""
    if len(body) > MAX:
        body = body[:MAX] + "\n...(the rest is in REQUEST.md)"
    return (
        "IMPORTANT: this is a NEW change request. It is different from the requests earlier in this conversation, "
        "and REQUEST.md has been rewritten for it. Do the work now: read the files it concerns and edit them. Do not "
        "repeat or reuse your earlier summary; a reply that changes no files does not count. Write all user-facing "
        "progress updates, task items and your closing summary strictly in the language of this change request "
        "(Chinese request -> Simplified Chinese throughout; never switch to English because of English logs or code). "
        "The new change request:\n\n"
        "<new_change_request>\n" + body + "\n</new_change_request>\n\n"
    )


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8", errors="replace") as f:
            sys.stdout.write(note(f.read()))
    except (OSError, IndexError):
        pass
