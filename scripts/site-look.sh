#!/usr/bin/env bash
# After the AI wrote a website (agent/CLAUDE.md "Websites"): builds it, takes pictures of it and writes the prompt that
# makes the AI look at them and fix what is wrong. The AI alone skipped this (2026-12-29: a site went out whose buttons all
# had the browser's grey default look).
#
#   scripts/site-look.sh <work dir> <round: 1|2>      prompt -> $RUNNER_TEMP/look-prompt.txt
# Exit 0: run the AI with that prompt. Exit 1: nothing to do (not a website, no Chrome, or round 2 without problems).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="${1:?work dir}"; round="${2:-1}"; tmp="${RUNNER_TEMP:-/tmp}"
prompt="$tmp/look-prompt.txt"; rm -f "$prompt"
[ -f "$work/uniapp/package.json" ] || exit 1
python3 -I - "$work" <<'PY' || exit 1
import pathlib, re, sys
names = ("大图沉浸|杂志画报|科技产品|稳重企业|温馨小店|极简留白|暗色高级|活力撞色|Full-bleed photo|Magazine|Tech product|Corporate|Cozy shop|"
         "Minimal|Dark luxury|Color pop|写真メイン|マガジン|テックプロダクト|コーポレート|ぬくもりショップ|ミニマル|ダークラグジュアリー|カラーポップ|"
         "site-(?:photo|magazine|tech|company|shop|minimal|luxury|pop)")
text = ""
for name in ("REQUEST.md", "README.md", "uniapp/README.md"):
    p = pathlib.Path(sys.argv[1], name)
    if p.is_file():
        text += p.read_text(encoding="utf-8", errors="replace") + "\n"
sys.exit(0 if re.search(r"(?:界面主题|UI theme|UIテーマ)\W{0,6}(?:" + names + ")", text) else 1)
PY

out="$tmp/look"; rm -rf "$out"
# The build runs code the AI wrote: without this step's keys.
clean=(env -i PATH="$PATH" HOME="$HOME" LANG=C.UTF-8 RUNNER_TEMP="$tmp" ${CHROME:+CHROME="$CHROME"})
if ! (cd "$work/uniapp" && { [ -d node_modules ] || "${clean[@]}" timeout 300 npm install --no-audit --no-fund; } && "${clean[@]}" timeout 300 npm run build:h5) > "$tmp/look-build.log" 2>&1; then
  echo "site look: the H5 build failed, the verification step handles it"; exit 1
fi
if ! "${clean[@]}" timeout 400 python3 "$here/../templates/sites/look.py" "$work/uniapp/dist/build/h5" "$out" --pages "$work/uniapp/src/pages.json" > "$tmp/look.txt" 2> "$tmp/look.err"; then
  echo "::warning::site look: no pictures"; exit 1
fi
found=$(sed -n 's/^PROBLEMS //p' "$tmp/look.txt")
echo "site look: round $round, $(grep -c '\.png$' "$tmp/look.txt") pictures, ${found:-0} problems"
if [ "$round" != 1 ] && [ "${found:-0}" = 0 ]; then exit 1; fi
{
  echo "The platform built the website and took pictures of it, as a visitor sees it (this replaces the rule not to start a browser: do not start one yourself). Now check your own work:"
  echo "1. Open every picture below with the Read tool: *-pc-* are 1280x800 screens, two in a picture; *-phone-* are 390x844 screens side by side. Each screen is the page scrolled one screen further, so a fixed header shows on every screen: that is not a fault."
  echo "2. Compare the first screen with the demo of your site style in ../templates/sites/demo/ and go through the README's list: do buttons, fields and cards carry your design; is every text readable on what is behind it; are the photos real, whole and in one tone; do headlines break well; is anything cut off, overlapping, crooked or empty; is the phone version laid out for a phone."
  echo "3. Fix everything you find, and every problem a program found (listed below), at its cause. Then run the H5 build and the tests again. The platform takes new pictures afterwards."
  echo "Change only what is wrong or clearly weaker than the demo; keep the content and features. Finish with the same kind of closing summary as before, about the whole website, in the user's language; do not talk about pictures or this check."
  echo
  sed -n '1,/^PROBLEMS /p' "$tmp/look.txt"
  sed '1,/^PROBLEMS /d' "$tmp/look.txt" | head -40
} > "$prompt"
