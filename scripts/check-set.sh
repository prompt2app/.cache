#!/usr/bin/env bash
set -euo pipefail
[[ "$MODEL_INPUT" == gpt-6.3-astra && "${GPT_EFFORT:-medium}" == medium && -z "$MODE" && -z "$APP_KIND" && "$PLATFORMS" == windows,macos,android,h5,weixin ]] || exit 2
[[ "$CHECK_SET" == C || "$CHECK_SET" == D ]] || exit 2
fetch_md() {
  local dest="$HOME/.claude/skills/$1" tmp
  tmp=$(mktemp "$RUNNER_TEMP/rule.XXXXXXXX")
  curl --disable -fsS --proto '=https' --max-time 20 --retry 2 "https://raw.githubusercontent.com/$2" -o "$tmp"
  printf '%s  %s\n' "$3" "$tmp" | shasum -a 256 -c - >/dev/null
  mkdir -p "$dest"
  install -m 600 "$tmp" "$dest/SKILL.md"
  rm -- "$tmp"
}
fetch_md product-verification VersoXBT/claude-recommended-skills/e290cdd9ab51461ed7ec1e8743b27d6dbeb6a715/product-verification/SKILL.md 6f794bdc5438fc5eee601b49f10906729a48e9249c8c6c3baa0b72021cbeea05
if [[ "$CHECK_SET" == D ]]; then
  fetch_md karpathy-guidelines forrestchang/andrej-karpathy-skills/2c606141936f1eeef17fa3043a72095b4765b9c2/skills/karpathy-guidelines/SKILL.md 6e22cc54cb02a5e98ae42d06d9d7292db0c1b43894831b32879beb0166b2aea7
  printf 'Invoke the karpathy-guidelines skill before coding. '
fi
printf 'Invoke the product-verification skill for acceptance checks before finishing. Use only isolated local test data and local services for these checks. No external side effects, subagents or interactive approval. Focus on 3-5 core scenarios and reuse valid results for unchanged code. Follow the existing project rules in case of conflict.'
