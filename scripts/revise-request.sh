#!/usr/bin/env bash
# Writes <work>/REQUEST.md for one revise (修改) round, the same way build-app.yml's "Prepare workspace" step does in
# revise mode: the change request, the earlier request for context, the private uploads (reference images and
# requirement documents, converted to text), and the target platforms.
#
# Usage:  scripts/revise-request.sh <work-dir>
# Env:    REQUEST_B64   the change request, base64 of UTF-8 text
#         VERSION       the new version (e.g. 1.2.0)
#         PLATFORMS     comma list of target platforms
#         JOB_ID, IMAGE_COUNT, CALLBACK_URL, CALLBACK_SECRET   for scripts/fetch-images.sh, fetch-requirements.sh
#
# Used by scripts/session.py (dev session). build-app.yml keeps its own inline copy of the same logic.
set -euo pipefail

work="${1:?usage: revise-request.sh <work-dir>}"
here="$(cd "$(dirname "$0")" && pwd)"
printf '%s' "${VERSION:-}" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || { echo "::error::bad version"; exit 1; }
test -f "$work/app.json" || { echo "::error::app.json missing from the workspace"; exit 1; }

old_version=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1],encoding='utf-8')).get('version') or '')" "$work/app.json" 2>/dev/null || true)
if [ -f "$work/src-tauri/tauri.conf.json" ]; then
  old_version=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1],encoding='utf-8')).get('version') or '')" "$work/src-tauri/tauri.conf.json" 2>/dev/null || echo "$old_version")
fi
tmp="$(mktemp)"
{
  printf '# Revise an existing app (see CLAUDE.md, section "Revising an existing app")\n\n'
  if [ "${old_version:-1.0.0}" = "$VERSION" ]; then
    printf 'The current directory already holds a complete, working app (version %s). Change it as asked below. The version stays %s: this change is not a new release, so do not change any version number; add the changes to the top `## %s` entry of CHANGELOG.md (create it if missing).\n\n' "$VERSION" "$VERSION" "$VERSION"
  else
    printf 'The current directory already holds a complete, working app (version %s). Change it as asked below; the new version is %s.\n\n' "${old_version:-1.0.0}" "$VERSION"
  fi
  printf '## Change request (do this now)\n\n'
  printf '%s' "${REQUEST_B64:-}" | base64 -d
  printf '\n\n## Earlier request (already implemented, for context only)\n\n'
  if [ -f "$work/REQUEST.md" ]; then grep -v '^Target platforms:' "$work/REQUEST.md" | grep -v '^- ref-' | grep -v '^- requirements/' | head -c 6000 || true; fi
  printf '\n'
} > "$tmp"
mv "$tmp" "$work/REQUEST.md"

# Private reference images (no-op without any). Downloaded with per-request signatures.
"$here/fetch-images.sh" "$work"

# Requirement documents (<work>/requirements/doc-N.*): turned into plain text next to the original,
# and listed in REQUEST.md as the primary requirements.
if ls "$work"/requirements/doc-* >/dev/null 2>&1; then
  if ls "$work"/requirements/*.xlsx >/dev/null 2>&1; then pip install --quiet openpyxl || true; fi
  for f in "$work"/requirements/doc-*; do
    case "$f" in
      *.docx) pandoc -f docx -t gfm --wrap=none "$f" -o "${f%.docx}.md" 2>/dev/null || echo "::warning::could not convert a docx" ;;
      *.pdf) pdftotext -layout "$f" "${f%.pdf}.txt" 2>/dev/null || true ;;
      *.xlsx) python3 - "$f" <<'PYX' || echo "::warning::could not convert an xlsx"
import sys, csv, io
import openpyxl
src = sys.argv[1]
wb = openpyxl.load_workbook(src, data_only=True, read_only=True)
out = []
for ws in wb.worksheets:
    out.append(f"## Sheet: {ws.title}")
    buf = io.StringIO()
    w = csv.writer(buf)
    for row in ws.iter_rows(values_only=True):
        if any(c is not None for c in row):
            w.writerow(["" if c is None else c for c in row])
    out.append(buf.getvalue())
open(src[:-5] + ".md", "w", encoding="utf-8").write("\n".join(out))
PYX
        ;;
    esac
  done
  {
    printf '\n\nRequirement documents (PRIMARY requirements written by the user; read them completely before designing, see CLAUDE.md). Where a text conversion exists next to a docx/pdf/xlsx, read the converted .md/.txt first:\n'
    for f in "$work"/requirements/*; do printf -- '- requirements/%s\n' "$(basename "$f")"; done
  } >> "$work/REQUEST.md"
fi
# 需求文档: what the app must be, from all earlier requests (no-op without one). After the uploads: it is no upload.
"$here/fetch-requirements.sh" "$work"
if ls "$work"/ref-* >/dev/null 2>&1; then
  {
    printf '\n\nReference images (private visual references, open each with the Read tool; see CLAUDE.md):\n'
    for f in "$work"/ref-*; do printf -- '- %s\n' "$(basename "$f")"; done
  } >> "$work/REQUEST.md"
fi
printf '\n\nTarget platforms: %s\n' "${PLATFORMS:-}" >> "$work/REQUEST.md"
