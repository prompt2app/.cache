#!/usr/bin/env bash
# 需求文档: what an existing app must be, kept by the Worker (prompt2app src/appdoc.js) from all the user's requests and
# documents. Fetched before every 修改 into <work>/requirements/app-requirements.md and named in <work>/REQUEST.md; the
# folder is private and removed before the source is packed. Never fails the run: without one, nothing is added.
#
# Usage:  scripts/fetch-requirements.sh <work-dir>
# Env:    CALLBACK_URL (the origin is taken from it), CALLBACK_SECRET (HMAC key), JOB_ID
# Signed like fetch-images.sh. The text is never printed: this repository's logs are public.
set -uo pipefail

work="${1:?usage: fetch-requirements.sh <work-dir>}"
rm -f "$work/requirements/app-requirements.md" # an earlier round of a dev session
if [ -z "${CALLBACK_URL:-}" ] || [ -z "${CALLBACK_SECRET:-}" ] || [ -z "${JOB_ID:-}" ] || [ ! -f "$work/REQUEST.md" ]; then
  echo "requirements document: skipped"
  exit 0
fi
origin="${CALLBACK_URL%%/api/callback/*}"
path="/api/factory/jobs/${JOB_ID}/requirements"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
for attempt in 1 2 3; do
  ts=$(date +%s)
  nonce=$(openssl rand -hex 16)
  sig=$(printf '%s.%s.GET %s' "$ts" "$nonce" "$path" | openssl dgst -sha256 -hmac "$CALLBACK_SECRET" | awk '{print $NF}')
  echo "::add-mask::$sig"
  code=$(curl -sS --max-time 20 -o "$tmp" -w '%{http_code}' "${origin}${path}" \
    -H "X-P2A-Timestamp: $ts" -H "X-P2A-Nonce: $nonce" -H "X-P2A-Signature: sha256=$sig" 2>/dev/null) || code=000
  if [ "$code" = 200 ] && [ -s "$tmp" ]; then
    mkdir -p "$work/requirements"
    cp "$tmp" "$work/requirements/app-requirements.md"
    printf '\n\nRequirements document of this app: read requirements/app-requirements.md completely before you edit anything. It says what the app must be, from everything the user asked for so far (CLAUDE.md, "Requirements document of the app").\n' >> "$work/REQUEST.md"
    echo "requirements document: added"
    exit 0
  fi
  if [ "$code" = 404 ]; then echo "requirements document: none"; exit 0; fi
  sleep 3
done
echo "::warning::the requirements document could not be fetched, continuing without it"
