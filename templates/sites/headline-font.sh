#!/usr/bin/env bash
# A small serif font file with only the characters the headlines use (about 50-80 KB), so big serif titles look the same on
# Windows, Android and Mac. Noto Serif CJK, SIL Open Font License 1.1.
#   headline-font.sh <out.woff2> <all headline text, or @file> [SC|JP|TC|KR] [Regular|Medium|SemiBold|Bold]
set -euo pipefail
out="${1:?out.woff2}"; text="${2:?text}"; region="${3:-SC}"; weight="${4:-SemiBold}"
case "$region" in SC|JP|TC|KR) ;; *) echo "region: SC JP TC KR" >&2; exit 2;; esac
case "$weight" in Regular|Medium|SemiBold|Bold) ;; *) echo "weight: Regular Medium SemiBold Bold" >&2; exit 2;; esac
cache="${TMPDIR:-/tmp}/p2a-fonts"; mkdir -p "$cache" "$(dirname "$out")"
src="$cache/NotoSerif$region-$weight.otf"
if [ ! -s "$src" ]; then
  curl -fsSL --retry 2 --max-time 120 -o "$src.part" "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Serif/SubsetOTF/$region/NotoSerif$region-$weight.otf"
  mv "$src.part" "$src"
fi
if ! python3 -c "import fontTools, brotli" 2>/dev/null; then
  timeout 120 python3 -m pip install --quiet --break-system-packages fonttools brotli
fi
list="$cache/text-$$.txt"; trap 'rm -f "$list"' EXIT
if [ "${text#@}" != "$text" ]; then cat "${text#@}" > "$list"; else printf '%s' "$text" > "$list"; fi
printf '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ，。、：；！？·—…（）「」《》“”‘’,.:;!?&%%+-/¥$' >> "$list"
python3 -m fontTools.subset "$src" --text-file="$list" --flavor=woff2 --layout-features='*' --output-file="$out"
echo "$out $(wc -c < "$out") bytes"
