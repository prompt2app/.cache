#!/usr/bin/env bash
# Runs every verification gate from agent/CLAUDE.md on a generated project.
#
# Usage:  PLATFORMS=<csv> scripts/verify-app.sh <project-dir> <log-file>
# Env:    ONLY_JEECG=1  a revision: run only the front-end build (pnpm build), the JeecgBoot gate, the Windows type
#                       check (scripts/win-check.sh) and the Android plugin compile check (scripts/android-check.sh);
#                       the other gates run when the user packages
#         ONLY_FRONT=1  the fix before delivery (scripts/review-fix.py) changed nothing but the Tauri app's front end after
#                       every gate had passed: only the front end is built (and its tests run) again
#         PLATFORMS  requested platforms (windows,macos,android,h5,weixin). Desktop/Android ids select the
#                    Tauri gates, h5/weixin select the uni-app gates. Unset means the three desktop/mobile ones.
# Exit 0 only when all gates pass. On failure the log holds the failing gate and its output,
# which the workflow feeds back to Claude Code for one repair attempt.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"  # before the cd below: callers use a relative path
dir="${1:?project dir}"
log="${2:?log file}"
platforms=",${PLATFORMS:-windows,macos,android},"
# Resolve our own folder before leaving the caller's directory: BASH_SOURCE is relative (scripts/verify-app.sh).
: > "$log"
cd "$dir" || { echo "no such directory: $dir" > "$log"; exit 1; }

want_tauri=false
want_windows=false
want_android=false
want_h5=false
want_weixin=false
case "$platforms" in *,windows,*|*,macos,*|*,android,*) want_tauri=true ;; esac
case "$platforms" in *,windows,*) want_windows=true ;; esac
case "$platforms" in *,android,*) want_android=true ;; esac
case "$platforms" in *,h5,*) want_h5=true ;; esac
case "$platforms" in *,weixin,*) want_weixin=true ;; esac

missing() { echo "MISSING deliverable: $1" >> "$log"; exit 1; }
# Both new apps and revisions read this file after the last repair opportunity.
python3 -I "$here/check-app-json.py" app.json >> "$log" 2>&1 || exit 1

# A native Android project (Gradle at the root, no Tauri; agent/CLAUDE.md "Native Android project"): no Tauri gates;
# it is built here as the APK pack builds it (scripts/android-native-check.sh: ./gradlew assembleRelease in a copy).
native=false
if [ ! -f src-tauri/tauri.conf.json ] && [ -f gradlew ] && { [ -f settings.gradle ] || [ -f settings.gradle.kts ]; }; then
  native=true; want_tauri=false; want_windows=false; want_android=false
fi
has_jeecg=false
for f in jeecg-boot/jeecg-boot-module/jeecg-module-*/pom.xml jeecg-boot/jeecg-module-*/pom.xml server/jeecg-module-*/pom.xml; do
  [ -f "$f" ] && has_jeecg=true
