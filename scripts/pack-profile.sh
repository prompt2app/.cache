#!/usr/bin/env bash
# Disposable hosted runners; only committed templates, no callbacks or signing.
set -euo pipefail
phase=$1
root=$PWD
export CARGO_TERM_COLOR=never
if [[ $KIND != windows ]]; then
  if [[ $KIND == android ]]; then
    export NDK_HOME="$ANDROID_HOME/ndk/$NDK_VERSION"
    if [[ ! -d $NDK_HOME ]]; then "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" "ndk;$NDK_VERSION"; fi
  fi
  export GRADLE_USER_HOME="$HOME/.gradle"
  mkdir -p "$GRADLE_USER_HOME/init.d"
  # Exercise the same repository settings as the factory.
  python3 - "$KIND" <<'PY'
from pathlib import Path
import sys,textwrap
s=Path('.github/workflows/build-app.yml').read_text().split("mirror.gradle <<'GRADLE'\n",1)[1].split('\n          GRADLE',1)[0]
if sys.argv[1]=='native':
    s=s[:s.index('allprojects {')] + s[s.index('settingsEvaluated {',s.index('allprojects {')):] if 'settingsEvaluated {' in s[s.index('allprojects {'):] else s[:s.index('allprojects {')]
(Path.home()/'.gradle/init.d/mirror.gradle').write_text(textwrap.dedent(s))
PY
  echo 'kotlin.jvm.target.validation.mode=warning' >> "$GRADLE_USER_HOME/gradle.properties"
fi
if [[ $KIND != native ]]; then
  (cd app; node ../scripts/align-tauri.mjs; pnpm install --no-frozen-lockfile)
fi
start=$SECONDS
cd app
case $KIND in
  windows) source ../scripts/desktop-release.sh; pnpm tauri build --bundles nsis; test -s "$(find src-tauri/target/release/bundle/nsis -name '*setup.exe' -print -quit)" ;;
  android) source ../scripts/desktop-release.sh; pnpm tauri android init --ci; python3 ../scripts/android-pack-fix.py .; pnpm tauri android build --apk --target aarch64; test -s "$(find src-tauri/gen/android -name '*.apk' -print -quit)" ;;
  native) ./gradlew --no-daemon --console=plain assembleRelease; test -s "$(find app/build/outputs/apk -name '*.apk' -print -quit)" ;;
esac
echo "RESULT $KIND $phase seconds=$((SECONDS-start))"
if [[ $KIND == native ]]; then
  apk=$(find app/build/outputs/apk -name '*.apk' -print -quit)
  unzip -tq "$apk"
  "$ANDROID_HOME/build-tools/35.0.0/aapt" dump badging "$apk" | grep '^package:'
fi
