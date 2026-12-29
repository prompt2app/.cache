#!/usr/bin/env bash
# Pictures of the built website, to look at with the Read tool: what a visitor sees on a computer and on a phone.
#   shoot.sh <dist folder with index.html> <out folder> ["#/pages/menu/menu" more hash routes ...]
# Writes <route>-pc.png (1280 wide, first screen), <route>-pc-long.png (the page further down) and <route>-phone.png.
set -euo pipefail
dist="${1:?dist folder}"; out="${2:?out folder}"; shift 2
[ -f "$dist/index.html" ] || { echo "no index.html in $dist" >&2; exit 2; }
chrome=""
for c in "${CHROME:-}" google-chrome google-chrome-stable chromium chromium-browser "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"; do
  if [ -n "$c" ] && command -v "$c" >/dev/null 2>&1; then chrome="$c"; break; fi
done
[ -n "$chrome" ] || { echo "no Chrome on this machine: check the layout by reading the code" >&2; exit 3; }
mkdir -p "$out"; out="$(cd "$out" && pwd)"
port=$((20000 + RANDOM % 20000)); tmp="$(mktemp -d)"
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$dist" >/dev/null 2>&1 & srv=$!
trap 'kill $srv 2>/dev/null || true; rm -rf "$tmp"' EXIT
sleep 1
snap() { # <file> <width> <height> <hash>
  # A phone narrower than 500 px: headless Chrome's window does not go below that, so the page is put in a frame.
  local url="http://127.0.0.1:$port/index.html$4"
  if [ "$2" -lt 500 ]; then
    printf '<!doctype html><style>body{margin:0;background:#888}iframe{border:0;display:block;width:%spx;height:%spx}</style><iframe src="%s"></iframe>' "$2" "$3" "$url" > "$tmp/f.html"
    url="file://$tmp/f.html"
  fi
  timeout 60 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --user-data-dir="$tmp/p" \
    --window-size="$(( $2 < 500 ? 500 : $2 )),$3" --virtual-time-budget=8000 --screenshot="$out/$1" "$url" >/dev/null 2>&1 || true
  if [ -s "$out/$1" ]; then echo "$out/$1"; else echo "no picture: $1" >&2; fi
}
[ $# -gt 0 ] || set -- "#/"
for r in "$@"; do
  n="$(printf '%s' "$r" | sed -E 's/[?].*//; s/[^A-Za-z0-9]+/-/g; s/^-+|-+$//g')"; n="${n:-home}"
  snap "$n-pc.png" 1280 800 "$r"
  snap "$n-pc-long.png" 1280 3600 "$r"
  snap "$n-phone.png" 390 1800 "$r"
done