done
if [ "${ONLY_JEECG:-}" = "1" ]; then
  # A Tauri app's front end is otherwise type-checked and bundled first when the user packages (tauri runs
  # `pnpm build` before every installer; 2026-12-07: an unclosed JSX tag failed Windows, Mac and Android at once).
  # A dev session round already runs `pnpm build` (scripts/session.py). An install that fails for the network is
  # the factory's trouble (a warning); a package that does not exist is the code's.
  if $want_tauri && [ -f package.json ] && node -e 'process.exit(require("./package.json").scripts?.build ? 0 : 1)' 2>/dev/null; then
    node "$here/fix-lockfile.mjs"
    inst=""; ok_inst=false
    for i in 1 2; do
      inst=$(pnpm install --no-frozen-lockfile 2>&1) && { ok_inst=true; break; }
      printf '%s\n' "$inst" | grep -qE 'ERR_PNPM_(FETCH_404|NO_MATCHING_VERSION)|No matching version|404 Not Found' && break
      sleep 15
    done
    if $ok_inst; then
      out=$(CI=1 pnpm build 2>&1); status=$?
      if [ $status -ne 0 ]; then
        { echo "GATE FAILED: the front end does not build (pnpm build, which every installer runs first; exit $status)"
          echo "$out" | tail -c 12000; } > "$log"; exit 1
      fi
    elif printf '%s\n' "$inst" | grep -qE 'ERR_PNPM_(FETCH_404|NO_MATCHING_VERSION)|No matching version|404 Not Found'; then
      { echo "GATE FAILED: pnpm install failed: a dependency in package.json does not exist"
        echo "$inst" | tail -c 6000; } > "$log"; exit 1
    else
      echo "::warning::verify-app: pnpm install failed (network?), front-end check skipped"
      printf '%s\n' "$inst" | tail -n 20
    fi
  fi
  # Windows-only Rust code is otherwise compiled first when the user packages (scripts/win-check.sh).
  if $want_windows; then
    out=$(bash "$here/win-check.sh" "$PWD" 2>&1); status=$?
    if [ $status -ne 0 ]; then { echo "$out" | tail -c 12000; } > "$log"; exit 1; fi
  fi
  # A native Android project is otherwise compiled first when the user packages the APK.
  if $native; then
    out=$(bash "$here/android-native-check.sh" "$PWD" 2>&1); status=$?
    if [ $status -ne 0 ]; then { echo "$out" | tail -c 12000; } > "$log"; exit 1; fi
  fi
  # The app's own Android plugin code (Kotlin) is otherwise compiled first when the user packages the APK.
  if $want_android; then
    out=$(bash "$here/android-check.sh" "$PWD" 2>&1); status=$?
    if [ $status -ne 0 ]; then { echo "$out" | tail -c 12000; } > "$log"; exit 1; fi
  fi
  $has_jeecg || { echo "ALL GATES PASSED (no JeecgBoot module)" >> "$log"; exit 0; }
  out=$(bash "$here/verify-jeecg.sh" "$PWD" 2>&1); status=$?
  if [ $status -ne 0 ]; then { echo "GATE FAILED: JeecgBoot check (exit $status)"; echo "$out" | tail -c 12000; } > "$log"; exit 1; fi
  echo "ALL GATES PASSED" >> "$log"; exit 0
fi

# Deliverables that the website and the publish step rely on.
for f in README.md LICENSE; do [ -f "$f" ] || missing "$f"; done
if $want_tauri; then
  # Swift / C# instead of Tauri (P2APP-94): the repair run must know that no fix to that code can help.
  if [ ! -f src-tauri/tauri.conf.json ] && [ -n "$(find . \( -name node_modules -o -name .git \) -prune -o \( -name '*.swift' -o -name '*.csproj' -o -name '*.xcodeproj' -o -name Package.swift \) -print 2>/dev/null | head -1)" ]; then
    missing "a Tauri project. The Windows / Mac version is written in Swift or C#. The factory packages these only from a Tauri project at the repository root: rewrite it as one (agent/CLAUDE.md, 「原生」 on Windows / Mac), start with: cp -R ../templates/tauri-app/. ."
  fi
  for f in src-tauri/tauri.conf.json src-tauri/src/lib.rs; do [ -f "$f" ] || missing "$f"; done
fi
if $native; then
  [ -f gradle/wrapper/gradle-wrapper.properties ] || missing "gradle/wrapper/gradle-wrapper.properties (the Gradle wrapper)"
  if [ -f p2a-android-prebuild.sh ]; then bash -n p2a-android-prebuild.sh 2>>"$log" || missing "p2a-android-prebuild.sh must be valid bash"; fi
fi
if $want_h5 || $want_weixin; then
  for f in uniapp/package.json uniapp/README.md uniapp/src/manifest.json uniapp/src/pages.json; do [ -f "$f" ] || missing "$f"; done
  # The AppID must stay a placeholder: the user brings their own.
  grep -q '"touristappid"' uniapp/src/manifest.json || missing "uniapp/src/manifest.json must keep mp-weixin appid \"touristappid\""
fi

