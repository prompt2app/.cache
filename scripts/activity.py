#!/usr/bin/env python3
"""Live progress of the Claude Code run for the prompt2app page ("正在执行…").

Reads the stream-json log Claude Code writes (agent.raw.log) and reports through scripts/callback.sh:
  intent    the first sentence the agent says (what it is going to do)
  plan      the agent's own task list (TodoWrite): [{"t": text, "s": pending|in_progress|completed}]
  activity  {"n": total steps so far, "items": the last 10 [{"k": kind, "d": detail}],
             "feed": the last 40 entries in order: what the agent said ({"k": "say", "d": text}) and each step}
            kinds: read, write, edit, run, find, build, other; detail is a work-relative path, a search pattern or a
            short command. Shell commands are read for what they do (sed -n / cat -> read the file, sed -i or a
            python script writing a file -> edit it, grep -> find, npm run build -> build) so the page can say so.
  summary   the agent's closing message (what it built / changed), sent once at the end

  live code  the files of the workspace (<workdir>, default the current directory) that changed since the last
            look, whole, to POST <site>/api/factory/jobs/<id>/live (signed like callback.sh) for the page's 代码
            pane, with the list of every file. Same files as the source zip (no private uploads, dependencies,
            build output). A new app (MODE is not revise) also sends the files that were there at the start.
            LIVE_CODE=0 turns it off (AI生剧: the workspace may hold copies of private rules until leak-check.py).

Usage:
  activity.py watch <log> <stopfile> [<workdir>]   report every ~8 s while the run lasts; one last report and the
                                       summary when <stopfile> appears
  activity.py send <kind> <file>       one signed callback built from the JSON object in <file> (AI生剧's steps
                                       that hold the key after the AI ran, see send_file)

Keeping the key away from the AI (AI生剧, build-app.yml "video" job): with CALLBACK_SECRET_FILE set, the watcher reads
the callback key from that file, deletes it at once and keeps it only in memory; it then signs its reports itself
(no scripts/callback.sh child, whose environment another process of the same user could read). The AI is started
after the file is gone, without CALLBACK_SECRET. CALLBACK_RELAY (a directory) is where scripts/callback.sh, run
without the key by scripts/claude-run.sh, leaves its {"ai_model": ...} / {"ai_error": ...} reports: the watcher sends
those two kinds only, and only what the run's own log confirms (see Relay), so the AI cannot use it to send a status
for the job, take an AI service offline for everyone or move the job's bill to another model.
Never fails the build: every error is printed as a warning and ignored.
Each step may also carry "x": what it really is, for the page to show under the newest step: the command line of a
shell step (cd / export prefixes dropped), the lines an edit removes ("- ") and adds ("+ "), or the first lines of a
new file. At most 400 characters, things that look like keys masked.
Only the owner of the job sees this (the Worker serves it on their own job).
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALLBACK = os.path.join(ROOT, "scripts", "callback.sh")
KINDS = {"Read": "read", "Write": "write", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit",
         "Bash": "run", "Glob": "find", "Grep": "find", "LS": "find", "TodoWrite": "plan"}
SECRETISH = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|[A-Za-z0-9+/=_-]{40,})")


def clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def rel(path):
    p = str(path or "")
    i = p.rfind("/work/")
    return p[i + 6:] if i >= 0 else os.path.basename(p) if p.startswith("/") else p


SHELL_READ = {"cat", "head", "tail", "wc", "less", "nl", "file", "stat"}
SHELL_FIND = {"grep", "rg", "ls", "find", "tree", "fd"}
BUILD_WORDS = re.compile(r"\b(build|test|tsc|vue-tsc|check|lint|vitest|jest|install)\b")


def _words(part):
    try:
        import shlex
        return shlex.split(part, posix=True)
    except ValueError:
        return part.split()


def describe_shell(cmd):
    """(kind, detail) for a shell command, read for what it does; never the whole command line."""
    c = str(cmd or "")
    body = c.split("<<", 1)[0]
    parts = [p.strip() for p in re.split(r"&&|;|\|\||\n", body) if p.strip()]
    parts = [p for p in parts if not re.match(r"^(cd|export|set|source|\.)\b", p)] or parts
    if re.search(r"\bpython3?\b", body) and "<<" in c:
        written = re.findall(r"""(?:open\(\s*|Path\(\s*|\bf\s*=\s*|\bp\s*=\s*|\bpath\s*=\s*)['"]([^'"]+\.[A-Za-z0-9]{1,6})['"]""", c)
        if re.search(r"write|\.replace\(|sub\(", c) and written:
            files = list(dict.fromkeys(rel(w) for w in written))
            return "edit", "、".join(files[:3]) + (f" 等 {len(files)} 个文件" if len(files) > 3 else "")
        return "run", "Python 脚本"
    if not parts:
        return "run", clip(c, 60)
    w = _words(parts[0].split("|")[0])
    if not w:
        return "run", clip(c, 60)
    prog = os.path.basename(w[0])
    args = [a for a in w[1:] if not a.startswith("-")]
    if prog == "sed":
        target = rel(args[-1]) if len(args) >= 2 else ""
        return ("edit" if any(a.startswith("-i") for a in w[1:]) else "read"), target or "文件"
    if prog in SHELL_READ:
        return "read", "、".join(rel(a) for a in args[:3]) or prog
    if prog in ("grep", "rg"):
        return "find", clip(args[0], 50) if args else prog
    if prog in SHELL_FIND:
        return "find", rel(args[0]) if args else "文件列表"
    if prog in ("npm", "pnpm", "yarn", "npx", "cargo", "node") and BUILD_WORDS.search(parts[0]):
        return "build", clip(" ".join(w[:4]), 50)
    if prog == "git":
        return "run", clip(" ".join(w[:3]), 40)
    return "run", clip(SECRETISH.sub("…", " ".join(w[:4])), 60)


X_MAX = 400


def xclip(text):
    t = SECRETISH.sub("…", str(text or "")).strip("\n")
    return t if len(t) <= X_MAX else t[: X_MAX - 1] + "…"


def shell_text(cmd):
    """The command line without the cd / export set-up in front, heredoc bodies cut to their first lines."""
    c = str(cmd or "").strip()
    c = re.sub(r"^(?:\s*(?:cd|export|set|source)\b[^;&\n]*(?:&&|;|\n)\s*)+", "", c)
    lines = c.splitlines()
    return "\n".join(lines[:8]) + ("\n…" if len(lines) > 8 else "")


def lines_of(text, mark, n):
    ls = [l for l in str(text or "").splitlines() if l.strip()]
    out = [mark + l.rstrip() for l in ls[:n]]
    if len(ls) > n:
        out.append(f"{mark}… 还有 {len(ls) - n} 行")
    return out


def change_text(name, inp):
    """Removed and added lines of an edit, or the start of a written file."""
    if name == "Write":
        return "\n".join(lines_of(inp.get("content"), "+ ", 8))
    edits = inp.get("edits") if name == "MultiEdit" else [inp]
    out = []
    for e in (edits or [])[:2]:
        if not isinstance(e, dict):
            continue
        out += lines_of(e.get("old_string"), "- ", 3) + lines_of(e.get("new_string"), "+ ", 6)
    return "\n".join(out)


def first_sentence(text):
    t = " ".join(text.split())
    m = re.search(r"^(.{6,160}?(?:[。！？]|[.!?](?=\s|$)))", t)
    return m.group(1) if m else clip(t, 160)


class State:
    def __init__(self):
        self.items, self.n, self.plan, self.intent, self.last_text, self.result, self.pos = [], 0, [], "", "", "", 0
        self.log = []

    def feed(self, path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self.pos)
                data = f.read()
        except FileNotFoundError:
            return
        # keep a partial last line for the next read
        cut = data.rfind("\n")
        if cut < 0:
            return
        self.pos += len(data[: cut + 1].encode("utf-8"))
        for line in data[: cut + 1].splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "result" and isinstance(ev.get("result"), str):
                # A background command that ends after the closing summary wakes the agent for one more short remark
                # ("the preview server has stopped"): the summary stays.
                new = ev["result"].strip()
                if not (len(self.result) >= 200 and len(new) < len(self.result) / 3):
                    self.result = ev["result"]
            if ev.get("type") != "assistant":
                continue
            for c in (ev.get("message") or {}).get("content") or []:
                if c.get("type") == "text" and c.get("text", "").strip():
                    self.last_text = c["text"]
                    if not self.intent:
                        self.intent = first_sentence(c["text"])
                    self.add({"k": "say", "d": clip(SECRETISH.sub("…", c["text"]), 200)})
                elif c.get("type") == "tool_use":
                    self.tool(c.get("name", ""), c.get("input") or {})

    def tool(self, name, inp):
        kind = KINDS.get(name, "other")
        if kind == "plan":
            todos = inp.get("todos") or []
            self.plan = [{"t": clip(t.get("content") or t.get("activeForm"), 80), "s": t.get("status", "pending")} for t in todos[:8] if isinstance(t, dict)]
            return
        x = ""
        if kind in ("read", "write", "edit"):
            d = rel(inp.get("file_path") or inp.get("notebook_path"))
            if kind != "read":
                x = change_text(name, inp)
        elif kind == "run":
            kind, d = describe_shell(inp.get("command"))
            x = shell_text(inp.get("command"))
        elif kind == "find":
            d = clip(inp.get("pattern") or inp.get("path"), 60)
        else:
            d = name
        if d.endswith(BRIEF_FILE):
            d = "需求文档"
        self.n += 1
        self.items = (self.items + [{"k": kind, "d": clip(d, 90)}])[-10:]
        entry = {"k": kind, "d": clip(d, 120)}
        if x.strip():
            entry["x"] = xclip(x)
        self.add(entry)

    def add(self, entry):
        # Bounded: the callback body must stay well under the Worker's 64 KB.
        self.log = (self.log + [entry])[-40:]

    def body(self, final=False):
        feed = self.log
        # The closing message becomes the summary; it is not repeated at the end of the feed.
        if final and feed and feed[-1]["k"] == "say":
            feed = feed[:-1]
        b = {"status": "generating", "activity": {"n": self.n, "items": self.items, "feed": feed}}
        if self.intent:
            b["intent"] = self.intent
        if self.plan:
            b["plan"] = self.plan
        if final:
            text = self.result or self.last_text
            if text.strip():
                b["summary"] = text.strip()[:1500]
        return b


# The callback key: from the environment (scripts/callback.sh signs), or held in memory only (see the docstring).
KEY = {"secret": "", "held": False}
RELAY_KINDS = {"ai_model", "ai_error"}
RELAY_MAX = 12  # one run cannot fail over more often than this


def load_secret():
    path = os.environ.get("CALLBACK_SECRET_FILE", "")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                KEY["secret"] = f.read().strip()
        except OSError as err:
            print(f"::warning::progress reports off: no key ({type(err).__name__})")
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        KEY["held"] = True
    else:
        KEY["secret"] = os.environ.get("CALLBACK_SECRET", "")
    return KEY["secret"]


def signed_headers(secret, raw):
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    sig = hmac.new(secret.encode(), f"{ts}.{nonce}.".encode() + raw, hashlib.sha256).hexdigest()
    return {"content-type": "application/json", "user-agent": "prompt2app-factory", "X-P2A-Timestamp": ts,
            "X-P2A-Nonce": nonce, "X-P2A-Signature": f"sha256={sig}"}


def post_callback(body):
    """scripts/callback.sh in this process: signed POST to CALLBACK_URL, 3 more tries on network errors and 5xx."""
    url = os.environ.get("CALLBACK_URL", "")
    if not url or not KEY["secret"]:
        return
    raw = json.dumps(body, ensure_ascii=False).encode()
    for attempt in range(4):
        req = urllib.request.Request(url, data=raw, method="POST", headers=signed_headers(KEY["secret"], raw))
        try:
            with urllib.request.urlopen(req, timeout=30):
                return
        except urllib.error.HTTPError as err:
            if err.code < 500:
                print(f"::warning::activity callback failed: HTTP {err.code}")
                return
        except Exception:  # noqa: BLE001 - network error: try again
            pass
        if attempt < 3:
            time.sleep(5)
    print("::warning::activity callback failed")


def send(body):
    if KEY["held"] or not KEY["secret"]:
        post_callback(body)
        return
    try:
        subprocess.run([CALLBACK, json.dumps(body, ensure_ascii=False)], check=False, timeout=60, stdout=subprocess.DEVNULL)
    except Exception as err:  # noqa: BLE001 - progress is best effort
        print(f"::warning::activity callback failed: {err}")


def family_of(model):
    """The Worker's model family (src/engine.js familyOf): one AI-service report per family per run counts."""
    return "deepseek" if model.startswith("deepseek-") else "gemini" if model.startswith("gemini-") else "gpt" if model.startswith("gpt-") else "claude"


def _ai_error_module():
    """scripts/ai_error.py next to this file (python3 -I does not put this file's folder on sys.path)."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_error.py")
    spec = importlib.util.spec_from_file_location("p2a_ai_error", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def last_result(log, start=0):
    """The last "result" event of the run's log (from byte <start>), or None."""
    found = None
    try:
        with open(log, "rb") as f:
            f.seek(start)
            for line in f:
                s = line.strip()
                if not s.startswith(b"{") or b'"result"' not in s:
                    continue
                try:
                    ev = json.loads(s)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("type") == "result":
                    found = ev
    except OSError:
        return None
    return found


class Relay:
    """The AI-service reports scripts/claude-run.sh leaves in CALLBACK_RELAY when it has no key (AI生剧).

    The AI can write files there too, so a report is never passed on as written: ai_error is sent only when this run's
    own log (agent.raw.log, the file being watched) shows the run ended on an AI-service error, with the kind and
    detail read from that log, and only once per model family per job (the Worker takes a family offline after two
    reports, src/router.js markDown: one job must not be able to do that alone). RELAY_DONE_FAMILIES lists the
    families the first AI step already reported; the families this watcher reports are written to RELAY_STATE when
    it ends. ai_model is sent only after a confirmed failure of another model in this step, when the log's last run
    ended well, and once per step (claude-run.sh stops at the first model that works).
    """

    def __init__(self, log):
        self.log = log
        try:
            self.start = os.path.getsize(log)  # only this step's runs (the repair run appends to the same log)
        except OSError:
            self.start = 0
        self.sent = 0
        self.models = {m for m in [os.environ.get("CLAUDE_MODEL", "")] + os.environ.get("FALLBACK_MODELS", "").split(",") if m}
        self.done = {f for f in os.environ.get("RELAY_DONE_FAMILIES", "").split(",") if f}
        self.reported = set()  # families reported by this watcher
        self.failed = set()  # models whose failure this watcher confirmed (reported or not)
        self.model_sent = False
        self._ae = None

    def offset(self):
        try:
            return self.start if os.path.getsize(self.log) >= self.start else 0  # the log was started over
        except OSError:
            return 0

    def ai_error_of(self):
        if self._ae is None:
            self._ae = _ai_error_module()
        return self._ae.check(self.log, self.offset())

    def judge(self, body):
        """The body to send for one report file, or None (with the reason)."""
        if not isinstance(body, dict) or len(body) != 1 or not set(body) <= RELAY_KINDS:
            return None, "not an AI-service report"
        if "ai_error" in body:
            e = body["ai_error"]
            m = e.get("model") if isinstance(e, dict) else None
            if not isinstance(m, str) or m not in self.models:
                return None, "not an AI-service report"
            got = self.ai_error_of()
            if not got:
                return None, "an AI-service failure the run's log does not show"
            self.failed.add(m)
            fam = family_of(m)
            if fam in self.reported or fam in self.done:
                return None, "this AI service was already reported for this job"
            self.reported.add(fam)
            return {"ai_error": {"kind": got.get("kind", ""), "detail": str(got.get("detail", ""))[-300:], "model": m}}, ""
        m = body["ai_model"]
        if not isinstance(m, str) or m not in self.models:
            return None, "not an AI-service report"
        if self.model_sent:
            return None, "the model was already reported"
        if not (self.failed - {m}):
            return None, "a model change without a failure the run's log shows"
        r = last_result(self.log, self.offset())
        if not r or r.get("is_error") or r.get("subtype") != "success":
            return None, "a model change the run's log does not show"
        self.model_sent = True
        return {"ai_model": m}, ""

    def run(self):
        d = os.environ.get("CALLBACK_RELAY", "")
        if not d or not KEY["held"] or not os.path.isdir(d):
            return
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json"):
                continue  # still being written (callback.sh renames *.tmp when done)
            path = os.path.join(d, name)
            try:
                body = json.loads(read_small(path, 8000).decode("utf-8"))
            except (OSError, ValueError):
                body = None
            try:
                os.unlink(path)
            except OSError:
                pass
            out, why = self.judge(body)
            if out is None:
                print(f"::warning::dropped a report: {why}")
            elif self.sent >= RELAY_MAX:
                print("::warning::too many AI-service reports, dropped one")
            else:
                post_callback(out)
                self.sent += 1

    def save(self):
        path = os.environ.get("RELAY_STATE", "")
        if not path:
            return
        try:
            with open(path, "w", encoding="ascii") as f:
                f.write(",".join(sorted(self.reported | self.done)))
        except OSError as err:
            print(f"::warning::relay state: {type(err).__name__}")


CALLBACK_URL_RX = re.compile(r"^(https://[A-Za-z0-9.-]+|http://(127\.0\.0\.1|localhost)(:\d+)?)/api/callback/[0-9a-f-]{36}$")


def read_small(path, limit):
    """The bytes of a small regular file, read without following a link at its end and refused when the size it
    reports is not what it holds (a /proc file such as /proc/self/environ reports 0). Raises OSError / ValueError."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if st.st_mode & 0o170000 != 0o100000 or st.st_size > limit:
            raise ValueError("not a small regular file")
        data = f.read(limit + 1)
    if len(data) != st.st_size:
        raise ValueError("not an ordinary file")
    return data


def _text(v, n):
    if not isinstance(v, str):
        raise ValueError("message is not text")
    return v[:n]


def _count(v, real=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v != v or v > 1e12:
        raise ValueError("bad number")
    return round(float(v), 6) if real else int(v)


# What a step that holds the key may send after the AI ran: the body is rebuilt from these fields only, so a body
# written by something the AI planted cannot say "done" (or anything else) for the job.
SEND_KINDS = {
    "usage": lambda b: {"usage": {"cost_usd": _count(b["usage"]["cost_usd"], True),
                                  **{k: _count(b["usage"][k]) for k in ("input", "output", "cache_read", "cache_write")}}},
    "refused": lambda b: {"status": "refused", "message": _text(b["message"], 2000)} if b.get("status") == "refused" else None,
    "failed": lambda b: {"status": "failed", "message": _text(b["message"], 2000)} if b.get("status") == "failed" else None,
    "generating": lambda b: {"status": "generating", "message": _text(b["message"], 200)} if b.get("status") == "generating" else None,
}


def send_file(kind, path):
    """`activity.py send <kind> <file>`: one signed callback built from the JSON object in <file> (SEND_KINDS), key
    from CALLBACK_SECRET.

    For the steps of AI生剧 that hold the key after the AI ran: run as /usr/bin/python3 -I from the root-owned copy
    (scripts/guard.py), so no file the AI could have touched decides what runs, and <file> is only data (read_small).
    """
    KEY["secret"], KEY["held"] = os.environ.get("CALLBACK_SECRET", ""), True
    if kind not in SEND_KINDS:
        print(f"::warning::callback skipped: unknown kind {kind!r}")
        return 1
    if not CALLBACK_URL_RX.match(os.environ.get("CALLBACK_URL", "")):
        print("::warning::callback skipped: CALLBACK_URL is not a callback URL")
        return 1
    try:
        body = json.loads(read_small(path, 64000).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("not a JSON object")
        out = SEND_KINDS[kind](body)
        if out is None:
            raise ValueError("not this kind of report")
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"::warning::callback skipped: bad {kind} body ({type(err).__name__})")
        return 1
    post_callback(out)
    return 0


# ---- Live code ----

LIVE_SKIP_TOP = {"CLAUDE.md", "REQUEST.md", "REQUEST.orig.md", "requirements", ".git", "node_modules", "dist", "_render"}
LIVE_SKIP_DIR = {"node_modules", "target", "gen", "dist", "unpackage", ".git", ".vite", ".cache", "__pycache__"}
LIVE_MAX_TEXT = 300_000
LIVE_MAX_FILES = 3000
LIVE_MAX_BODY = 1_500_000


class Live:
    """Snapshots of the workspace: sends what changed since the last snapshot it sent."""

    def __init__(self, workdir):
        self.dir = workdir
        url, self.secret = os.environ.get("CALLBACK_URL", ""), KEY["secret"]
        m = re.match(r"^(https?://[^/]+)/api/callback/([0-9a-f-]{36})$", url)
        self.url = f"{m.group(1)}/api/factory/jobs/{m.group(2)}/live" if m and self.secret and workdir else ""
        self.sent = {}  # path -> (mtime_ns, size, sha1)
        self.list_key = None
        self.on = bool(self.url) and os.environ.get("LIVE_CODE", "1") != "0"
        if self.on and os.environ.get("MODE", "revise") == "revise":
            self.sent = {p: v for p, v in self.scan().items()}  # the parent's code: the page has it from its zip

    def scan(self):
        out = {}
        for root, dirs, files in os.walk(self.dir):
            relroot = os.path.relpath(root, self.dir).replace(os.sep, "/")
            top = relroot == "."
            dirs[:] = sorted(d for d in dirs if d not in LIVE_SKIP_DIR and not (top and (d in LIVE_SKIP_TOP or d.startswith("ref-"))))
            for n in files:
                if n == ".DS_Store" or (top and (n in LIVE_SKIP_TOP or n.startswith("ref-"))):
                    continue
                full = os.path.join(root, n)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if not os.path.isfile(full):
                    continue
                p = n if top else f"{relroot}/{n}"
                old = self.sent.get(p)
                if old and old[0] == st.st_mtime_ns and old[1] == st.st_size:
                    out[p] = old
                    continue
                h = hashlib.sha1()
                try:
                    with open(full, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 16), b""):
                            h.update(chunk)
                except OSError:
                    continue
                out[p] = (st.st_mtime_ns, st.st_size, h.hexdigest())
                if len(out) >= LIVE_MAX_FILES:
                    return out
        return out

    def entry(self, p, size):
        if size > LIVE_MAX_TEXT:
            return {"p": p, "size": size, "big": True}
        try:
            with open(os.path.join(self.dir, p), "rb") as f:
                data = f.read()
        except OSError:
            return None
        if b"\0" in data[:8000]:
            return {"p": p, "size": size, "bin": True}
        try:
            return {"p": p, "size": size, "t": data.decode("utf-8")}
        except UnicodeDecodeError:
            return {"p": p, "size": size, "bin": True}

    def tick(self):
        if not self.on:
            return
        now = self.scan()
        changed = [p for p, v in now.items() if (self.sent.get(p) or (0, 0, ""))[2] != v[2]]
        gone = [p for p in self.sent if p not in now]
        lst = sorted([p, v[1]] for p, v in now.items())
        key = hashlib.sha1(json.dumps(lst).encode()).hexdigest()
        if not changed and not gone and key == self.list_key:
            return
        files = [{"p": p, "del": True} for p in gone]
        for p in sorted(changed):
            e = self.entry(p, now[p][1])
            if e:
                files.append(e)
        batches, cur, size = [], [], 0
        for f in files:
            n = len(f.get("t", "")) + 200
            if cur and size + n > LIVE_MAX_BODY:
                batches.append(cur)
                cur, size = [], 0
            cur.append(f)
            size += n
        batches.append(cur)
        ok = True
        for i, b in enumerate(batches):
            body = {"files": b}
            if i == len(batches) - 1:
                body["list"] = lst
            ok = self.post(body) and ok
        if ok:
            self.sent, self.list_key = now, key

    def post(self, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        req = urllib.request.Request(self.url, data=raw, method="POST", headers=signed_headers(self.secret, raw))
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return 200 <= resp.status < 300
        except urllib.error.HTTPError as err:
            if err.code == 404:  # a site without the 代码 pane: stop trying
                self.on = False
            print(f"::warning::live code upload failed: HTTP {err.code}")
        except Exception as err:  # noqa: BLE001 - best effort
            print(f"::warning::live code upload failed: {err}")
        return False


# ---- 需求文档 while the app is made ----

BRIEF_FILE = "ref-brief.json"
BRIEF_PICS = 40


def brief_pics(workdir):
    """The pictures the page shows, in order, as paths inside ref-web/: each page's own, else the top of its screenshot."""
    try:
        with open(os.path.join(workdir, "ref-web", "result.json"), encoding="utf-8") as f:
            pages = json.load(f).get("pages") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [x for p in pages for x in (p.get("images") or (p.get("shots") or [])[:1])][:BRIEF_PICS]


def brief_ref(path, pics):
    """A picture the AI names -> its number on the page ("u2": the user's upload ref-2.*), None when it is neither."""
    p = str(path or "").strip().lstrip("./")
    p = p.split("ref-web/", 1)[-1]
    if p in pics:
        return pics.index(p) + 1
    m = re.fullmatch(r"ref-(\d{1,2})\.[a-z]+", p)
    return f"u{int(m.group(1))}" if m else None


def brief_url():
    m = re.match(r"^(https?://[^/]+)/api/callback/([0-9a-f-]{36})$", os.environ.get("CALLBACK_URL", ""))
    return f"{m.group(1)}/api/factory/jobs/{m.group(2)}/brief" if m else ""


def post_brief(body, secret):
    raw = json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(brief_url(), data=raw, method="POST", headers=signed_headers(secret, raw))
    with urllib.request.urlopen(req, timeout=30) as resp:
        return 200 <= resp.status < 300


class Brief:
    """ref-brief.json, which the AI writes for a new app (agent/CLAUDE.md): sent to the page each time it changes.
    BRIEF=0 turns it off (一键复刻: the text could quote the private pack)."""

    def __init__(self, workdir):
        self.dir, self.secret, self.seen = workdir, KEY["secret"], None
        self.on = bool(self.secret and brief_url()) and os.environ.get("BRIEF", "1") != "0" and not os.environ.get("MODE")

    def tick(self):
        if not self.on:
            return
        path = os.path.join(self.dir, BRIEF_FILE)
        try:
            st = os.stat(path)
        except OSError:
            return
        key = (st.st_mtime_ns, st.st_size)
        if key == self.seen:
            return
        try:
            d = json.loads(read_small(path, 40_000).decode("utf-8"))
        except (OSError, ValueError):
            return  # half written: the next second has it
        self.seen = key
        if not isinstance(d, dict):
            return
        pics = brief_pics(self.dir)
        features = []
        for f in d.get("features") if isinstance(d.get("features"), list) else []:
            if isinstance(f, dict):
                refs = f.get("refs") if isinstance(f.get("refs"), list) else []
                features.append({"name": mask(f.get("name")), "desc": mask(f.get("desc")),
                                 "refs": [r for r in (brief_ref(x, pics) for x in refs) if r]})
        notes = d.get("notes") if isinstance(d.get("notes"), list) else []
        try:
            post_brief({"doc": {"title": mask(d.get("title")), "intro": mask(d.get("intro")), "features": features,
                                "notes": [mask(n) for n in notes]}}, self.secret)
        except urllib.error.HTTPError as err:
            if err.code == 404:  # a site without it: stop trying
                self.on = False
            print(f"::warning::brief upload failed: HTTP {err.code}")
        except Exception as err:  # noqa: BLE001 - best effort
            print(f"::warning::brief upload failed: {type(err).__name__}")


def mask(v):
    return SECRETISH.sub("…", v) if isinstance(v, str) else ""


def watch(log, stop, workdir=None):
    relay = Relay(log)  # before the key file is gone: the AI may start writing to the log right after
    load_secret()
    st, last = State(), None
    try:
        live = Live(workdir or os.getcwd())
    except Exception as err:  # noqa: BLE001
        print(f"::warning::live code off: {err}")
        live = None
    brief = Brief(workdir or os.getcwd())
    while True:
        done = os.path.exists(stop)
        if live:
            try:
                live.tick()
            except Exception as err:  # noqa: BLE001
                print(f"::warning::live code: {err}")
        try:
            relay.run()
        except Exception as err:  # noqa: BLE001
            print(f"::warning::relay: {type(err).__name__}")
        st.feed(log)
        body = st.body(final=done)
        key = json.dumps(body, sort_keys=True)
        if key != last and (st.n or st.intent or done):
            send(body)
            last = key
        if done:
            relay.save()
            return
        for _ in range(8):
            if os.path.exists(stop):
                break
            time.sleep(1)
            try:
                brief.tick()
            except Exception as err:  # noqa: BLE001
                print(f"::warning::brief: {type(err).__name__}")
            try:
                # Every second: a report is checked against the log while that run's end is still the log's last.
                relay.run()
            except Exception as err:  # noqa: BLE001
                print(f"::warning::relay: {type(err).__name__}")


if __name__ == "__main__":
    try:
        if len(sys.argv) in (4, 5) and sys.argv[1] == "watch":
            watch(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) == 5 else None)
        elif len(sys.argv) == 4 and sys.argv[1] == "send":
            sys.exit(send_file(sys.argv[2], sys.argv[3]))
    except Exception as err:  # noqa: BLE001
        print(f"::warning::activity watcher stopped: {err}")
    sys.exit(0)
