#!/usr/bin/env python3
"""AI conversation memory (AI 对话记忆): keeps the Claude Code conversation of an app between machines.

Claude Code writes its conversation to ~/.claude/projects/<work dir, non-alphanumerics as '-'>/<session uuid>.jsonl
(plus <uuid>/ for large tool results and memory/ for its own notes). After a run, `save` packs the newest conversation
of the work dir and stores it on the Worker for the app (its whole version chain); before the first run on a new
machine, `restore` puts it back, so `claude --continue` goes on with the same conversation instead of starting cold.

  restore  GET  /api/factory/jobs/<id>/memory   -> tar.gz (404: none). Headers: x-p2a-memory-sha256,
                                                   x-p2a-memory-stale "1" when the conversation ended on another
                                                   version than this job starts from (a rolled back or older version).
  save     POST /api/factory/jobs/<id>/memory   tar.gz body -> {"ok":true} (or {"ok":true,"skipped":true} when a newer
                                                   job already saved this app's conversation)

Signed like every factory request (scripts/session.py): HMAC-SHA256 with CALLBACK_SECRET over
"<unix time>.<nonce>.GET <path>" or "<unix time>.<nonce>.POST <path> <sha256 hex of the body>".

Usage:
  memory.py restore <job id> <work dir>   prints one word: restored | stale | none   (always exits 0)
  memory.py save <job id> <work dir>      prints: saved | skipped | none | failed      (always exits 0)
  memory.py compact <job id> <work dir>   /compact the conversation when it is long (COMPACT_AFTER); prints the result
Environment: CALLBACK_SECRET, and ORIGIN or CALLBACK_URL (the Worker origin is taken from it).
A missing or broken memory never fails a run: the AI then reads the code like before.
"""
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

UUID = re.compile(r"^[0-9a-f-]{36}$")
MAX_BYTES = 30 * 1024 * 1024
# 压缩记忆 (2026-12-06): every AI step re-reads the whole conversation, so a long history made one revise cost tens of
# millions of tokens. After a run whose context is above COMPACT_AFTER tokens, Claude Code's /compact turns the
# conversation into a summary of what matters, and only the part from the last compaction on is stored.
COMPACT_AFTER = int(os.environ.get("MEMORY_COMPACT_AFTER") or 150000)
COMPACT_PROMPT = ("/compact Write one concise handoff under 5000 tokens. Merge earlier summaries; never quote them or replay the conversation. Keep what the next change request on this app needs: what the app is for, its structure "
                  "(files, modules, data model, build setup), decisions and conventions, what the user asked for and "
                  "prefers, known problems and anything left unfinished. Drop file contents, build and test output and "
                  "step-by-step tool results.")
GPT_COMPACT = Path(__file__).resolve().with_name("gpt-compact.md")


def gpt_compact_rules(model):
    if not str(model or "").startswith("gpt-") or not GPT_COMPACT.is_file():
        return ""
    return GPT_COMPACT.read_text(encoding="utf-8").strip()


