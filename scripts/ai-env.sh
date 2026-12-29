# Sourced by every step that runs Claude Code: points it at the right AI service for the model in $CLAUDE_MODEL.
#
#   claude-*  Anthropic or its gateway: secrets ANTHROPIC_BASE_URL + ANTHROPIC_AUTH_TOKEN (or ANTHROPIC_API_KEY).
#   deepseek-*  DeepSeek's own API only (secret DEEPSEEK_API_KEY).
#   gpt-* / gemini-*  GPT / Gemini models through a gateway that speaks Anthropic's /v1/messages (sub2api
#             "messages dispatch"): secrets GPT_BASE_URL + GPT_AUTH_TOKEN. Claude Code itself stays the agent; every
#             model it would pick on its own (haiku for small jobs, subagents) is the same model, so no request asks
#             for a claude-* name.
#
# Which one a job uses is decided by the prompt2app Worker (FACTORY_ENGINE) through the `model` input.
# Empty secrets are unset, not exported as "": the CLI would use them as-is.
#
# MODEL_EFFORT ("gpt-6.3-astra:max", the workflow's `effort` input): the thinking effort 「模型调度」 set for that model.
# It counts only while that model runs: a fallback model keeps its own default.
effort=""
case "${MODEL_EFFORT:-}" in
  "${CLAUDE_MODEL:-none}":high|"${CLAUDE_MODEL:-none}":xhigh|"${CLAUDE_MODEL:-none}":max) effort="${MODEL_EFFORT##*:}" ;;
esac
case "${CLAUDE_MODEL:-}" in
  deepseek-*)
    if [ -z "${DEEPSEEK_API_KEY:-}" ]; then
      echo "::error::model $CLAUDE_MODEL needs DEEPSEEK_API_KEY" >&2
      exit 1
    fi
    export ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic"
    export ANTHROPIC_AUTH_TOKEN="$DEEPSEEK_API_KEY"
    unset ANTHROPIC_API_KEY
    export ANTHROPIC_DEFAULT_HAIKU_MODEL="$CLAUDE_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$CLAUDE_MODEL" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$CLAUDE_MODEL" ANTHROPIC_SMALL_FAST_MODEL="$CLAUDE_MODEL" \
      CLAUDE_CODE_SUBAGENT_MODEL="$CLAUDE_MODEL"
    # DeepSeek takes low / high / max; its default is high.
    if [ "$effort" = max ]; then export CLAUDE_CODE_EFFORT_LEVEL=max; else unset CLAUDE_CODE_EFFORT_LEVEL; fi
    ;;
  gpt-*)
    if [ -z "${GPT_BASE_URL:-}" ] || [ -z "${GPT_AUTH_TOKEN:-}" ]; then
      echo "::error::model $CLAUDE_MODEL needs the secrets GPT_BASE_URL and GPT_AUTH_TOKEN"
    fi
    export ANTHROPIC_BASE_URL="${GPT_BASE_URL:-}"
    export ANTHROPIC_AUTH_TOKEN="${GPT_AUTH_TOKEN:-}"
    unset ANTHROPIC_API_KEY
    export ANTHROPIC_DEFAULT_HAIKU_MODEL="$CLAUDE_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$CLAUDE_MODEL" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$CLAUDE_MODEL" ANTHROPIC_SMALL_FAST_MODEL="$CLAUDE_MODEL" \
      CLAUDE_CODE_SUBAGENT_MODEL="$CLAUDE_MODEL"
    if [ -n "$effort" ]; then
      export CLAUDE_CODE_EFFORT_LEVEL="$effort"
    elif [ "$CLAUDE_MODEL" = gpt-6.3-astra ] && [ "${ASTRA_HIGH:-}" = true ]; then
      export CLAUDE_CODE_EFFORT_LEVEL=high
    else
      export CLAUDE_CODE_EFFORT_LEVEL="${GPT_EFFORT:-medium}"
    fi
    ;;
  gemini-*)
    if [ -z "${GPT_BASE_URL:-}" ] || [ -z "${GPT_AUTH_TOKEN:-}" ]; then
      echo "::error::model $CLAUDE_MODEL needs the secrets GPT_BASE_URL and GPT_AUTH_TOKEN"
    fi
    export ANTHROPIC_BASE_URL="${GPT_BASE_URL:-}"
    export ANTHROPIC_AUTH_TOKEN="${GPT_AUTH_TOKEN:-}"
    unset ANTHROPIC_API_KEY
    if [ "$CLAUDE_MODEL" = gemini-4-neon ]; then
      # New apps think harder than 修改 (site owner, 2026-12-23). build-app.yml sets NEW_APP.
      if [ "${NEW_APP:-}" = true ] || [ "$effort" = xhigh ]; then
        export CLAUDE_CODE_EFFORT_LEVEL=xhigh
      else
        export CLAUDE_CODE_EFFORT_LEVEL=high
      fi
      # The gateway picks the thinking level by the model name's suffix, not by the request's effort (a plain
      # gemini-4-neon is mapped to -medium there). claude-run.sh passes this name as --model.
      export CLAUDE_MODEL="$CLAUDE_MODEL-$CLAUDE_CODE_EFFORT_LEVEL"
    else
      unset CLAUDE_CODE_EFFORT_LEVEL
    fi
    export ANTHROPIC_DEFAULT_HAIKU_MODEL="$CLAUDE_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$CLAUDE_MODEL" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$CLAUDE_MODEL" ANTHROPIC_SMALL_FAST_MODEL="$CLAUDE_MODEL" \
      CLAUDE_CODE_SUBAGENT_MODEL="$CLAUDE_MODEL"
    ;;
  *)
    unset CLAUDE_CODE_EFFORT_LEVEL
    ;;
esac
unset GPT_BASE_URL GPT_AUTH_TOKEN DEEPSEEK_API_KEY effort
# Claude Code compacts the conversation on its own once the context passes this many tokens (2026-12-06): every AI step
# re-reads the whole context, so letting it grow to the model's limit made long runs very expensive.
export CLAUDE_CODE_AUTO_COMPACT_WINDOW="${AUTO_COMPACT_WINDOW:-500000}"
for v in ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_API_KEY; do
  if [ -z "${!v:-}" ]; then unset "$v"; fi
done
