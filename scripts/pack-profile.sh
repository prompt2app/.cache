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
if [[ $KIND == native ]]; then
  cp -R templates/android-native app
else
  cp -R templates/tauri-app app
  (cd app; node ../scripts/align-tauri.mjs; pnpm install --no-frozen-lockfile)
fi
start=$SECONDS
if [[ $phase == warm ]]; then
  curl -fsSL --proto '=https' --max-time 100 -H "Authorization: Bearer $GH_TOKEN" "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/artifacts/$ARTIFACT/zip" -o artifact.zip
  unset GH_TOKEN
  python -I -c 'import zipfile,shutil; shutil.copyfileobj(zipfile.ZipFile("artifact.zip").open("deps.tar.zst"),open("download.tar.zst","wb"))'
  test "$(sha256sum download.tar.zst | cut -d' ' -f1)" = "$(cat seed.sha)"
  zstd -dc download.tar.zst | tar -xf -
  if [[ -d seed/target ]]; then mv seed/target app/src-tauri/target; fi
  if [[ -d seed/gradle ]]; then mv seed/gradle/{wrapper,caches} "$GRADLE_USER_HOME/"; fi
  echo "RESTORE $KIND seconds=$((SECONDS-start))"
fi
cd app
case $KIND in
  windows) source ../scripts/desktop-release.sh; pnpm tauri build --bundles nsis; test -s "$(find src-tauri/target/release/bundle/nsis -name '*setup.exe' -print -quit)" ;;
  android) source ../scripts/desktop-release.sh; pnpm tauri android init --ci; python3 ../scripts/android-pack-fix.py .; pnpm tauri android build --apk --target aarch64; test -s "$(find src-tauri/gen/android -name '*.apk' -print -quit)" ;;
  native) ./gradlew --no-daemon --console=plain assembleRelease; test -s "$(find app/build/outputs/apk -name '*.apk' -print -quit)" ;;
esac
echo "RESULT $KIND $phase seconds=$((SECONDS-start))"
if [[ $phase == warm ]]; then exit 0; fi
mkdir ../seed
if [[ $KIND != native ]]; then
  (cd src-tauri; if [[ $KIND == windows ]]; then cargo clean --release -p app; else cargo clean --release --target aarch64-linux-android -p app; fi)
  python -I - <<'PY'
from pathlib import Path
import shutil
for p in Path('src-tauri/target').glob('**/release/bundle'):
    shutil.rmtree(p)
PY
  mv src-tauri/target ../seed/target
  rustc -Vv > ../seed/target/seed-rustc
fi
if [[ $KIND != windows ]]; then
  if [[ $KIND == android ]]; then bash src-tauri/gen/android/gradlew --stop; fi
  mkdir -p ../seed/gradle/caches
  mv "$GRADLE_USER_HOME/wrapper" ../seed/gradle/
  mv "$GRADLE_USER_HOME/caches/modules-2" ../seed/gradle/caches/
  if [[ $KIND == native ]]; then
    mv "$GRADLE_USER_HOME/caches/8.10.2" ../seed/gradle/caches/
    if [[ -d $GRADLE_USER_HOME/caches/jars-9 ]]; then mv "$GRADLE_USER_HOME/caches/jars-9" ../seed/gradle/caches/; fi
  fi
  find ../seed/gradle -type f \( -name '*.lock' -o -name '*.lck' -o -name gc.properties \) -delete
  mv "$GRADLE_USER_HOME" "$RUNNER_TEMP/gradle-cold"
fi
cd "$root"
mv app "$RUNNER_TEMP/app-cold"
tar -cf - seed | zstd -T2 -1 -o deps.tar.zst
sha256sum deps.tar.zst | cut -d' ' -f1 | tee seed.sha
mv seed "$RUNNER_TEMP/seed-cold"
