#!/usr/bin/env bash
# Runs Claude Code once, moving to the next model when the AI service fails (src/engine.js in the Worker lists them).
#
#   scripts/claude-run.sh <log> <append: 0|1> <claude args, without --model> ...
#
# Models: $CLAUDE_MODEL first, then the comma list $FALLBACK_MODELS. The model that worked is kept in
# $RUNNER_TEMP/ai-model, so a later step (the repair run, --continue) starts on it; a model that failed is kept in
# $RUNNER_TEMP/ai-failed and not tried again in this run. "Failed" = scripts/ai_error.py says the service refused or did
# not answer (a banned account, no credit, overloaded), never "the code did not build".
# Every attempt sources scripts/ai-env.sh for its own model in a subshell, so the step must NOT source it first (the
# step's environment keeps the raw secrets; Claude Code only ever sees the ones of its model).
# The Worker is told each failure ({"ai_error": ...}, it skips that service for a while) and the model that worked
# when it is not the first one ({"ai_model": ...}, it bills that model).
# LIVE_INPUT=1 (a new app): through scripts/live-input.py, which hands the AI what the user adds while it works.
set -u
log="$1"; append="$2"; shift 2
args=("$@")
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
state="${RUNNER_TEMP:-/tmp}/ai-model"
failed="${RUNNER_TEMP:-/tmp}/ai-failed"
touch "$failed"

claude=(claude)
if [ "${LIVE_INPUT:-}" = 1 ]; then
  if python3 "$here/live-input.py" check; then claude=(python3 "$here/live-input.py" "$(cd "$(dirname "$log")" && pwd)/$(basename "$log")")
  else echo "::warning::the AI cannot take additions while it works"; fi
fi

first="$(cat "$state" 2>/dev/null || true)"; first="${first:-${CLAUDE_MODEL:-}}"
models=("$first")
IFS=',' read -r -a more <<< "${FALLBACK_MODELS:-}"
for m in "${CLAUDE_MODEL:-}" "${more[@]}"; do
  [ -n "$m" ] || continue
  dup=0; for x in "${models[@]}"; do [ "$x" = "$m" ] && dup=1; done
  [ "$dup" = 1 ] || models+=("$m")
done

engine_of() { case "$1" in gpt-*|deepseek-*|gemini-*) echo gpt ;; *) echo claude ;; esac; }
started="$first"  # the conversation so far (if any) is this model's
[ "$append" = 1 ] || : > "$log"
rc=1; tried=0
for m in "${models[@]}"; do
  if grep -qxF -- "$m" "$failed" && [ "$m" != "${models[-1]}" ]; then continue; fi
  # A retry runs the whole task again: not when this step has already used most of its time.
  if [ "$tried" -gt 0 ] && [ "$SECONDS" -gt $(( ${FAILOVER_MAX_MINUTES:-30} * 60 )) ]; then
    echo "::warning::AI service failed after ${SECONDS}s: no time left to try another model"; break
  fi
  run=("${args[@]}")
  if [ "$tried" -gt 0 ] || [ "$(engine_of "$m")" != "$(engine_of "$started")" ]; then
    # Another AI service: its conversation cannot be continued. Start a new one and say why.
    note="Note: the AI service changed in the middle of this task, so this is a new conversation. Files may already be partly written or edited by the previous attempt: look at what is on disk (and git status / git diff when it is a git repository) before you go on."
    out=(); skip=0
    for ((i = 0; i < ${#run[@]}; i++)); do
      a="${run[$i]}"
      if [ "$a" = "--continue" ]; then continue; fi
      if [ "$a" = "-p" ] && [ $((i + 1)) -lt ${#run[@]} ]; then out+=("-p" "$note

${run[$((i + 1))]}"); i=$((i + 1)); continue; fi
      out+=("$a")
    done
    run=("${out[@]}")
  fi
  tried=$((tried + 1))
  start=$(wc -c < "$log" | tr -d ' ')
  echo "AI model: ${m:-default} (attempt $tried)"
  model_args=(); [ -n "$m" ] && model_args=(--model "$m")
  # GPT / DeepSeek: ask for fewer, bigger steps (scripts/gateway-rules.md; they took ~6x Claude's steps, 2026-12-07).
  if [ "$(engine_of "$m")" = gpt ] && [ -f "$here/gateway-rules.md" ]; then
    rules=$(cat "$here/gateway-rules.md")
    if [[ $m == gpt-* && -f "$here/gpt-compact.md" ]]; then
      rules+=$'\n\n'"$(cat "$here/gpt-compact.md")"
    fi
    model_args+=(--append-system-prompt "$rules")
  fi
  # ai-env.sh may rename the model for the request (gemini-4-neon -> -high / -xhigh); $m stays the job's name.
  ( export CLAUDE_MODEL="$m"; source "$here/ai-env.sh"; [ -n "$m" ] && model_args[1]="$CLAUDE_MODEL"
    exec "${claude[@]}" "${run[@]}" "${model_args[@]}" ) >> "$log" 2>&1
  rc=$?
  err="$(python3 "$here/ai_error.py" "$log" "$start" 2>/dev/null || true)"
  if [ -z "$err" ]; then
    [ -n "$m" ] && echo "$m" > "$state"
    if [ "$tried" -gt 1 ] && [ -n "$m" ]; then
      "$here/callback.sh" "$(python3 -c 'import json,sys;print(json.dumps({"ai_model":sys.argv[1]}))' "$m")" || true
    fi
    exit "$rc"
  fi
  # Only the kind goes to the (public) Actions log; the detail may quote the AI's reply: it goes to the Worker only.
  kind="$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("kind",""))' "$err" 2>/dev/null || true)"
  echo "::warning::AI service failed on ${m:-default}: ${kind:-error}"
  echo "$m" >> "$failed"
  "$here/callback.sh" "$(python3 -c 'import json,sys;e=json.loads(sys.argv[2]);e["model"]=sys.argv[1];print(json.dumps({"ai_error":e},ensure_ascii=False))' "$m" "$err")" || true
done
echo "::error::every AI model failed"
exit 78  # service exhausted; a previous version on disk is not a successful revision
