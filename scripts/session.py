#!/usr/bin/env python3
"""Dev session (修改会话常驻开发环境): one long-running job that applies change requests round after round.

Runs inside .github/workflows/dev-session.yml after the workspace is ready (work/ holds the head version's source
with dependencies installed and a git snapshot). The machine can only connect out, so it long-polls the Worker:

  ready   POST /api/factory/sessions/<sid>/ready {"run_id"}           -> {"ok":true} | {"stop":true}
  next    POST /api/factory/sessions/<sid>/next  {"head":"<job id>"}  -> {"job":{...}} | {"wait":true} | {"stop":true,...}
  alive   POST /api/factory/jobs/<id>/alive {"inject","delivered"}     -> {"cancelled":bool,"supplements":[{id,text}]}
          (every 5 s during a round; inject: the AI takes 补充 now; delivered: ids of 补充 the AI has read)
  files   POST /api/factory/jobs/<id>/files/<name>  (binary)           -> {"ok":true}
  end     POST /api/factory/sessions/<sid>/end {"reason"}             -> {"ok":true}

Each round is an ordinary revise job: status updates, activity, usage and the final done / failed / refused go
through the job's normal callback (/api/callback/<id>). A round:
  REQUEST.md (scripts/revise-request.sh) -> Claude Code (--continue from the session's second run on)
  -> pin the version -> build (H5: npm run build:h5; desktop: pnpm build at the root; Windows: scripts/win-check.sh; Android plugins: scripts/android-check.sh)
  -> one repair try
  -> source zip / icon / H5 zip uploaded to the Worker (copies kept in rounds/<id>/ for publish) -> git commit
  -> done callback. Only a done callback the Worker accepted moves the head; otherwise the commit is rolled back.
A refused, failed or cancelled round restores the code to the last good version (git) and the loop goes on.
The machine keeps a map job id -> commit of every version it holds, so a round whose parent is an older version
of this session starts from that version (and a parent it does not hold fails the round without touching code).
Terminal callbacks (done / failed / refused) that could not be delivered are resent before the next poll.
No release is written here: this job runs AI-written code and only has a read-only token. The workflow's publish
job asks the Worker which rounds of this session are done (with the sha256 of each file the Worker accepted) and
puts only those, hash-checked, into release job-<id> after the session ends (scripts/publish_rounds.py).

Signatures: HMAC-SHA256 with CALLBACK_SECRET over "<unix time>.<nonce>.<raw>", the scheme of scripts/callback.sh.
raw is the JSON body for POSTs, "POST <path> <sha256 hex of the body>" for file uploads and "GET <path>" for GETs.

Usage:
  session.py            ready, then the loop, then end
  session.py end <reason>
Environment:
  SESSION_ID, HEAD_ID, PLATFORMS, ORIGIN, CALLBACK_SECRET, GITHUB_RUN_ID
  CLAUDE_MODEL (resolved by the workflow), ANTHROPIC_* (passed to Claude Code only)
  JOB_STARTED (unix time the job started; bounds the session inside the job timeout)
  WORK_DIR (default work), ROUNDS_DIR (default rounds), LOG_DIR (default session-logs)
"""
import base64
import hashlib
import hmac
import importlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import publish  # noqa: E402  (file names, icon extraction, labels: the same as a normal run)
import store  # noqa: E402  (the site's private storage: files over MAX_UPLOAD)
import memory  # noqa: E402  (AI 对话记忆: the app's Claude Code conversation, kept between machines)
request_note = importlib.import_module("request-note")  # noqa: E402  (names the new request in a continued conversation)
import ai_error  # noqa: E402  (the AI service refused / did not answer: move to the next model)

UUID = re.compile(r"^[0-9a-f-]{36}$")
# 修改 rounds stop after this many AI steps (repo variable REVISE_MAX_TURNS): some revises ran 300 steps over a long
# context and used tens of millions of tokens (2026-12-06). The round still builds and saves what was done.
REVISE_MAX_TURNS = int(os.environ.get("REVISE_MAX_TURNS") or 150)
TURN_LIMIT_NOTE = "这次修改步骤太多，AI 做到上限先停下了，可能没有全部改完：请先看看效果，没改完的部分再发一条修改。"
# Claude Code compacts the conversation on its own once the context passes this (scripts/ai-env.sh does the same).
AUTO_COMPACT_WINDOW = os.environ.get("AUTO_COMPACT_WINDOW") or "500000"
GPT_EFFORT = os.environ.get("GPT_EFFORT") or "medium"
ALLOWED_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.3-astra", "gpt-6.1-sol",
                  "deepseek-flash", "deepseek-v4-pro", "gemini-helium", "gemini-4-neon"}
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
FILE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,160}$")
MAX_UPLOAD = 30 * 1024 * 1024  # through the Worker's memory; a bigger file goes straight to the private storage
MAX_SOURCE = 300 * 1024 * 1024  # unpacked, as SOURCE_MAX_MB in build-app.yml
DESKTOP = ("windows", "macos", "android")
WEB = ("h5", "weixin")

# Time budget: the job has timeout-minutes 330. No new round after NEW_ROUND_MIN; every process is cut at HARD_MIN.
NEW_ROUND_MIN = 290
HARD_MIN = 318
CLAUDE_TIMEOUT = 45 * 60
REPAIR_TIMEOUT = 20 * 60
BUILD_TIMEOUT = 12 * 60
INSTALL_TIMEOUT = 12 * 60
ALIVE_EVERY = 5
# 补充 (scripts in the Worker: src/jobs.js injectSupplement): text the user adds while the AI writes goes into the running
# Claude Code (stream-json input) instead of stopping the round. SUPPLEMENT_INJECT=0 turns it off (plain -p prompt).
INJECT = os.environ.get("SUPPLEMENT_INJECT", "1") != "0"
SUPPLEMENT_NOTE = ("The user added this to the current change request while you were working. It belongs to the same "
                   "request: do it together with the rest, and mention it in your summary.\n\n<supplement>\n{text}\n</supplement>")

TASK = ("Read CLAUDE.md (especially the section 'Revising an existing app') and REQUEST.md. The current directory is "
        "an existing, working app: apply the change request with minimal, focused edits, keep every existing feature "
        "working, set the version REQUEST.md gives (leave every version number as it is when it says the version "
        "stays), and update CHANGELOG.md and README.md. This runs in a live dev environment: "
        "right after you finish, the environment builds the website (and the desktop front end) itself and asks you to "
        "fix it if the build fails, so do not build or test yourself. In your closing summary describe only what you "
        "changed; do not say that nothing was compiled or tested. Always write every user-facing message (progress "
        "updates, task list, and closing summary) strictly in the language of the user's request in REQUEST.md — if "
        "the request is in Chinese, write ONLY in Simplified Chinese, even when compiler logs or code are in English.")

PACKFIX_TASK = ("Read CLAUDE.md (especially 'Revising an existing app') and REQUEST.md. This is a pack fix sent by the "
                "platform, not a change the user asked for: building the app's installer failed with the compiler "
                "errors given in REQUEST.md. Fix ONLY those errors, with the smallest possible edits: change only the "
                "files and lines the errors point at, plus build configuration (Cargo.toml, Gradle files, package.json, "
                "tauri.conf.json) when the error is about configuration. Do not change any feature, screen, text, flow, "
                "data or behaviour; do not refactor, rename, tidy up or improve anything else. Set the version "
                "REQUEST.md gives and add one line to CHANGELOG.md saying the build errors were fixed; leave README.md "
                "alone. Any change to a file the errors do not name makes the platform throw the whole fix away. "
                "Always write every user-facing message (progress updates, task list, and closing summary) "
                "strictly in the language of the user's request in REQUEST.md — if the request is in Chinese, write "
                "ONLY in Simplified Chinese, never switch to English because of English compiler logs; in your "
                "closing summary say in one short Chinese sentence which compile error you fixed.")

H5_DEFAULT_CONFIG = (
    "// 后端接口地址配置（修改后保存并刷新页面即可生效，无需重新打包）\n"
    "// 留空表示使用同域反代（如 Nginx 代理 /api）或演示模式\n"
    "window.__APP_CONFIG__ = {\n"
    "  apiBaseUrl: \"\",\n"
    "};\n"
)


def is_packfix_request(text):
    """True only when the current change-request section (not Earlier request) carries #p2a-packfix."""
    i = text.find("## Change request")
    if i < 0:
        return False
    j = text.find("## Earlier request", i)
    section = text[i:j if j > i else len(text)]
    return any(line.startswith("#p2a-packfix") for line in section.splitlines())


def ensure_h5_config(stage):
    """Ensure the built H5 folder ships static/config.js and loads it before any script in index.html."""
    cfg = stage / "static" / "config.js"
    if not cfg.exists():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(H5_DEFAULT_CONFIG, encoding="utf-8")
    index = stage / "index.html"
    if index.is_file():
        html = index.read_text(encoding="utf-8", errors="replace")
        if "static/config.js" not in html:
            tag = '<script src="./static/config.js"></script>'
            m = re.search(r"<script\b", html, re.I)
            if m:
                html = html[:m.start()] + tag + "\n  " + html[m.start():]
            elif "</head>" in html:
                html = html.replace("</head>", f"  {tag}\n</head>", 1)
            else:
                html = tag + "\n" + html
            index.write_text(html, encoding="utf-8")