# What a stored archive may hold: the conversation, its side folder, and Claude Code's own memory notes.
MEMBER = re.compile(r"^(?:[0-9a-f-]{36}\.jsonl|[0-9a-f-]{36}(?:/[A-Za-z0-9._-]+)+|memory(?:/[A-Za-z0-9._-]+)*)$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def origin():
    o = os.environ.get("ORIGIN", "").rstrip("/")
    if not o:
        cb = os.environ.get("CALLBACK_URL", "")
        o = cb.split("/api/callback/")[0] if "/api/callback/" in cb else ""
    return o if re.match(r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?$", o) else ""


def project_dir(work):
    """Where Claude Code keeps the conversations of runs started in `work`."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    return base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path(work).resolve()))


def signed(raw):
    secret = os.environ.get("CALLBACK_SECRET", "")
    ts = str(int(time.time()))
    nonce = secrets.token_hex(16)
    sig = hmac.new(secret.encode(), f"{ts}.{nonce}.".encode() + raw, hashlib.sha256).hexdigest()
    return {"X-P2A-Timestamp": ts, "X-P2A-Nonce": nonce, "X-P2A-Signature": f"sha256={sig}", "user-agent": "prompt2app-factory"}


def request(method, path, body=None, tries=3):
    """(status, headers, bytes); status 0 for a network error. Retries network errors and 5xx."""
    url = origin() + path
    for attempt in range(tries):
        raw = f"GET {path}".encode() if body is None else f"POST {path} {hashlib.sha256(body).hexdigest()}".encode()
        headers = signed(raw)
        if body is not None:
            headers["content-type"] = "application/octet-stream"
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                return resp.status, resp.headers, resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as err:
            status, hdrs, data = err.code, err.headers, (err.read() if err.fp else b"")
        except (urllib.error.URLError, OSError, ValueError) as err:
            log(f"::warning::memory: request failed: {err}")
            status, hdrs, data = 0, {}, b""
        if status and status < 500:
            return status, hdrs, data
        if attempt + 1 < tries:
            time.sleep(3 * (2 ** attempt))
    return status, hdrs, data


def engine_of(model):
    """"gpt" for the gateway models (gpt-* / deepseek-* / gemini-*, scripts/ai-env.sh), else "claude". A conversation never
    continues across the two: each side's thinking blocks are signed for its own service and would be rejected by the
    other."""
    return "gpt" if str(model or "").startswith(("gpt-", "deepseek-", "gemini-")) else "claude"


def conversation_engine(path):
    """Engine of the last assistant message in a Claude Code conversation file, or None when there is none."""
    last = None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"assistant"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                model = (ev.get("message") or {}).get("model") if ev.get("type") == "assistant" else None
                if model and model != "<synthetic>":
                    last = model
    except OSError:
        return None
    return engine_of(last) if last else None


def newest_conversation(work):
    d = project_dir(work)
    convs = [p for p in d.glob("*.jsonl") if UUID.match(p.stem)] if d.is_dir() else []
    return max(convs, key=lambda p: p.stat().st_mtime) if convs else None


def context_tokens(work):
    """Context of the newest conversation of `work`: input + cache read + cache write tokens of its last AI step after
    its last compaction (0 when there is none, or when it was just compacted and nothing ran since)."""
    conv = newest_conversation(work)
    if not conv:
        return 0
    last = 0
    try:
        with open(conv, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"compact_boundary"' in line:
                    last = 0
                    continue
                if '"usage"' not in line or '"assistant"' not in line:
                    continue
                try:
                    msg = json.loads(line).get("message") or {}
                except ValueError:
                    continue
                u = msg.get("usage") or {}
                n = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                if n and msg.get("model") != "<synthetic>":
                    last = n
    except OSError:
        return 0
    return last


def compact(work, model=None, env=None, timeout=120):
    """/compact the newest conversation of `work` when its context is above COMPACT_AFTER. Returns a short word for the
    log: "short", "compacted <before> -> <after>" or "failed". Never raises. `env`: the AI environment (scripts/ai-env.sh
    or session.py child_env); the factory secrets are removed from it either way."""
    try:
        # Avoid starting optional work when packaging needs the remaining job time.
        until = int(os.environ.get("MEMORY_COMPACT_UNTIL") or 0)
        if until and time.time() + timeout >= until:
            return "late"
        before = context_tokens(work)
        if COMPACT_AFTER <= 0 or before <= COMPACT_AFTER:
            return "short"
        run_env = dict(env if env is not None else os.environ)
        # Scope the output budget to /compact, not the coding process.
        run_env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "5000"
        for v in ("CALLBACK_SECRET", "GH_TOKEN", "GITHUB_TOKEN"):
            run_env.pop(v, None)
        model = model if model is not None else run_env.get("CLAUDE_MODEL", "")
        rules = gpt_compact_rules(model)
        prompt = "/compact " + rules if rules else COMPACT_PROMPT
        cmd = ["claude", "-p", prompt, "--continue", "--dangerously-skip-permissions", "--output-format", "json"]
        if model:
            cmd += ["--model", model]
        out = subprocess.run(cmd, cwd=work, env=run_env, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        conv = newest_conversation(work)
        if out.returncode != 0 or not conv or '"compact_boundary"' not in conv.read_text(encoding="utf-8", errors="replace"):
            log(f"::warning::memory: compact failed (exit {out.returncode}): {out.stderr[-300:]!r}")
            return "failed"
        return f"compacted {before} -> {context_tokens(work) or 'summary'}"
    except subprocess.TimeoutExpired:
        return "timeout"
    except Exception as err:  # noqa: BLE001 - compacting is a bonus, never a reason to fail a run
        log(f"::warning::memory: compact crashed: {err!r}")
        return "failed"


def trimmed(conv):
    """The conversation file from its last compaction on (Claude Code only loads that part on --continue)."""
    data = conv.read_bytes()
    cut = data.rfind(b'"compact_boundary"')
    if cut < 0:
        return data
    start = data.rfind(b"\n", 0, cut) + 1
    return data[start:]


def restore(job_id, work, model=None):
    """Puts the app's stored conversation back for runs in `work`. Returns "restored", "stale" or "none".
    `model` (default $CLAUDE_MODEL): a conversation of the other engine (Claude vs GPT) is not restored."""
    if not UUID.match(job_id or "") or not origin() or not os.environ.get("CALLBACK_SECRET"):
        return "none"
    status, headers, data = request("GET", f"/api/factory/jobs/{job_id}/memory")
    if status != 200 or not data or len(data) > MAX_BYTES:
        if status not in (200, 404):
            log(f"::warning::memory: restore answered {status}")
        return "none"
    want = (headers.get("x-p2a-memory-sha256") or "").lower()
    if want and hashlib.sha256(data).hexdigest() != want:
        log("::warning::memory: checksum mismatch, not restored")
        return "none"
    dest = project_dir(work)
    tmp = dest.with_name(dest.name + ".restore")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = []
            for m in tar.getmembers():
                name = m.name.lstrip("./")
                if not name or not MEMBER.match(name) or not (m.isfile() or m.isdir()):
                    continue
                m.name = name
                members.append(m)
            if not any(m.name.endswith(".jsonl") and "/" not in m.name for m in members):
                return "none"
            tar.extractall(tmp, members=members, filter="data")
        want_engine = engine_of(model if model is not None else os.environ.get("CLAUDE_MODEL", ""))
        convs = [p for p in tmp.glob("*.jsonl") if UUID.match(p.stem)]
        had = {conversation_engine(p) for p in convs} - {None}
        if had and want_engine not in had:
            log(f"memory: the stored conversation is from {'/'.join(sorted(had))}, this run uses {want_engine}: not restored")
            return "none"
        dest.mkdir(parents=True, exist_ok=True)
        for p in tmp.iterdir():
            target = dest / p.name
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            shutil.move(str(p), str(target))
    except (tarfile.TarError, OSError, EOFError) as err:
        log(f"::warning::memory: could not unpack: {err!r}")
        return "none"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "stale" if headers.get("x-p2a-memory-stale") == "1" else "restored"


def add_conv(tar, conv):
    body = trimmed(conv)
    info = tarfile.TarInfo(conv.name)
    info.size, info.mtime, info.mode = len(body), int(conv.stat().st_mtime), 0o644
    tar.addfile(info, io.BytesIO(body))


def pack(work):
    """tar.gz of the newest conversation of `work` (with its side folder and memory/), or None."""
    d = project_dir(work)
    convs = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []
    convs = [p for p in convs if UUID.match(p.stem)]
    if not convs:
        return None
    conv = convs[0]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tar:
        add_conv(tar, conv)
        for extra in (d / conv.stem, d / "memory"):
            if extra.is_dir():
                for p in sorted(extra.rglob("*")):
                    rel = p.relative_to(d).as_posix()
                    if p.is_file() and not p.is_symlink() and MEMBER.match(rel):
                        tar.add(p, arcname=rel, recursive=False)
    data = buf.getvalue()
    if len(data) > MAX_BYTES:
        # Too big with the side folder: the conversation alone.
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tar:
            add_conv(tar, conv)
        data = buf.getvalue()
    return data if len(data) <= MAX_BYTES else None


def save(job_id, work):
    """Stores the newest conversation of `work` as the app's memory. Returns "saved", "skipped", "none" or "failed"."""
    if not UUID.match(job_id or "") or not origin() or not os.environ.get("CALLBACK_SECRET"):
        return "none"
    try:
        data = pack(work)
    except OSError as err:
        log(f"::warning::memory: could not pack: {err!r}")
        return "failed"
    if data is None:
        return "none"
    status, _, body = request("POST", f"/api/factory/jobs/{job_id}/memory", data)
    if status != 200:
        log(f"::warning::memory: save answered {status} {body[:200]!r}")
        return "failed"
    try:
        answer = json.loads(body.decode("utf-8") or "{}")
    except ValueError:
        answer = {}
    return "skipped" if answer.get("skipped") else "saved"


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("restore", "save", "compact"):
        log("usage: memory.py restore|save|compact <job id> <work dir>")
        return 0
    _, cmd, job_id, work = sys.argv
    try:
        out = restore(job_id, work) if cmd == "restore" else save(job_id, work) if cmd == "save" else compact(work)
    except Exception as err:  # noqa: BLE001 - memory is a bonus, never a reason to fail a run
        log(f"::warning::memory {cmd} crashed: {err!r}")
        out = "none" if cmd == "restore" else "failed"
    print(out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
