#!/usr/bin/env bash
# Opens the web addresses in this request with a real browser (scripts/web-capture.py) before the AI starts, and leaves
# their text, screenshots and pictures in <work>/ref-web/. The AI's own curl gets only a verification page from sites
# like 微信公众号 (2026-12-30). ref-* is private: never in the source zip, the live code or the project map.
#
# Usage:  scripts/read-web.sh <work-dir>
# Env:    MODE (empty | revise), GITHUB_EVENT_PATH (the request), CALLBACK_URL / CALLBACK_SECRET for scripts/callback.sh
#
# Adds what was read, or what could not be, to REQUEST.md, and tells the user on the page. Always exits 0.
# The log is public: counts only, never an address.
set -uo pipefail
work="${1:?usage: read-web.sh <work-dir>}"
here="$(cd "$(dirname "$0")" && pwd)"
now="$(mktemp)"
trap 'rm -f "$now"' EXIT
jq -r '.inputs.request_b64 // ""' "$GITHUB_EVENT_PATH" | base64 -d > "$now" || exit 0

# Repositories are cloned by the AI itself (agent/CLAUDE.md, 基于开源项目改); local addresses are not pages to read.
list=()
while IFS= read -r u; do [ -n "$u" ] && list+=("$u"); done < <(python3 "$here/web-capture.py" --urls "$now" "$now" "" \
  | grep -Ev '^https?://(www\.)?(github|gitee|gitlab)\.com/|^https?://(localhost|127\.|10\.|192\.168\.)' || true)
if [ "${#list[@]}" = 0 ]; then echo "no web addresses in the request"; exit 0; fi
echo "${#list[@]} addresses in the request"
"$here/callback.sh" '{"status":"generating","message":"正在打开你给的网址，读取里面的文字和图片。"}'

timeout 120 python3 -m pip install --quiet --break-system-packages playwright pillow || echo "::warning::playwright did not install"
if ! command -v google-chrome >/dev/null; then
  timeout 120 python3 -m playwright install --with-deps chromium >/dev/null 2>&1 || echo "::warning::chromium did not install"
fi
rm -rf "$work/ref-web"
timeout 270 python3 "$here/web-capture.py" "$work/ref-web" "${list[@]}" --max-pages 6 --images || echo "::warning::web-capture stopped"

# Stopped half way or crashed: no result.json, so nothing counts as read.
body=$(python3 - "$work" "${list[@]}" <<'PY'
import json, os, sys
work, urls = sys.argv[1], sys.argv[2:]
try:
    r = json.load(open(f"{work}/ref-web/result.json", encoding="utf-8"))
except (OSError, ValueError):
    r = {"read": 0, "failed": urls, "images": 0}
note, msg = "", ""
if r["read"]:
    note += ("\n\n用户给的网址已经替你打开读过：文字、截图和正文里的图片在 ref-web/，先读 ref-web/index.md，再读完每页文字、逐张看图片"
             "（用法见 CLAUDE.md「用户给了网址」）。不要再用 curl 或 WebFetch 去打开。\n")
    msg = "网址里的内容已经读到：文字" + (f"和 {r['images']} 张图片" if r["images"] else "和页面截图") + "，AI 正在照着做。"
if r["failed"]:
    note += "\n\n这些网址没能打开或读到内容（处理办法见 CLAUDE.md「用户给了网址」）：\n" + "".join(f"- {u}\n" for u in r["failed"])
    msg = ("有网址没读到，其他网址已读取。" if r["read"] else "没能读到你给的网址。") + "请把里面的文字或截图发过来，AI 才能照着做。"
with open(f"{work}/REQUEST.md", "a", encoding="utf-8") as f:
    f.write(note)
print(json.dumps({"status": "generating", "message": msg}, ensure_ascii=False))
PY
) || exit 0
"$here/callback.sh" "$body"
# The page lists them under 参考素材 (a new app only; src/brief.js in the Worker ignores the rest).
if [ -z "${MODE:-}" ]; then timeout 90 python3 "$here/brief.py" "$work" "${list[@]}" || echo "::warning::brief stopped"; fi
du -sh "$work/ref-web" 2>/dev/null | cut -f1 || true
exit 0