def log(msg):
    print(msg, flush=True)


# Speed (2026-12-07): GPT / DeepSeek took ~6x the steps of Claude for the same change (78 vs 13 per revise), and each
# step is a slow round trip. scripts/gateway-rules.md asks them for fewer, bigger steps; Claude does not need it.
GATEWAY_RULES = SCRIPTS / "gateway-rules.md"


def speed_args(model):
    if memory.engine_of(model) != "gpt" or not GATEWAY_RULES.is_file():
        return []
    rules = GATEWAY_RULES.read_text(encoding="utf-8").rstrip("\n")
    extra = memory.gpt_compact_rules(model)
    return ["--append-system-prompt", rules + "\n\n" + extra if extra else rules]


def with_project_map(task, work):
    """The round's task + scripts/project-map.py (file list with line counts, app.json): saves the find / ls steps."""
    try:
        out = subprocess.run([sys.executable, str(SCRIPTS / "project-map.py"), str(work)], capture_output=True,
                             text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return f"{task}\n\n{out}" if out else task


class Cancelled(Exception):
    """The user cancelled or deleted the running round (seen through alive)."""


class OutOfTime(Exception):
    """The job is about to hit its timeout."""


# ---------------------------------------------------------------- signed HTTP


def sign_headers(raw):
    secret = os.environ.get("CALLBACK_SECRET", "")
    ts = str(int(time.time()))
    nonce = secrets.token_hex(16)
    sig = hmac.new(secret.encode(), f"{ts}.{nonce}.".encode() + raw, hashlib.sha256).hexdigest()
    return {"X-P2A-Timestamp": ts, "X-P2A-Nonce": nonce, "X-P2A-Signature": f"sha256={sig}"}


def http_post(url, body, raw, content_type, timeout, method="POST"):
    """One signed request. Returns (status, parsed JSON or None); status 0 for a network error."""
    headers = {"user-agent": "prompt2app-factory"}
    if body is not None:
        headers["content-type"] = content_type
    headers.update(sign_headers(raw))
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            status = resp.status
    except urllib.error.HTTPError as err:
        status, data = err.code, err.read() if err.fp else b""
    except (urllib.error.URLError, OSError, ValueError) as err:
        log(f"::warning::request to {url.split('?')[0]} failed: {err}")
        return 0, None
    try:
        return status, json.loads(data.decode("utf-8")) if data else None
    except ValueError:
        return status, None


def post_json(url, obj, timeout=30, tries=4):
    """Signed JSON POST (raw = the body). Retries network errors and 5xx with backoff; a 4xx returns at once."""
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    status, data = 0, None
    for attempt in range(tries):
        status, data = http_post(url, body, body, "application/json", timeout)
        if status and status < 500:
            return status, data
        if attempt + 1 < tries:
            time.sleep(min(30, 2 * (2 ** attempt)))
    return status, data


def get_json(origin, path, timeout=30, tries=4):
    """Signed GET (raw = "GET <path>"). Retries network errors and 5xx with backoff; a 4xx returns at once."""
    status, data = 0, None
    for attempt in range(tries):
        status, data = http_post(origin + path, None, f"GET {path}".encode(), "", timeout, method="GET")
        if status and status < 500:
            return status, data
        if attempt + 1 < tries:
            time.sleep(min(30, 2 * (2 ** attempt)))
    return status, data


def big_parts(path, most=3):
    """What takes the room in a zip: [(name, unpacked bytes)], biggest first. A folder is named instead of its files when
    no single entry in it holds most of it (an unpacked library is thousands of small files)."""
    sizes = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            parts = info.filename.strip("/").split("/")
            for i in range(1, len(parts) + 1):
                key = tuple(parts[:i])
                sizes[key] = sizes.get(key, 0) + info.file_size
    kids = {}
    for key in sizes:
        kids.setdefault(key[:-1], []).append(key)
    total = sum(sizes[k] for k in kids.get((), [])) or 1
    out = []

    def walk(key):
        big = [k for k in kids.get(key, []) if sizes[k] >= total * 0.1]
        # Deeper only while the big entries explain the folder; the app's own folder is never an answer.
        if big and (len(key) <= 1 or sum(sizes[k] for k in big) >= sizes[key] * 0.7):
            for k in big:
                walk(k)
        elif len(key) > 1:
            out.append(("/".join(key[1:]), sizes[key]))

    walk(())
    return sorted(out, key=lambda x: -x[1])[:most]


def unpacked_size(path):
    with zipfile.ZipFile(path) as z:
        return sum(i.file_size for i in z.infolist())


def too_big_message(path):
    """What the user reads when the source is over MAX_SOURCE: sending the same request again cannot help."""
    mb = 1024 * 1024
    try:
        parts = "、".join(f"{name[-80:]}（{size / mb:.0f} MB）" for name, size in big_parts(path))
    except (OSError, zipfile.BadZipFile) as err:
        log(f"::warning::could not read {path.name}: {err!r}")
        parts = ""
    return (f"这次改好的代码没能保存：源码有 {unpacked_size(path) / mb:.0f} MB，超过了 {MAX_SOURCE // mb} MB 的上限，原来的版本不受影响。"
            + (f"占地方的主要是：{parts}。" if parts else "")
            + "直接重发还会失败，请在要求里加一句：「只保留用得到的文件，把用不到的删掉」。")


def store_file(origin, job_id, path, digest):
    """A file over MAX_UPLOAD: into the site's private storage, where published files go anyway (scripts/store.py), then
    noted as a file of the round (POST /api/factory/jobs/<id>/stored)."""
    tag = f"job-{job_id}"
    if not store.put_file(tag, path):
        return False
    status, data = post_json(f"{origin}/api/factory/jobs/{job_id}/stored", {"name": path.name, "sha256": digest})
    if status == 200 and isinstance(data, dict) and data.get("ok"):
        return True
    log(f"::warning::{path.name} is stored but the Worker did not take it: HTTP {status} {data}")
    if status and 400 <= status < 500:
        store.delete(tag)  # cancelled or deleted meanwhile: nothing of this round stays
    return False


def upload_file(origin, job_id, path, tries=4):
    """POST /api/factory/jobs/<id>/files/<name>; signed over 'POST <path> <sha256 hex of the body>'."""
    name = path.name
    if not FILE_NAME.match(name):
        log(f"::warning::bad file name {name!r}, not uploaded")
        return False
    body = path.read_bytes()
    if len(body) > MAX_UPLOAD:
        return store_file(origin, job_id, path, hashlib.sha256(body).hexdigest())
    url_path = f"/api/factory/jobs/{job_id}/files/{name}"
    raw = f"POST {url_path} {hashlib.sha256(body).hexdigest()}".encode()
    for attempt in range(tries):
        status, data = http_post(origin + url_path, body, raw, "application/octet-stream", 180)
        if status == 200 and isinstance(data, dict) and data.get("ok"):
            return True
        if status and 400 <= status < 500:
            log(f"::warning::upload of {name} refused: HTTP {status} {data}")
            return False
        if attempt + 1 < tries:
            time.sleep(min(30, 3 * (2 ** attempt)))
    log(f"::warning::upload of {name} failed")
    return False


# ---------------------------------------------------------------- helpers


EFFORTS = ("high", "xhigh", "max")


def effort_for(model, picked):
    """The effort of "model:effort" (the Worker's `effort`, as MODEL_EFFORT in scripts/ai-env.sh) when it names this
    model, else "": a fallback model keeps its own default."""
    name, _, effort = str(picked or "").partition(":")
    return effort if model and name == model and effort in EFFORTS else ""


def request_model(model, effort=""):
    """The name the gateway is asked for: it picks Neon's thinking level by suffix (scripts/ai-env.sh). Dev-session
    rounds are 修改, so high unless 「模型调度」 says xhigh."""
    if model == "gemini-4-neon":
        return "gemini-4-neon-xhigh" if effort == "xhigh" else "gemini-4-neon-high"
    return model


def child_env(extra=None, ai=False, model=None, high=False, picked=""):
    """Environment for child processes. AI-written code (Claude Code, npm scripts) never sees CALLBACK_SECRET.
    model: the Claude Code run's model; DeepSeek uses its own API, GPT and Gemini use the gateway (as
    scripts/ai-env.sh does in build-app.yml). GPT_* themselves never reach a child.
    high: the Worker asked for high effort on this round (Astra only, as ASTRA_HIGH in build-app.yml).
    picked: the round's "model:effort" (effort_for)."""
    effort = effort_for(model, picked)
    env = dict(os.environ)
    gpt_url, gpt_token = env.pop("GPT_BASE_URL", ""), env.pop("GPT_AUTH_TOKEN", "")
    ds_key = env.pop("DEEPSEEK_API_KEY", "")
    if ai:
        env.pop("CALLBACK_SECRET", None)
        env.pop("GH_TOKEN", None)
        env.pop("GITHUB_TOKEN", None)
    if ai:
        env.setdefault("CLAUDE_CODE_AUTO_COMPACT_WINDOW", AUTO_COMPACT_WINDOW)
    if ai and str(model or "").startswith(("gpt-", "deepseek-", "gemini-")):
        if str(model).startswith("deepseek-"):
            if not ds_key:
                raise RuntimeError(f"model {model} needs DEEPSEEK_API_KEY")
            env["ANTHROPIC_BASE_URL"], env["ANTHROPIC_AUTH_TOKEN"] = "https://api.deepseek.com/anthropic", ds_key
        else:
            if not gpt_url or not gpt_token:
                log(f"::error::model {model} needs the secrets GPT_BASE_URL and GPT_AUTH_TOKEN")
            env["ANTHROPIC_BASE_URL"], env["ANTHROPIC_AUTH_TOKEN"] = gpt_url, gpt_token
        env.pop("ANTHROPIC_API_KEY", None)
        for v in ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                  "ANTHROPIC_SMALL_FAST_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL"):
            env[v] = request_model(model, effort)
    if ai and str(model or "").startswith("gpt-"):
        env["CLAUDE_CODE_EFFORT_LEVEL"] = effort or ("high" if high and model == "gpt-6.3-astra" else GPT_EFFORT)
    elif ai and model == "gemini-4-neon":
        env["CLAUDE_CODE_EFFORT_LEVEL"] = "xhigh" if effort == "xhigh" else "high"
    elif ai and str(model or "").startswith("deepseek-") and effort == "max":
        env["CLAUDE_CODE_EFFORT_LEVEL"] = "max"  # DeepSeek: low / high / max, high by default
    else:
        env.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
    for v in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        if not env.get(v):
            env.pop(v, None)  # empty secrets must be unset, not "": the CLI would use them as-is
    if not ai:
        for v in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
            env.pop(v, None)
    env.update(extra or {})
    return env