# 业务系统 (APP_KIND=business): the backend and its database are deliverables too.
if [ "${APP_KIND:-}" = "business" ]; then
  [ -d server ] || $has_jeecg || missing "server/ (the backend)"
  for f in docs/ARCHITECTURE.md docs/DEVELOPMENT.md docs/DEPLOYMENT.md; do [ -f "$f" ] || missing "$f"; done
  schema=false
  for f in db/*.sql server/sql/*.sql server/db/*.sql jeecg-boot/sql/*.sql jeecg-boot/db/*.sql; do [ -f "$f" ] && schema=true; done
  $schema || missing "the database schema (server/sql/001_init.sql, or db/schema.sql with MySQL)"
  # mysql2 3.26+ refuses MySQL 8's default login over a plain connection (PUBLIC_KEY_RETRIEVAL_NOT_ALLOWED): the system
  # builds and passes its tests, and nobody can sign in once it is deployed.
  if [ -f server/package.json ] && grep -q '"mysql2"' server/package.json && \
     ! grep -rqE --include='*.ts' --include='*.js' --include='*.mjs' --exclude-dir=node_modules --exclude-dir=dist 'allowPublicKeyRetrieval|serverPublicKey|ssl *:' server; then
    missing "allowPublicKeyRetrieval: true in every mysql2 createPool / createConnection of server/ (without it the server cannot sign in to MySQL 8)"
  fi
fi

gates=()
if $native; then gates+=("bash '$here/android-native-check.sh' \"\$PWD\""); fi
if $want_tauri; then
  gates+=(
    "pnpm install --no-frozen-lockfile"
    "pnpm build"
    "cd src-tauri && cargo build"
    "cd src-tauri && cargo test"
    "cd src-tauri && cargo clippy -- -D warnings"
  )
  # cargo build above is Linux: #[cfg(windows)] code is compiled only by this check (scripts/win-check.sh).
  if $want_windows; then gates+=("bash '$here/win-check.sh' \"\$PWD\""); fi
  # Nor is the app's own Android plugin code (scripts/android-check.sh).
  if $want_android; then gates+=("bash '$here/android-check.sh' \"\$PWD\""); fi
fi
if $want_h5 || $want_weixin; then
  gates+=("cd uniapp && npm install --no-audit --no-fund")
  if $want_h5; then
    gates+=("cd uniapp && npm run build:h5 && test -f dist/build/h5/index.html")
  fi
  if $want_weixin; then
    gates+=("cd uniapp && npm run build:mp-weixin && test -f dist/build/mp-weixin/app.json && test -f dist/build/mp-weixin/project.config.json")
  fi
  # Unit tests for the pure logic, when the project defines them.
  gates+=("cd uniapp && if node -e 'process.exit(require(\"./package.json\").scripts?.test ? 0 : 1)'; then npm test; fi")
fi

# A Node.js backend must install, build and pass its own tests (which must not need a running database).
if [ -f server/package.json ]; then
  gates+=(
    "cd server && npm install --no-audit --no-fund"
    "cd server && npm run build --if-present"
    "cd server && if node -e 'process.exit(require(\"./package.json\").scripts?.test ? 0 : 1)'; then npm test; fi"
  )
fi

# The light business stacks (node:sqlite, or Python's sqlite3) need no database server, so they are started for real
# (business-smoke.sh).
if [ "${APP_KIND:-}" = "business" ] && ! $has_jeecg; then
  if [ -f server/package.json ]; then
    grep -rqs --include='*.ts' --include='*.js' --include='*.mjs' --exclude-dir=node_modules --exclude-dir=dist 'node:sqlite' server \
      && gates+=("bash '$here/business-smoke.sh' \"\$PWD/server\"")
  elif [ -f server/requirements.txt ] && grep -rqsE --include='*.py' '^ *(import|from) sqlite3' server; then
    [ -f server/start.sh ] || missing "server/start.sh (starts the Python server)"
    gates+=("bash '$here/business-smoke.sh' \"\$PWD/server\"")
  fi
fi

# A JeecgBoot module: merged into the official source, compiled, SQL run, started, APIs called (verify-jeecg.sh).
if $has_jeecg; then
  gates+=("bash '$here/verify-jeecg.sh' \"\$PWD\"")
fi

if [ "${ONLY_FRONT:-}" = "1" ] && $want_tauri; then
  gates=("pnpm install --no-frozen-lockfile" "CI=1 pnpm build" "CI=1 pnpm run --if-present test")
fi

for gate in ${gates[@]+"${gates[@]}"}; do
  out=$(bash -c "$gate" 2>&1)
  status=$?
  if [ $status -ne 0 ]; then
    {
      echo "GATE FAILED: $gate (exit $status)"
      echo "$out" | tail -c 12000
    } > "$log"
    exit 1
  fi
done
echo "ALL GATES PASSED" >> "$log"
exit 0
