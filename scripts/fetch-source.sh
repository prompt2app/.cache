#!/usr/bin/env bash
# Downloads the source zip (<slug>-<version>-source.zip) of one job.
#
# Usage:  scripts/fetch-source.sh <job_id> <out.zip>
# Env:    GITHUB_REPOSITORY, GH_TOKEN   for the release download (gh CLI)
#         ORIGIN                        Worker origin (e.g. https://prompt2app.dev); when empty it is taken
#                                       from CALLBACK_URL, like scripts/fetch-images.sh does
#         CALLBACK_SECRET               HMAC key shared with the Worker
#
# 1. GET /api/factory/jobs/<job_id>/source on the Worker: a dev-session round still kept in D1, else the file in the
#    site's private storage (where published jobs keep their files, scripts/store.py). The request is signed with HMAC-SHA256 over
#    "<unix time>.<nonce>.GET <path>" (same scheme and replay protection as callbacks and fetch-images.sh).
# 2. Fallback: release job-<job_id> (jobs published before the private storage, not moved yet).
set -uo pipefail

id="${1:?usage: fetch-source.sh <job_id> <out.zip>}"
out="${2:?usage: fetch-source.sh <job_id> <out.zip>}"
printf '%s' "$id" | grep -Eq '^[0-9a-f-]{36}$' || { echo "::error::bad job id"; exit 1; }

is_zip() { [ -s "$1" ] && [ "$(head -c 2 "$1")" = "PK" ]; }

rm -f "$out"

origin="${ORIGIN:-}"
if [ -z "$origin" ] && [ -n "${CALLBACK_URL:-}" ]; then origin="${CALLBACK_URL%%/api/callback/*}"; fi
code=000
if [ -z "$origin" ] || [ -z "${CALLBACK_SECRET:-}" ]; then
  echo "::warning::ORIGIN/CALLBACK_URL or CALLBACK_SECRET is missing: only the release is tried"
fi

path="/api/factory/jobs/${id}/source"
for attempt in 1 2 3 4; do
  [ -n "$origin" ] && [ -n "${CALLBACK_SECRET:-}" ] || break
  ts=$(date +%s)
  nonce=$(openssl rand -hex 16)
  sig=$(printf '%s.%s.GET %s' "$ts" "$nonce" "$path" | openssl dgst -sha256 -hmac "$CALLBACK_SECRET" | awk '{print $NF}')
  echo "::add-mask::$sig"
  code=$(curl -sS --max-time 120 -o "$out" -w '%{http_code}' "${origin}${path}" \
    -H "X-P2A-Timestamp: $ts" -H "X-P2A-Nonce: $nonce" -H "X-P2A-Signature: sha256=$sig" 2>/dev/null || echo 000)
  if [ "$code" = 200 ] && is_zip "$out"; then
    echo "source of $id: from the Worker"
    exit 0
  fi
  rm -f "$out"
  case "$code" in 4??) break ;; esac  # not there / not allowed: retrying will not help
  sleep $((attempt * 3))
done
# 2. The release (files not moved to the private storage yet).
if [ -n "${GITHUB_REPOSITORY:-}" ] && command -v gh >/dev/null 2>&1; then
  if gh release download "job-$id" --repo "$GITHUB_REPOSITORY" --pattern '*-source.zip' --output "$out" 2>/dev/null && is_zip "$out"; then
    echo "source of $id: from release job-$id"
    exit 0
  fi
  rm -f "$out"
fi
echo "::error::could not download the source of $id (Worker and release both failed, last HTTP $code)"
exit 1