def git_env():
    """Environment for git: no factory secret and no model key (hooks, filters or an fsmonitor the AI may have
    planted in work/.git must find nothing worth stealing)."""
    env = child_env({"GIT_TERMINAL_PROMPT": "0"}, ai=True)
    for v in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        env.pop(v, None)
    return env


def transient(status):
    """No answer or a 5xx: the Worker may still take the request later."""
    return not status or status >= 500


def file_hash(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def platforms_of(csv):
    return [p for p in (csv or "").split(",") if p in publish.RULES]


def tail(path, n):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return ""
    return data[-n:].decode("utf-8", errors="replace")


# ---------------------------------------------------------------- session


class Session:
    def __init__(self):
        self.sid = os.environ.get("SESSION_ID", "")
        self.head = os.environ.get("HEAD_ID", "")
        self.platforms = os.environ.get("PLATFORMS", "")
        self.origin = os.environ.get("ORIGIN", "").rstrip("/")
        self.run_id = os.environ.get("GITHUB_RUN_ID", "")
        self.model = os.environ.get("CLAUDE_MODEL", "")
        self.last_engine = ""  # engine of the last Claude Code run (memory.engine_of)
        self.round_model = ""  # the model the Worker picked for the round being worked on (empty = self.model)
        self.round_fallbacks = []  # the next models to try when the AI service fails (src/engine.js in the Worker)
        self.failed_models = set()  # models whose service failed in this session: not tried again
        self.work = Path(os.environ.get("WORK_DIR", "work")).resolve()
        self.rounds = Path(os.environ.get("ROUNDS_DIR", "rounds")).resolve()
        self.logs = Path(os.environ.get("LOG_DIR", "session-logs")).resolve()
        started = os.environ.get("JOB_STARTED", "")
        self.started = int(started) if started.isdigit() else int(time.time())
        self.claude_runs = 0  # Claude Code runs that left a conversation: --continue from the second run on
        self.memory_tried = False  # the app's stored conversation was asked for (once, before the first Claude run)
        self.claude_ran = False  # Claude Code ran in the current round: its conversation is saved after the round
        self.turn_limited = False  # the current round's AI stopped at REVISE_MAX_TURNS
        self.installed = {}  # dir -> hash of package.json the installed node_modules belong to
        self.cancel = threading.Event()
        self.proc_lock = threading.Lock()
        self.proc = None
        # 补充: whether the running AI takes input now, ids it has read (sent with the next alive), ones handed to this
        # machine and not written yet, every id seen this round, and the texts written (a new conversation gets them).
        self.alive_lock = threading.Lock()
        self.injecting = False
        self.acks = []
        self.supp_queue = []
        self.supp_seen = set()
        self.round_supps = []
        # job id -> commit of every version this workspace holds (the head snapshot, then each accepted done round).
        self.shas = {}
        # Terminal callbacks (job id, body) the Worker has not answered yet; resent before each next.
        self.pending = []
        # Set when the code was rolled back or switched to another version: the next Claude run is told so, because
        # the conversation it continues may describe edits that are no longer on disk.
        self.reset_note = ""
        try:
            sha = self.git("rev-parse", "HEAD").stdout.strip()
            if self.head and sha:
                self.shas[self.head] = sha
        except (OSError, subprocess.CalledProcessError) as err:
            log(f"::warning::no git snapshot of the head: {err!r}")
        for d in (self.work / "uniapp", self.work):
            if (d / "package.json").exists() and (d / "node_modules").exists():
                self.installed[str(d)] = file_hash(d / "package.json")

    # -- Worker endpoints

    def api(self, path):
        return f"{self.origin}{path}"

    def callback(self, job_id, body, tries=4):
        """Posts one callback. Returns (status, parsed answer)."""
        status, data = post_json(self.api(f"/api/callback/{job_id}"), body, tries=tries)
        if status != 200:
            log(f"::warning::callback for {job_id} answered {status} (body starts: {json.dumps(body, ensure_ascii=False)[:120]})")
        return status, data

    def finish(self, job_id, body):
        """A terminal callback (failed / refused). Kept for a later resend when the Worker could not be reached:
        a round the Worker still sees as generating / building would keep the session busy for hours."""
        status, _ = self.callback(job_id, body)
        if transient(status):
            self.pending.append((job_id, body))

    def flush_pending(self):
        """Resends undelivered terminal callbacks. Any answer below 500 settles one (a 4xx will not change later)."""
        left = []
        for job_id, body in self.pending:
            status, _ = self.callback(job_id, body, tries=1)
            if transient(status):
                left.append((job_id, body))
            else:
                log(f"round {job_id}: late {body.get('status')} callback answered {status}")
        self.pending = left

    def end(self, reason):
        status, data = post_json(self.api(f"/api/factory/sessions/{self.sid}/end"), {"reason": reason})
        log(f"end ({reason}): {status} {data}")

    # -- time budget

    def hard_deadline(self):
        return self.started + HARD_MIN * 60

    def budget(self, wanted):
        left = self.hard_deadline() - time.time()
        if left <= 30:
            raise OutOfTime()
        return min(wanted, left)

    # -- processes (killable by the alive watcher)

    def run(self, cmd, cwd, timeout, out=None, env=None, append=False):
        """Runs cmd in its own process group. Output goes to the file `out` (or the job log).

        Returns the exit code (124 on timeout). Raises Cancelled when the round was cancelled meanwhile.
        """
        if self.cancel.is_set():
            raise Cancelled()
        timeout = self.budget(timeout)
        fh = open(out, "ab" if append else "wb") if out else None
        try:
            proc = subprocess.Popen(cmd, cwd=str(cwd), env=env or child_env(), stdout=fh or None,
                                    stderr=subprocess.STDOUT if fh else None, start_new_session=True)
            with self.proc_lock:
                self.proc = proc
            deadline = time.time() + timeout
            while True:
                try:
                    rc = proc.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    if self.cancel.is_set() or time.time() > deadline:
                        self.kill(proc)
                        rc = 124
                        break
        finally:
            with self.proc_lock:
                self.proc = None
            if fh:
                fh.close()
        if self.cancel.is_set():
            raise Cancelled()
        return rc

    def run_stream(self, cmd, prompt, timeout, out, env):
        """Claude Code with stream-json input: the prompt is the first message, 补充 from alive follow while it runs.

        Claude Code reads a message written while it works at its next step (same turn); one written after a turn ended
        starts another turn in the same conversation. --replay-user-messages echoes each message once the AI has it
        ({"type":"user","isReplay":true}): that is when a 补充 counts as delivered. The run ends when a result came after
        the last echo, nothing written is still unread and the Worker has nothing more (its last look says inject:false,
        so nothing new can arrive); stdin is then closed and Claude Code exits. Returns the exit code (124 on timeout).
        """
        if self.cancel.is_set():
            raise Cancelled()
        timeout = self.budget(timeout)
        jid = os.environ.get("JOB_ID", "")
        fh = open(out, "ab")
        pos = fh.tell()
        unread = {}  # text written -> ids waiting for their echo (None: the prompt)
        proc = None

        def write(sid, text):
            line = json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}},
                              ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(line.encode("utf-8"))
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                return False
            unread.setdefault(text, []).append(sid)
            return True

        def write_supplements(items):
            for sid, text, first, last in items:
                if first is not None:
                    try:
                        names = self.supplement_images(jid, first, last)
                    except Exception:
                        self.kill(proc)
                        raise
                    text += "\n" + ", ".join(names)
                msg = SUPPLEMENT_NOTE.format(text=text)
                if write(sid, msg):
                    self.round_supps.append(text)
                    log(f"round {jid}: 补充 written to the AI")

        try:
            proc = subprocess.Popen(cmd, cwd=str(self.work), env=env, stdin=subprocess.PIPE, stdout=fh,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            with self.proc_lock:
                self.proc = proc
            write(None, prompt)
            self.alive(jid, True)
            deadline = time.time() + timeout
            done_turn, closed, rc, buf = False, False, None, b""
            grew = time.time()  # last time the log grew
            while True:
                try:
                    rc = proc.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if self.cancel.is_set() or time.time() > deadline:
                    self.kill(proc)
                    rc = 124
                    break
                got = b""
                try:
                    with open(out, "rb") as f:
                        f.seek(pos)
                        got = f.read()
                        pos = f.tell()
                    if got:
                        buf += got
                        grew = time.time()
                except OSError:
                    pass
                cut = buf.rfind(b"\n")
                lines, buf = (buf[:cut + 1].splitlines(), buf[cut + 1:]) if cut >= 0 else ([], buf)
                for raw in lines:
                    if b'"result"' not in raw and b'isReplay' not in raw:
                        continue
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    if ev.get("type") == "result":
                        done_turn = True
                        # A turn ended: the prompt was read even if its echo was missed.
                        for t in [t for t, ids in unread.items() if ids == [None]]:
                            del unread[t]
                    elif ev.get("type") == "user" and ev.get("isReplay"):
                        content = (ev.get("message") or {}).get("content")
                        text = content if isinstance(content, str) else "".join(
                            c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")
                        ids = unread.get(text)
                        if ids:
                            sid = ids.pop(0)
                            if not ids:
                                del unread[text]
                            if sid:
                                with self.alive_lock:
                                    self.acks.append(sid)
                                log(f"round {jid}: 补充 read by the AI")
                        done_turn = False
                if closed:
                    continue
                write_supplements(self.take_supplements())
                if done_turn and unread and time.time() - grew > 90:
                    # Written after the turn ended, but no new turn in 90 s: never read. Stop waiting for it.
                    log(f"::warning::round {jid}: a 补充 was not read by the AI")
                    unread.clear()
                if done_turn and not unread:
                    # The AI is done: one last look (inject:false from here on, so no 补充 can come after it).
                    self.alive(jid, False, tries=3)
                    more = self.take_supplements()
                    if more:
                        write_supplements(more)
                        self.alive(jid, True)
                        done_turn = False
                    else:
                        try:
                            proc.stdin.close()
                        except OSError:
                            pass
                        closed = True
        finally:
            with self.alive_lock:
                self.injecting = False
            with self.proc_lock:
                self.proc = None
            if proc and proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            fh.close()
        if self.injecting is False and self.acks:
            self.alive(jid, False)  # the last reads reach the page now, not at the next poll
        if self.cancel.is_set():
            raise Cancelled()
        return rc

    @staticmethod
    def kill(proc):
        if proc.poll() is not None:
            return
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                return
            try:
                proc.wait(timeout=5)
                return
            except subprocess.TimeoutExpired:
                continue

    def alive(self, job_id, inject, tries=1):
        """POST alive (one at a time: a late inject:true must never follow the last inject:false). Queues new 补充."""
        with self.alive_lock:
            if inject is not None:
                self.injecting = inject
            acks, self.acks = self.acks, []
            status, data = post_json(self.api(f"/api/factory/jobs/{job_id}/alive"),
                                     {"inject": self.injecting, "inject_images": True, "delivered": acks}, timeout=15, tries=tries)
            if status != 200:
                self.acks = acks + self.acks  # told next time
                return status, data
            if isinstance(data, dict):
                for sup in data.get("supplements") or []:
                    if isinstance(sup, dict) and isinstance(sup.get("id"), str) and isinstance(sup.get("text"), str) \
                            and sup["id"] not in self.supp_seen and sup["text"].strip():
                        self.supp_seen.add(sup["id"])
                        self.supp_queue.append((sup["id"], sup["text"].strip()[:12000],
                                                sup.get("first_image"), sup.get("last_image")))
            return status, data

    def supplement_images(self, jid, first, last):
        """Fetch only the new slots. Don't follow a workspace symlink or acknowledge a partial message."""
        if type(first) is not int or type(last) is not int or not 1 <= first <= last <= 5:
            raise ValueError("invalid image range")
        extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
        names = []
        for n in range(first, last + 1):
            path = f"/api/factory/jobs/{jid}/images/{n}"
            for attempt in range(3):
                try:
                    # Without a user-agent of its own, Cloudflare answers urllib 403 (error 1010).
                    req = urllib.request.Request(self.api(path), headers={"user-agent": "prompt2app-factory",
                                                                          **sign_headers(f"GET {path}".encode())})
                    with urllib.request.urlopen(req, timeout=15) as response:
                        ext = extensions.get(response.headers.get_content_type())
                        data = response.read(1_500_001)
                        if response.status != 200 or not ext or not 0 < len(data) <= 1_500_000:
                            raise ValueError("invalid image response")
                    break
                except OSError as err:
                    if attempt == 2:
                        raise RuntimeError(f"supplement image unavailable: {err}") from None
                    time.sleep(1 + attempt)
            name = f"ref-{n}.{ext}"
            with tempfile.TemporaryDirectory(dir=self.work) as tmp:
                picture = Path(tmp) / name
                picture.write_bytes(data)
                picture.replace(self.work / name)
            names.append(name)
        return names

    def take_supplements(self):
        with self.alive_lock:
            got, self.supp_queue = self.supp_queue, []
        return got

    def watch_alive(self, job_id, stop):
        """Every 5 s: POST alive. On {"cancelled":true} kill the running process group at once."""
        while not stop.wait(ALIVE_EVERY):
            status, data = self.alive(job_id, None)
            if status == 200 and isinstance(data, dict) and data.get("cancelled"):
                log(f"round {job_id}: cancelled by the user")
                self.cancel.set()
                with self.proc_lock:
                    proc = self.proc
                if proc:
                    self.kill(proc)
                return

    # -- workspace

    def git(self, *args, check=True):
        # work/.git is writable by AI-written code: never run its hooks or fsmonitor, and never hand it a secret.
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
                              cwd=str(self.work), check=check, capture_output=True, text=True, env=git_env())

    def checkout(self, sha):
        """Puts the workspace at commit sha. Ignored folders (node_modules, dist...) stay."""
        self.git("reset", "-q", "--hard", sha)
        self.git("clean", "-qfd")

    def restore(self):
        """Back to the head version (its commit). Ignored folders (node_modules, dist...) stay."""
        try:
            self.checkout(self.shas.get(self.head) or "HEAD")
        except subprocess.CalledProcessError as err:
            log(f"::warning::git restore failed: {err.stderr}")
        self.remove_private()
        self.reset_note = ("Note: your previous change request in this conversation was rolled back. The files are back "
                           "to the last good version, so edits you remember making may no longer exist. Re-read the "
                           "files you need before editing them.\n\n")

    def remove_private(self):
        for p in self.work.glob("ref-*"):
            p.unlink(missing_ok=True)
        shutil.rmtree(self.work / "requirements", ignore_errors=True)

    def ensure_deps(self, d, cmd):
        """(Re)installs dependencies when package.json changed since the last install (or nothing is installed)."""
        if not (d / "package.json").exists():
            return True
        h = file_hash(d / "package.json")
        if self.installed.get(str(d)) == h and (d / "node_modules").exists():
            return True
        log(f"installing dependencies in {d.relative_to(self.work.parent)}")
        rc = self.run(cmd, d, INSTALL_TIMEOUT, env=child_env({"CI": "1"}, ai=True))
        if rc == 0:
            self.installed[str(d)] = h
        return rc == 0

    def ensure_uniapp(self, plats):
        """A round may add h5/weixin to an app without uni-app: start from the official template, as build-app.yml does."""
        if not any(p in WEB for p in plats) or (self.work / "uniapp" / "package.json").exists():
            return
        for i in range(3):
            shutil.rmtree(self.work / "uniapp", ignore_errors=True)
            if self.run(["npx", "--yes", "degit", "dcloudio/uni-preset-vue#vite-ts", "uniapp"], self.work, 300) == 0:
                return
            time.sleep(5)
        raise RuntimeError("could not fetch the uni-app template")

    # -- one round

    def round(self, job):
        jid = str(job.get("id") or "")
        if not UUID.match(jid):
            log(f"::warning::bad job id {jid!r}, skipped")
            return
        version = str(job.get("version") or "")
        plats_csv = str(job.get("platforms") or self.platforms)
        plats = platforms_of(plats_csv)
        try:
            images = str(max(0, min(10, int(job.get("image_count") or 0))))
        except (TypeError, ValueError):
            images = "0"
        parent = str(job.get("parent_id") or "")
        # The Worker may move a round up to Opus (the app failed twice, or a hard request): allow-list as in the workflows.
        picked = str(job.get("model") or "")
        self.round_model = picked if picked in ALLOWED_MODELS else ""
        self.round_high = job.get("astra_high") is True
        self.round_effort = str(job.get("effort") or "")
        fb = job.get("fallback_models") if isinstance(job.get("fallback_models"), list) else []
        self.round_fallbacks = [m for m in fb if m in ALLOWED_MODELS and m != self.round_model][:3]
        if self.round_model in self.failed_models and self.round_fallbacks:
            log(f"{self.round_model} failed earlier in this session: starting on {self.round_fallbacks[0]}")
            self.round_model = self.round_fallbacks.pop(0)
        cb_env = {"CALLBACK_URL": self.api(f"/api/callback/{jid}"), "JOB_ID": jid, "IMAGE_COUNT": images}
        os.environ.update(cb_env)  # activity.py / fetch-images.sh / callback.sh read these
        log(f"::group::round {jid} (v{version}, {plats_csv}{', ' + self.round_model if self.round_model else ''})")
        rdir = self.logs / jid
        shutil.rmtree(rdir, ignore_errors=True)
        rdir.mkdir(parents=True)
        self.cancel.clear()
        with self.alive_lock:
            self.injecting, self.acks, self.supp_queue, self.supp_seen, self.round_supps = False, [], [], set(), []
        stop = threading.Event()
        watcher = threading.Thread(target=self.watch_alive, args=(jid, stop), daemon=True)
        watcher.start()
        self.claude_ran = False
        self.turn_limited = False
        try:
            self.callback(jid, {"status": "generating", "run_id": self.run_id})
            if not SEMVER.match(version):
                self.finish(jid, {"status": "failed", "message": "版本号不对，这次修改没有开始，请重新发送。", "refund": True})
                return
            if parent and parent != self.head:
                # Another round of the same parent came first (two quick messages, two tabs): start from the parent
                # this round was made for, never stack it on the other round's code.
                sha = self.shas.get(parent)
                if not sha:
                    log(f"::warning::round {jid}: parent {parent} is not a version this session holds (head {self.head})")
                    self.finish(jid, {"status": "failed", "message": "版本已变化，这次修改没有开始，请重新发送。", "refund": True})
                    return
                log(f"round {jid}: switching the workspace from {self.head} to its parent {parent}")
                self.checkout(sha)
                self.head = parent
                self.reset_note = ("Note: the files were switched to an earlier version since your last run in this "
                                   "conversation, so edits you remember making may not be on disk. Re-read the files "
                                   "you need before editing them.\n\n")
            self.do_round(jid, job, version, plats, plats_csv, images, rdir, stop)
        except Cancelled:
            self.restore()
            shutil.rmtree(self.rounds / jid, ignore_errors=True)
        except OutOfTime:
            self.restore()
            shutil.rmtree(self.rounds / jid, ignore_errors=True)
            self.finish(jid, {"status": "failed", "message": "开发环境到时间了，这次修改没有完成，请重新发送。", "refund": True})
            raise
        except Exception as err:  # noqa: BLE001 - one bad round must never end the session
            # Where it broke, as file:line only: this log is public, so no source text or values.
            where = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(traceback.extract_tb(err.__traceback__)))
            log(f"::warning::round {jid} crashed: {err!r} at {where}")
            self.restore()
            shutil.rmtree(self.rounds / jid, ignore_errors=True)
            if not self.cancel.is_set():
                self.finish(jid, {"status": "failed", "message": "开发环境出错了，这次修改没有完成，原来的版本不受影响。请重新发送。", "refund": True})
        finally:
            stop.set()
            watcher.join(timeout=20)
            self.cancel.clear()
            if self.claude_ran:
                self.compact_memory()
                self.save_memory(jid)
            log("::endgroup::")

    def restore_memory(self, jid):
        """Before the session's first Claude run: the app's conversation from earlier machines, if any."""
        self.memory_tried = True
        got = memory.restore(jid, str(self.work), self.round_model or self.model)
        log(f"memory: {got}")
        if got in ("restored", "stale"):
            self.claude_runs = 1  # continue it
            if got == "stale":
                self.reset_note = ("Note: this conversation continues on a new machine, and the files are an earlier "
                                   "version than the one your last messages produced (that change was rolled back or the "
                                   "user went back to an older version). Edits you remember making may not be on disk: "
                                   "re-read the files you need before editing them.\n\n")

    def compact_memory(self):
        """/compact a long conversation before it is stored and continued (scripts/memory.py compact)."""
        model = self.round_model or self.model
        log(f"memory: {memory.compact(str(self.work), request_model(model), env=child_env(ai=True, model=model))}")

    def save_memory(self, jid):
        try:
            log(f"memory: {memory.save(jid, str(self.work))}")
        except Exception as err:  # noqa: BLE001 - never fails a round
            log(f"::warning::memory save crashed: {err!r}")

    def gen_image_env(self):
        """生成图片 for the AI ($GEN_IMAGE, agent/CLAUDE.md "Pictures"): instead of CALLBACK_SECRET it gets a token that
        the Worker accepts only for generating pictures for this round's job (HMAC of "gen-image:<job id>")."""
        jid = os.environ.get("JOB_ID", "")
        secret = os.environ.get("CALLBACK_SECRET", "")
        if not jid or not secret:
            return {}
        token = hmac.new(secret.encode(), f"gen-image:{jid}".encode(), hashlib.sha256).hexdigest()
        return {"GEN_IMAGE": str(SCRIPTS / "gen-image.sh"), "GEN_IMAGE_TOKEN": token}

    def claude(self, prompt, raw_log, timeout, watch_activity):
        """claude_once, moved to the round's next model (fresh conversation) while the AI service fails."""
        switched = False
        while True:
            raw_log.touch()
            start = raw_log.stat().st_size
            self.claude_once(prompt, raw_log, timeout, watch_activity)
            model = self.round_model or self.model
            err = ai_error.check(str(raw_log), start)
            if not err:
                if switched and model:
                    self.callback(os.environ.get("JOB_ID", ""), {"ai_model": model})
                return
            # Only the kind is logged (public Actions log); the detail may quote the AI's reply: Worker only.
            log(f"::warning::AI service failed on {model or 'default'}: {err.get('kind')}")
            self.failed_models.add(model)
            self.callback(os.environ.get("JOB_ID", ""), {"ai_error": {**err, "model": model}})
            nxt = [m for m in self.round_fallbacks if m not in self.failed_models]
            if not nxt:
                return
            self.round_fallbacks = [m for m in self.round_fallbacks if m != nxt[0]]
            self.round_model = nxt[0]
            switched = True
            self.claude_runs = 0  # the other service cannot continue this conversation
            self.last_engine = ""
            prompt = ("Note: the AI service changed in the middle of this task, so this is a new conversation. Files may "
                      "already be partly edited by the previous attempt: look at git status / git diff and the files you "
                      "need before you go on.\n\n") + prompt
            # 补充 the previous attempt got are part of the request: the new conversation must have them too.
            prompt += "".join("\n\n" + SUPPLEMENT_NOTE.format(text=t) for t in self.round_supps)

    def read_request(self):
        try:
            return (self.work / "REQUEST.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def claude_once(self, prompt, raw_log, timeout, watch_activity):
        """One Claude Code run in work/ (stream-json appended to raw_log). --continue from the session's second run
        (or from the first, when the app's conversation was restored from an earlier machine)."""
        if self.claude_runs == 0 and not self.memory_tried:
            self.restore_memory(os.environ.get("JOB_ID", ""))
        self.claude_ran = True
        if self.claude_runs > 0 and self.reset_note:
            prompt = self.reset_note + prompt
        self.reset_note = ""
        if self.claude_runs > 0 and getattr(self, "new_request", False):
            # Same task text every round: without the request in the prompt, a continued conversation (DeepSeek, GPT)
            # may just repeat its last summary and change nothing (scripts/request-note.py).
            prompt = request_note.note(self.read_request()) + prompt
        model = self.round_model or self.model
        # Claude and the gateway models (gpt-* / deepseek-*, scripts/ai-env.sh) never continue each other's conversation.
        engine = memory.engine_of(model)
        if self.claude_runs > 0 and self.last_engine and engine != self.last_engine:
            log(f"engine changed ({self.last_engine} -> {engine}): new conversation")
            self.claude_runs = 0
            prompt = ("Note: this is a new conversation (the AI service changed). Read README.md, CHANGELOG.md and the "
                      "files you need before editing.\n\n") + prompt
        self.last_engine = engine
        stream = INJECT and watch_activity
        cmd = ["claude", "-p"] + ([] if stream else [prompt])
        if stream:
            # The prompt goes in as the first stdin message; 补充 follow while it runs (run_stream).
            cmd += ["--input-format", "stream-json", "--replay-user-messages"]
        if self.claude_runs > 0:
            cmd.append("--continue")
        if model:
            cmd += ["--model", request_model(model, effort_for(model, getattr(self, "round_effort", "")))]
        cmd += speed_args(model)
        cmd += ["--dangerously-skip-permissions", "--max-turns", str(REVISE_MAX_TURNS) if watch_activity else "120",
                "--output-format", "stream-json", "--verbose"]
        env = child_env({"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", **self.gen_image_env()}, ai=True, model=model,
                        high=getattr(self, "round_high", False), picked=getattr(self, "round_effort", ""))
        stopfile = raw_log.parent / "agent.stop"
        stopfile.unlink(missing_ok=True)
        raw_log.touch()
        start = raw_log.stat().st_size
        watcher = None
        if watch_activity:
            # Live progress for the page (scripts/activity.py); it reads CALLBACK_URL from the environment.
            watcher = subprocess.Popen([sys.executable, str(SCRIPTS / "activity.py"), "watch", str(raw_log), str(stopfile), str(self.work)],
                                       env=child_env(), start_new_session=True)
        try:
            if stream:
                rc = self.run_stream(cmd, prompt, timeout, raw_log, env)
            else:
                rc = self.run(cmd, self.work, timeout, out=raw_log, env=env, append=True)
            if rc != 0:
                log(f"::warning::claude exited with {rc}; the build decides the outcome")
        except BaseException:
            if watcher:
                self.kill(watcher)  # no late "generating" update after a cancel
            self.count_run(raw_log, start)
            raise
        self.count_run(raw_log, start)
        if watch_activity and self.hit_turn_limit(raw_log, start):
            self.turn_limited = True
        if watcher:
            stopfile.touch()
            try:
                watcher.wait(timeout=90)
            except subprocess.TimeoutExpired:
                self.kill(watcher)

    @staticmethod
    def hit_turn_limit(raw_log, start):
        """The run stopped at --max-turns (Claude Code's result event says error_max_turns)."""
        try:
            with open(raw_log, "rb") as f:
                f.seek(start)
                return b"error_max_turns" in f.read()
        except OSError:
            return False

    def count_run(self, raw_log, start):
        """A run counts once the agent said something: only then is there a conversation to --continue."""
        try:
            with open(raw_log, "rb") as f:
                f.seek(start)
                if b'"type":"assistant"' in f.read().replace(b'"type": "assistant"', b'"type":"assistant"'):
                    self.claude_runs += 1
        except OSError:
            pass

    def report_usage(self, jid, raw_log):
        out = subprocess.run([sys.executable, str(SCRIPTS / "usage.py"), str(raw_log)], capture_output=True, text=True)
        body = out.stdout.strip()
        if body:
            try:
                self.callback(jid, json.loads(body))
            except ValueError:
                pass

    def has_jeecg(self):
        return any(self.work.glob("jeecg-boot/jeecg-boot-module/jeecg-module-*/pom.xml")) or \
            any(self.work.glob("jeecg-boot/jeecg-module-*/pom.xml")) or any(self.work.glob("server/jeecg-module-*/pom.xml"))

    def jeecg_ref(self):
        """The official JeecgBoot source next to the workspace (../jeecgboot-ref) for a JeecgBoot app or request."""
        req = self.work / "REQUEST.md"
        wanted = self.has_jeecg() or (req.exists() and "jeecg" in req.read_text(encoding="utf-8", errors="replace").lower())
        ref = self.work.parent / "jeecgboot-ref"
        if wanted and not (ref / "jeecg-boot" / "pom.xml").exists():
            if self.run(["bash", str(SCRIPTS / "jeecg-ref.sh"), str(ref)], self.work.parent, 600) != 0:
                log("::warning::JeecgBoot reference not available")

    def build(self, plats, out):
        """Compiles what the preview / check needs. Returns True when every build passed."""
        ok = True
        Path(out).write_bytes(b"")
        # A JeecgBoot module: the JeecgBoot gate (merge into the official source, compile, SQL, start, APIs).
        if self.has_jeecg():
            self.jeecg_ref()
            rc = self.run(["bash", str(SCRIPTS / "verify-jeecg.sh"), str(self.work)], self.work, BUILD_TIMEOUT,
                          out=out, env=child_env({"JEECG_REF": str(self.work.parent / "jeecgboot-ref")}, ai=True), append=True)
            if rc != 0:
                ok = False
        if "h5" in plats:
            d = self.work / "uniapp"
            if not self.ensure_deps(d, ["npm", "install", "--no-audit", "--no-fund"]):
                with open(out, "a", encoding="utf-8") as f:
                    f.write("\nnpm install failed in uniapp/\n")
                return False
            shutil.rmtree(d / "dist" / "build" / "h5", ignore_errors=True)
            rc = self.run(["npm", "run", "build:h5"], d, BUILD_TIMEOUT, out=out, env=child_env({"CI": "1"}, ai=True), append=True)
            if rc != 0 or not (d / "dist" / "build" / "h5" / "index.html").exists():
                ok = False
        if any(p in DESKTOP for p in plats) and (self.work / "package.json").exists():
            if not self.ensure_deps(self.work, ["pnpm", "install", "--no-frozen-lockfile"]):
                with open(out, "a", encoding="utf-8") as f:
                    f.write("\npnpm install failed at the project root\n")
                return False
            rc = self.run(["pnpm", "build"], self.work, BUILD_TIMEOUT, out=out, env=child_env({"CI": "1"}, ai=True), append=True)
            ok = ok and rc == 0
        # Windows-only Rust code is compiled nowhere else before 打包 (scripts/win-check.sh; no secret: build.rs runs).
        if "windows" in plats and (self.work / "src-tauri" / "Cargo.toml").exists():
            rc = self.app_check("win-check.sh", out)
            ok = ok and rc == 0
        # A native Android project (Gradle at the root, no Tauri) is built as the APK pack builds it.
        if self.native_android():
            rc = self.app_check("android-native-check.sh", out)
            ok = ok and rc == 0
        # The app's own Android plugin code (Kotlin) is compiled nowhere else before 打包 (scripts/android-check.sh).
        if "android" in plats and (self.work / "src-tauri" / "Cargo.toml").exists():
            rc = self.app_check("android-check.sh", out)
            ok = ok and rc == 0
        return ok

    def app_check(self, script, out):
        """One of the compile checks (win-check.sh, android-check.sh, android-native-check.sh). Out of time is not a
        compile error: like the factory's other own troubles in these scripts it only warns, 打包 compiles the app
        anyway. 2026-12-31: a big native app needed more than BUILD_TIMEOUT; the AI was sent to repair a build
        without any error in it, the second check ran out of time too, and the user got 「没有通过编译」 after 25 minutes."""
        t0 = time.time()
        rc = self.run(["bash", str(SCRIPTS / script), str(self.work)], self.work, BUILD_TIMEOUT,
                      out=out, env=git_env(), append=True)
        log(f"{script}: exit {rc} after {int(time.time() - t0)}s")
        if rc == 124:
            log(f"::warning::{script}: out of time, check skipped")
            return 0
        return rc

    def native_android(self):
        """A native Android project (agent/CLAUDE.md "Native Android project"): Gradle wrapper and settings at the root,
        no Tauri. Same test as scripts/verify-app.sh and the android job of build-app.yml."""
        w = self.work
        return (not (w / "src-tauri" / "tauri.conf.json").exists() and (w / "gradlew").exists()
                and ((w / "settings.gradle").exists() or (w / "settings.gradle.kts").exists()))

    def warm_android_check(self):
        """An Android app with plugin code of its own: generate the Gradle project and fill Gradle's cache in the
        background (~3 min once), so the check after each round takes seconds. Nothing to do (and no cost) for an app
        without an Android module of its own. The round's own check waits for it (flock in android-check.sh)."""
        script = "android-native-check.sh" if self.native_android() else "android-check.sh"
        if script == "android-check.sh" and ("android" not in platforms_of(self.platforms)
                                              or not (self.work / "src-tauri" / "Cargo.toml").exists()):
            return
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            fh = open(self.logs / "android-check-warm.log", "wb")
            subprocess.Popen(["bash", str(SCRIPTS / script), str(self.work)], cwd=str(self.work), env=git_env(),
                             stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
            fh.close()
            log("android-check: warming up in the background")
        except OSError as err:
            log(f"::warning::android-check warm-up not started: {err!r}")

    def warm_win_check(self):
        """A Windows app: set up the toolchain and fill cargo's cache in the background (~90 s once), so the check
        after each round takes seconds. The round's own check waits for it (flock in win-check.sh)."""
        if "windows" not in platforms_of(self.platforms) or not (self.work / "src-tauri" / "Cargo.toml").exists():
            return
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            fh = open(self.logs / "win-check-warm.log", "wb")
            subprocess.Popen(["bash", str(SCRIPTS / "win-check.sh"), str(self.work)], cwd=str(self.work), env=git_env(),
                             stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
            fh.close()
            log("win-check: warming up in the background")
        except OSError as err:
            log(f"::warning::win-check warm-up not started: {err!r}")

    def pin_version(self, v):
        """The version the Worker assigned wins (file names and the website rely on it); same as build-app.yml."""
        def patch(path, fn):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return
            fn(data)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
        w = self.work
        patch(w / "app.json", lambda d: d.__setitem__("version", v))
        patch(w / "src-tauri" / "tauri.conf.json", lambda d: d.__setitem__("version", v))
        patch(w / "package.json", lambda d: d.__setitem__("version", v))
        patch(w / "desktop" / "src-tauri" / "tauri.conf.json", lambda d: d.__setitem__("version", v))
        patch(w / "desktop" / "package.json", lambda d: d.__setitem__("version", v))
        a, b, c = (int(x) for x in v.split("."))

        def mf(d):
            d["versionName"] = v
            d["versionCode"] = str(a * 100 + b * 10 + c) if isinstance(d.get("versionCode"), str) else a * 100 + b * 10 + c
        patch(w / "uniapp" / "src" / "manifest.json", mf)

    def package(self, jid, plats, h5_ok):
        """Writes rounds/<id>/ with the same file names publish.py uses. Returns (app, slug, version, files, states)."""
        app_meta = json.load(open(self.work / "app.json", encoding="utf-8"))
        slug = re.sub(r"[^a-z0-9-]", "", str(app_meta.get("slug", "app")).lower())[:60] or "app"
        rdir = self.rounds / jid
        shutil.rmtree(rdir, ignore_errors=True)
        rdir.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Source zip: the workspace without private uploads, build output, dependencies or git data
            # (same content as build-app.yml's "Package source").
            skip_top = {"CLAUDE.md", "REQUEST.md", "requirements", "node_modules", "dist", ".git"}
            skip_rel = {"src-tauri/target", "src-tauri/gen", "uniapp/node_modules", "uniapp/dist", "uniapp/unpackage",
                        "desktop/dist", "desktop/src-tauri/gen"}

            def ignore(dirpath, names):
                rel = os.path.relpath(dirpath, self.work).replace(os.sep, "/")
                out = set()
                for n in names:
                    r = n if rel == "." else f"{rel}/{n}"
                    if rel == "." and (n in skip_top or n.startswith("ref-")):
                        out.add(n)
                    elif r in skip_rel or n in ("node_modules", "target", ".DS_Store"):
                        out.add(n)
                return out
            shutil.copytree(self.work, tmp / slug, ignore=ignore, symlinks=True)
            # Gradle / CMake build output of extra modules (<module>/build, .gradle, .cxx): stale caches break 打包.
            subprocess.run(["bash", str(SCRIPTS / "clean-build-dirs.sh"), str(tmp / slug)], check=False)
            # Only warns: a big source zip usually means build output / caches left in the app folder.
            try:
                r = subprocess.run([sys.executable, str(SCRIPTS / "source-size-check.py"), str(tmp / slug)],
                                   capture_output=True, text=True, timeout=300)
                if r.stdout.strip():
                    log(r.stdout.rstrip())
            except Exception as err:
                log(f"::warning::source size check failed: {err!r}")
            src_zip = tmp / "source.zip"
            subprocess.run(["zip", "-qr", str(src_zip), slug, "-x", "*/node_modules/*", "*/target/*", "*/.DS_Store"],
                           cwd=str(tmp), check=True)
            app, version = publish.read_meta(src_zip, slug)
            # A native Android project: only what it has a project for (desktop/, uniapp/) can be packed, as in publish.py.
            # Read here: src_zip is gone once this temporary folder closes.
            parts = {"android"} | publish.project_parts(src_zip) if publish.is_native_android(src_zip) else None
            slug = "".join(c for c in (app.get("slug") or slug).lower() if c.isalnum() or c == "-")[:60] or slug
            name = f"{slug}-{version}-source.zip"
            shutil.copy2(src_zip, rdir / name)
            files = [{"name": name, "kind": "source-zip", "platform": "", "size": (rdir / name).stat().st_size}]
            publish.OUT = rdir  # extract_icon writes into publish.OUT
            files.extend(publish.pet_preview(src_zip, app, slug, version))
            icon = publish.extract_icon(rdir / name, slug, version)
            if icon:
                files.append(icon)
            states = {}
            if "h5" in plats:
                if h5_ok:
                    # Static site folder + a short how-to, zipped like the web job does: <slug>-h5/ + README.txt.
                    h5 = tmp / "h5"
                    stage = h5 / f"{slug}-h5"
                    shutil.copytree(self.work / "uniapp" / "dist" / "build" / "h5", stage)
                    ensure_h5_config(stage)
                    (h5 / "README.txt").write_text(
                        "把整个文件夹放到任意网站空间（Nginx、OSS、Pages 等）即可访问。\n"
                        f"修改后端接口地址：直接编辑 {slug}-h5/static/config.js 里的 apiBaseUrl，保存后刷新页面即生效，无需重新打包。\n"
                        "本机试用：在这个文件夹里运行  npx serve  再打开提示的网址（不能直接双击 index.html）。\n",
                        encoding="utf-8")
                    zname = f"{slug}-{version}-h5.zip"
                    r = subprocess.run(["zip", "-qr", "-X", str(rdir / zname), ".", "-x", "*/.DS_Store"], cwd=str(h5))
                    if r.returncode == 0:
                        files.append({"name": zname, "kind": "h5-zip", "platform": "h5", "size": (rdir / zname).stat().st_size})
                        states["h5"] = "ok"
                    else:
                        states["h5"] = "failed"
                else:
                    states["h5"] = "failed"
        # Tauri app without an H5 site: its front end built for the browser, for the online preview (no platform status).
        if h5_ok and "h5" not in plats and any(p in DESKTOP for p in plats) and (self.work / "package.json").exists():
            zname = f"{slug}-{version}-web-preview.zip"
            try:
                r = subprocess.run(["bash", str(SCRIPTS / "web-preview.sh"), str(self.work), slug, str(rdir / zname)],
                                   cwd=str(self.work), capture_output=True, text=True, timeout=BUILD_TIMEOUT,
                                   env=child_env({"CI": "1"}, ai=True))
                if r.returncode == 0 and (rdir / zname).exists():
                    files.append({"name": zname, "kind": "web-preview", "platform": "", "size": (rdir / zname).stat().st_size})
                elif r.returncode != 3:
                    log("::warning::web preview build failed\n" + (r.stdout + r.stderr)[-2000:])
            except (OSError, subprocess.TimeoutExpired) as err:
                log(f"::warning::web preview build failed: {err}")
        # Mini-program only: the uni-app built for H5, for the online preview. Never fails the round.
        if h5_ok and "weixin" in plats and "h5" not in plats and not any(p in DESKTOP for p in plats) \
                and (self.work / "uniapp" / "package.json").exists():
            zname = f"{slug}-{version}-web-preview.zip"
            d = self.work / "uniapp"
            try:
                if self.ensure_deps(d, ["npm", "install", "--no-audit", "--no-fund"]):
                    r = subprocess.run(["bash", str(SCRIPTS / "uniapp-preview.sh"), str(d), slug, str(rdir / zname)],
                                       cwd=str(d), capture_output=True, text=True, timeout=BUILD_TIMEOUT,
                                       env=child_env({"CI": "1"}, ai=True))
                    if r.returncode == 0 and (rdir / zname).exists():
                        files.append({"name": zname, "kind": "web-preview", "platform": "", "size": (rdir / zname).stat().st_size})
                    elif r.returncode != 3:
                        log("::warning::mini-program web preview build failed\n" + (r.stdout + r.stderr)[-2000:])
                else:
                    log("::warning::mini-program web preview: npm install failed")
            except (OSError, subprocess.TimeoutExpired) as err:
                log(f"::warning::mini-program web preview build failed: {err}")
        for p in publish.PLATFORM_ORDER:
            if p in plats and p != "h5":
                states[p] = "unbuilt" if parts is None or p in parts else "skipped"  # installers and the mini-program wait for 打包
        states = {p: states[p] for p in publish.PLATFORM_ORDER if p in states}
        return app, slug, version, files, states

    def do_round(self, jid, job, version, plats, plats_csv, images, rdir, stop):
        raw_log = rdir / "agent.raw.log"  # a fresh log per round: usage is per round
        self.remove_private()
        self.ensure_uniapp(plats)

        # REQUEST.md: change request + earlier request + private uploads + target platforms.
        env = child_env({"REQUEST_B64": str(job.get("prompt_b64") or ""), "VERSION": version, "PLATFORMS": plats_csv})
        if self.run(["bash", str(SCRIPTS / "revise-request.sh"), str(self.work)], self.work, 300, env=env) != 0:
            raise RuntimeError("could not write REQUEST.md")

        self.jeecg_ref()
        self.new_request = True  # claude_once names the new request when it continues a conversation
        is_packfix = is_packfix_request(self.read_request())
        self.claude(with_project_map(PACKFIX_TASK if is_packfix else TASK, self.work), raw_log, CLAUDE_TIMEOUT, watch_activity=True)
        self.new_request = False
        # The agent log is not printed (2026-12-06): this repository is public and it holds the user's request and code.
        self.report_usage(jid, raw_log)

        if (self.work / "REFUSED.md").exists():
            msg = (self.work / "REFUSED.md").read_text(encoding="utf-8", errors="replace")[:2000]
            self.restore()
            self.finish(jid, {"status": "refused", "message": msg})
            return

        has_h5 = "h5" in plats
        self.callback(jid, {"status": "building", "message": "正在编译网站预览" if has_h5 else "正在检查代码"})
        self.pin_version(version)
        build_log = rdir / "build.log"
        ok = self.build(plats, build_log)
        if not ok:
            log(tail(build_log, 4000))
            self.callback(jid, {"status": "building", "message": "编译没有通过，AI 正在修复。"})
            prompt = ("The build of the project failed. Fix the code so that it builds, without changing the requirements "
                      "and without removing features. Do not run the build yourself; the factory builds it again after you. "
                      "Here is the end of the build output:\n\n" + tail(build_log, 6000))
            self.claude(prompt, raw_log, REPAIR_TIMEOUT, watch_activity=False)
            self.report_usage(jid, raw_log)
            if (self.work / "REFUSED.md").exists():
                (self.work / "REFUSED.md").unlink()
            self.pin_version(version)
            ok = self.build(plats, build_log)
            if not ok:
                log(tail(build_log, 4000))
                self.restore()
                self.finish(jid, {"status": "failed", "message": "AI 改完的代码没有通过编译，原来的版本不受影响。请换一种说法再试一次。"})
                return

        if is_packfix:
            parent_dir = rdir / "packfix-parent"
            shutil.rmtree(parent_dir, ignore_errors=True)
            parent_dir.mkdir(parents=True, exist_ok=True)
            try:
                sha = self.shas.get(self.head) or "HEAD"
                arc = subprocess.run(
                    ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "archive", sha],
                    cwd=str(self.work), capture_output=True, env=git_env(),
                )
                if arc.returncode == 0:
                    ext = subprocess.run(["tar", "-x", "-C", str(parent_dir)], input=arc.stdout, capture_output=True)
                    if ext.returncode == 0:
                        guard = subprocess.run(
                            [sys.executable, str(SCRIPTS / "packfix-guard.py"), str(parent_dir), str(self.work), str(self.work / "REQUEST.md")],
                            capture_output=True, text=True, env=child_env(),
                        )
                        if guard.stdout.strip():
                            log(guard.stdout.strip())
                        if guard.returncode != 0:
                            self.restore()
                            self.finish(jid, {"status": "failed", "message": "packfix-guard: 自动修复改到了编译报错以外的地方，已放弃这次修复，原来的版本不受影响。"})
                            return
            finally:
                shutil.rmtree(parent_dir, ignore_errors=True)

        app, slug, version, files, states = self.package(jid, plats, ok)
        rounds_dir = self.rounds / jid
        uploaded = []
        preview_too_big = publish.preview_too_big(files, rounds_dir, [rounds_dir / f["name"] for f in files if f["kind"] == "web-preview"])
        for f in files:
            if self.cancel.is_set():
                raise Cancelled()
            if f["kind"] == "source-zip" and unpacked_size(rounds_dir / f["name"]) > MAX_SOURCE:
                message = too_big_message(rounds_dir / f["name"])
                self.restore()
                shutil.rmtree(rounds_dir, ignore_errors=True)
                self.finish(jid, {"status": "failed", "message": message, "refund": True})
                return
            if f["kind"] == "web-preview" and not publish.preview_fits(rounds_dir / f["name"]):
                continue
            if upload_file(self.origin, jid, rounds_dir / f["name"]):
                uploaded.append(f)
            elif f["kind"] == "source-zip":
                self.restore()
                shutil.rmtree(rounds_dir, ignore_errors=True)
                self.finish(jid, {"status": "failed", "message": "保存源码失败，原来的版本不受影响。请重新发送。", "refund": True})
                return
            elif f["kind"] == "h5-zip":
                states["h5"] = "failed"
        files = uploaded

        # From here on the round is done: stop listening for cancel first.
        stop.set()
        if self.cancel.is_set():
            raise Cancelled()
        failed = [p for p, s in states.items() if s == "failed"]
        unbuilt = [p for p, s in states.items() if s == "unbuilt"]
        message = TURN_LIMIT_NOTE if self.turn_limited else ""
        if unbuilt:
            message += "代码已更新，还没打包：" + "、".join(publish.LABELS.get(p, p) for p in unbuilt) + "。"
        if failed:
            message += "以下版本没有打包成功：" + "、".join(publish.LABELS.get(p, p) for p in failed) + "。其余文件和源码可以正常下载。"
        # Snapshot first (private uploads are never committed): a commit that fails is a crashed round, so the head
        # and the workspace can never disagree.
        self.remove_private()
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", f"round {jid} v{version}")
        sha = self.git("rev-parse", "HEAD").stdout.strip()
        if not sha:
            raise RuntimeError("no commit after the round")

        # Only a done callback the Worker took moves the head. Retried for about 4 minutes: a lost done would
        # otherwise leave the round building on the page.
        status, data = self.callback(jid, {
            "status": "done", "message": message, "platform_states": states, "app": app,
            "files": files, "version": version, "rebuild": False, "session": True, "preview_too_big": preview_too_big,
            "native_pet": self.native_android() and publish.pet_metadata(app),
        }, tries=9)
        if status == 200 and isinstance(data, dict) and not data.get("ignored"):
            self.shas[jid] = sha
            self.head = jid
            log(f"round {jid}: done, head is now v{version}")
            return
        # Not taken: back to the head's code (restore() uses the head's commit, not this one).
        self.restore()
        if transient(status):
            # The Worker may have taken it after all (answer lost): keep the commit and the files, so a later round
            # made on top of it can still start from it, and so the publish job can publish it if the Worker lists it.
            self.shas[jid] = sha
            log(f"::warning::round {jid}: done callback not delivered ({status}); rolled back, will report failed")
            self.pending.append((jid, {"status": "failed", "message": "开发环境出错了，这次修改没有完成，原来的版本不受影响。请重新发送。", "refund": True}))
            return
        shutil.rmtree(rounds_dir, ignore_errors=True)
        if isinstance(data, dict) and data.get("ignored"):
            log(f"round {jid}: done callback ignored (cancelled or deleted meanwhile); rolled back")
        else:
            log(f"::warning::round {jid}: done callback refused ({status} {data}); rolled back")
            self.finish(jid, {"status": "failed", "message": "开发环境出错了，这次修改没有完成，原来的版本不受影响。请重新发送。", "refund": True})

    # -- main loop

    def loop(self):
        self.warm_win_check()
        self.warm_android_check()
        status, data = post_json(self.api(f"/api/factory/sessions/{self.sid}/ready"), {"run_id": self.run_id})
        log(f"ready: {status} {data}")
        if isinstance(data, dict) and data.get("stop"):
            return "ended"
        if status != 200:
            return "ready_failed"
        failures, refusals = 0, 0
        while True:
            if time.time() > self.started + NEW_ROUND_MIN * 60:
                return "max_age"
            if self.pending:
                self.flush_pending()
            asked = time.time()
            status, data = post_json(self.api(f"/api/factory/sessions/{self.sid}/next"), {"head": self.head}, timeout=45, tries=1)
            if status == 200 and isinstance(data, dict):
                failures = refusals = 0
                if data.get("stop"):
                    log(f"stop: {data.get('reason')}")
                    return str(data.get("reason") or "stop")
                if isinstance(data.get("job"), dict):
                    try:
                        self.round(data["job"])
                    except OutOfTime:
                        return "max_age"
                if time.time() - asked < 2:
                    time.sleep(2)  # {"wait": true} without a long poll: do not hammer the Worker
                continue
            if status and 400 <= status < 500:
                refusals += 1
                log(f"::warning::next answered {status} {data}")
                if refusals >= 3:
                    return "refused"
                time.sleep(5)
                continue
            # Network error or 5xx: back off, give up after ~10 minutes without the Worker.
            failures += 1
            if failures > 20:
                return "lost"
            time.sleep(min(30, 2 ** min(failures, 5)))


def check_env():
    bad = []
    if not UUID.match(os.environ.get("SESSION_ID", "")):
        bad.append("SESSION_ID")
    if not re.match(r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?$", os.environ.get("ORIGIN", "").rstrip("/")):
        bad.append("ORIGIN")
    if not os.environ.get("CALLBACK_SECRET"):
        bad.append("CALLBACK_SECRET")
    if bad:
        log(f"::error::missing or bad: {', '.join(bad)}")
        return False
    return True


def on_sigterm(*_):
    raise KeyboardInterrupt()


def main():
    if not check_env():
        return 1
    s = Session()
    # GitHub cancels a run with SIGINT then SIGTERM: leave through finally so the Worker hears "end".
    signal.signal(signal.SIGTERM, on_sigterm)
    if len(sys.argv) >= 2 and sys.argv[1] == "end":
        s.end(sys.argv[2] if len(sys.argv) > 2 else "ended")
        return 0
    if not UUID.match(s.head):
        log("::error::bad HEAD_ID")
        s.end("setup_failed")
        return 1
    reason = "error"
    try:
        reason = s.loop()
    except KeyboardInterrupt:
        reason = "interrupted"
    except Exception as err:  # noqa: BLE001
        log(f"::error::session loop crashed: {err!r}")
        reason = "error"
    finally:
        if s.pending:
            s.flush_pending()
        s.end(reason)
    log(f"session ended: {reason}; rounds kept for publish: {sorted(p.name for p in s.rounds.glob('*') if p.is_dir()) if s.rounds.exists() else []}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
