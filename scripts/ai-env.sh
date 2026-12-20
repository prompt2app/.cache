# Sourced by every step that runs Claude Code: points it at the right AI service for the model in $CLAUDE_MODEL.
#
#   claude-*  Anthropic or its gateway: secrets ANTHROPIC_BASE_URL + ANTHROPIC_AUTH_TOKEN (or ANTHROPIC_API_KEY).
#   deepseek-*  DeepSeek's own API (secret DEEPSEEK_API_KEY), or the gateway below when it is not set.
#   gpt-* / deepseek-* / gemini-*  GPT / DeepSeek / Gemini models through a gateway that speaks Anthropic's /v1/messages (sub2api
#             "messages dispatch"): secrets GPT_BASE_URL + GPT_AUTH_TOKEN. Claude Code itself stays the agent; every
#             model it would pick on its own (haiku for small jobs, subagents) is the same model, so no request asks
#             for a claude-* name.
#
# Which one a job uses is decided by the prompt2app Worker (FACTORY_ENGINE) through the `model` input.
# Empty secrets are unset, not exported as "": the CLI would use them as-is.
case "${CLAUDE_MODEL:-}" in
  deepseek-*)
    # DeepSeek's own Anthropic-compatible API when the secret DEEPSEEK_API_KEY is set (2026-12-17: billed by use, not
    # sharing the gateway's quota); without it, the gateway as before.
    if [ -n "${DEEPSEEK_API_KEY:-}" ]; then
      export ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic"
      export ANTHROPIC_AUTH_TOKEN="$DEEPSEEK_API_KEY"
    else
      export ANTHROPIC_BASE_URL="${GPT_BASE_URL:-}"
      export ANTHROPIC_AUTH_TOKEN="${GPT_AUTH_TOKEN:-}"
    fi
    unset ANTHROPIC_API_KEY
    export ANTHROPIC_DEFAULT_HAIKU_MODEL="$CLAUDE_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$CLAUDE_MODEL" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$CLAUDE_MODEL" ANTHROPIC_SMALL_FAST_MODEL="$CLAUDE_MODEL" \
      CLAUDE_CODE_SUBAGENT_MODEL="$CLAUDE_MODEL"
    unset CLAUDE_CODE_EFFORT_LEVEL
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
    export CLAUDE_CODE_EFFORT_LEVEL="${GPT_EFFORT:-medium}"
    ;;
  gemini-*)
    if [ -z "${GPT_BASE_URL:-}" ] || [ -z "${GPT_AUTH_TOKEN:-}" ]; then
      echo "::error::model $CLAUDE_MODEL needs the secrets GPT_BASE_URL and GPT_AUTH_TOKEN"
    fi
    export ANTHROPIC_BASE_URL="${GPT_BASE_URL:-}"
    export ANTHROPIC_AUTH_TOKEN="${GPT_AUTH_TOKEN:-}"
    unset ANTHROPIC_API_KEY
    export ANTHROPIC_DEFAULT_HAIKU_MODEL="$CLAUDE_MODEL" ANTHROPIC_DEFAULT_SONNET_MODEL="$CLAUDE_MODEL" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$CLAUDE_MODEL" ANTHROPIC_SMALL_FAST_MODEL="$CLAUDE_MODEL" \
      CLAUDE_CODE_SUBAGENT_MODEL="$CLAUDE_MODEL"
    unset CLAUDE_CODE_EFFORT_LEVEL
    ;;
  *)
    unset CLAUDE_CODE_EFFORT_LEVEL
    ;;
esac
unset GPT_BASE_URL GPT_AUTH_TOKEN DEEPSEEK_API_KEY
# Claude Code compacts the conversation on its own once the context passes this many tokens (2026-12-06): every AI step
# re-reads the whole context, so letting it grow to the model's limit made long runs very expensive.
export CLAUDE_CODE_AUTO_COMPACT_WINDOW="${AUTO_COMPACT_WINDOW:-500000}"
for v in ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_API_KEY; do
  if [ -z "${!v:-}" ]; then unset "$v"; fi
done
