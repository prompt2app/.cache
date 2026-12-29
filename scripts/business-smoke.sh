#!/usr/bin/env bash
# Starts the server of a light-stack business system (Node.js or Python, with SQLite, see agent/CLAUDE.md) on an empty data folder, twice:
# it must answer, refuse a wrong login with 4xx, and start again on the data it made.
# Usage:  business-smoke.sh <server dir>   (a Node one already installed and built; a Python one is installed here, in a venv of its own)
set -u
cd "$1" || exit 1
tmp=$(mktemp -d); pid=""
stop() { [ -n "$pid" ] && kill "$pid" 2>/dev/null && wait "$pid" 2>/dev/null; pid=""; }
trap 'stop; rm -rf "$tmp"' EXIT
port=$(node -e 'const s=require("net").createServer().listen(0,"127.0.0.1",()=>{console.log(s.address().port);s.close()})')
fail() { echo "business-smoke: $1"; echo "--- server log"; tail -c 4000 "$tmp/log"; exit 1; }
code() { curl -s -o "$tmp/body" -m 10 -w '%{http_code}' "$@" 2>/dev/null; }
if [ -f requirements.txt ]; then
  py=$(command -v python3.12 || command -v python3)  # the version the app is written for, where there is one
  { "$py" -m venv "$tmp/venv" && "$tmp/venv/bin/pip" install -q --disable-pip-version-check -r requirements.txt pytest httpx; } >"$tmp/log" 2>&1 \
    || fail "requirements.txt could not be installed"
  PATH="$tmp/venv/bin:$PATH"; export PATH PYTHONDONTWRITEBYTECODE=1
  if [ -d tests ]; then DATA_DIR="$tmp/test-data" python -m pytest -q -p no:cacheprovider tests >"$tmp/log" 2>&1 || fail "pytest failed"; fi
  start="bash start.sh"
else
  # npm start would leave its child running when it is stopped, so its command runs directly.
  start=$(node -p 'require("./package.json").scripts?.start || ""')
  [ -n "$start" ] || { echo "business-smoke: server/package.json needs a start script"; exit 1; }
fi
for round in first second; do
  PATH="$PWD/node_modules/.bin:$PATH" PORT=$port HOST=127.0.0.1 DATA_DIR="$tmp/data" bash -c "exec $start" >"$tmp/log" 2>&1 &
  pid=$!
  ok=false
  for _ in $(seq 30); do
    [ "$(code "http://127.0.0.1:$port/api/health")" = 200 ] && { ok=true; break; }
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.5
  done
  $ok || fail "the $round start did not answer 200 on /api/health with only PORT, HOST and DATA_DIR set"
  c=$(code -X POST -H 'content-type: application/json' -d '{"username":"p2acheck1","account":"p2acheck1","phone":"13800009999","password":"p2acheck1"}' "http://127.0.0.1:$port/api/auth/login")
  case "$c" in 4??) ;; *) fail "POST /api/auth/login with wrong details answered $c, expected 4xx ($(head -c 300 "$tmp/body"))" ;; esac
  stop
done
[ -f "$tmp/data/app.db" ] || fail "no app.db in DATA_DIR"
echo "business-smoke: started twice, login answers"
