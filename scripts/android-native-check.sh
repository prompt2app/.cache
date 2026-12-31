#!/usr/bin/env bash
# Builds a native Android project (Gradle at the root, no Tauri; agent/CLAUDE.md "Native Android project") the way
# the APK pack does (build-app.yml job android: p2a-android-prebuild.sh, then ./gradlew assembleRelease, the same
# repository mirrors), in a copy of the project, so code that does not compile is fixed before the user packages.
#
# Usage:  scripts/android-native-check.sh <project-dir>
# Env:    NATIVE_TASK=assembleDebug  build another task (screenshots.yml builds a debug APK for the emulator)
#         APK_OUT=<file>             copy the built APK there (the first one under */build/outputs/apk/)
# Exit:   0  passed, or not a native Android project, or the toolchain / network failed (a warning: the factory's
#            own trouble must never fail the user's app)
#         1  the project does not build; the errors are on stdout
#
# Why: 2026-12-14 a native Kotlin launcher (一键复刻 of HyperCar) was written without being compiled once
# (Icons.Filled.Backspace without material-icons-extended, ArrowBack not imported): the pack failed.
#
# The copy and Gradle's caches are kept (TMPDIR) for the next round: incremental builds take well under a minute.
# One check at a time (flock): a dev session warms it in the background.
# timeout --foreground: the build stays in this script's process group, so a caller that gives up (session.py kills the
# group) stops the build too. Without it the build went on alone and kept the lock: the next check could only wait.
set -uo pipefail

dir="${1:?usage: android-native-check.sh <project-dir>}"
dir="$(cd "$dir" && pwd)"
task="${NATIVE_TASK:-assembleRelease}"
[[ "$task" =~ ^[A-Za-z0-9:_-]+$ ]] || { echo "android-native-check: bad task"; exit 1; }
if [ -f "$dir/src-tauri/tauri.conf.json" ] || [ ! -f "$dir/gradlew" ] || { [ ! -f "$dir/settings.gradle" ] && [ ! -f "$dir/settings.gradle.kts" ]; }; then
  echo "android-native-check: not a native Android project, nothing to check"; exit 0
fi

warn() { echo "::warning::android-native-check: $*, check skipped"; exit 0; }

cache="${TMPDIR:-/tmp}/p2a-native-check"
mkdir -p "$cache"
exec 9>"$cache/lock"
flock 9 2>/dev/null || true  # macOS has no flock: run unlocked

# --- toolchain: JDK 17 (as the pack), Android SDK with platforms 35 / 36 and build-tools 35, NDK 27
if [ -n "${JAVA_HOME_17_X64:-}" ] && [ -d "$JAVA_HOME_17_X64" ]; then
  export JAVA_HOME="$JAVA_HOME_17_X64" PATH="$JAVA_HOME_17_X64/bin:$PATH"
fi
command -v java >/dev/null 2>&1 || warn "no Java"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
[ -n "$sdk" ] || for d in /usr/local/lib/android/sdk "$HOME/Library/Android/sdk" "$HOME/Android/Sdk"; do [ -d "$d" ] && { sdk="$d"; break; }; done
[ -n "$sdk" ] && [ -d "$sdk" ] || warn "no Android SDK"
export ANDROID_HOME="$sdk" ANDROID_SDK_ROOT="$sdk"
need=()
for p in platforms/android-35 platforms/android-36 build-tools/35.0.0; do [ -d "$sdk/$p" ] || need+=("${p/\//;}"); done
if [ ${#need[@]} -gt 0 ]; then
  sdkm="$sdk/cmdline-tools/latest/bin/sdkmanager"; [ -x "$sdkm" ] || sdkm=$(command -v sdkmanager || true)
  if [ -n "$sdkm" ]; then
    yes | "$sdkm" --sdk_root="$sdk" --licenses >/dev/null 2>&1 || true
    "$sdkm" --sdk_root="$sdk" --install "${need[@]}" >/dev/null 2>&1 || true
  fi
fi
if [ -z "${NDK_HOME:-}" ] || [ ! -d "${NDK_HOME:-}" ]; then
  NDK_HOME=""
  [ -d "$sdk/ndk/27.2.12479018" ] && NDK_HOME="$sdk/ndk/27.2.12479018"
  [ -n "$NDK_HOME" ] || NDK_HOME="${ANDROID_NDK_LATEST_HOME:-}"
  [ -n "$NDK_HOME" ] && [ -d "$NDK_HOME" ] || NDK_HOME=$(ls -d "$sdk"/ndk/* 2>/dev/null | sort -V | tail -1)
fi
export NDK_HOME ANDROID_NDK_HOME="$NDK_HOME" ANDROID_NDK_ROOT="$NDK_HOME"

# --- the copy: the user's source is never touched (no build/, .gradle/ or .cxx/ in the zip). Build output of the
# last round stays in the copy (rsync keeps excluded paths) for an incremental build.
proj="$cache/proj"
mkdir -p "$proj"
rsync -a --delete --exclude build/ --exclude .gradle/ --exclude .cxx/ --exclude target/ --exclude local.properties \
  "$dir/" "$proj/" || warn "copy failed"
chmod +x "$proj/gradlew"

# --- the same repository mirrors as the pack (build-app.yml "Gradle mirror init script", native variant: settings
# level only, a project may forbid project repositories) and compileSdk >= 36 for library modules.
cat > "$cache/mirror.gradle" <<'GRADLE'
def mirror = 'https://maven-central.storage-download.googleapis.com/maven2/'
beforeSettings { s ->
  s.pluginManagement.repositories { maven { url mirror }; gradlePluginPortal(); google() }
}
def jitpack = 'https://jitpack.io'
settingsEvaluated { s ->
  s.dependencyResolutionManagement.repositories {
    maven { url mirror }
    maven { url jitpack; content { includeGroupByRegex 'com\\.github\\..*' } }
  }
}
GRADLE
cat > "$cache/compile-sdk.gradle" <<'GRADLE'
allprojects { p ->
  p.afterEvaluate {
    if (!p.plugins.hasPlugin('com.android.library')) return
    def a = p.extensions.findByName('android')
    if (a != null && (a.compileSdk == null || a.compileSdk < 36)) a.compileSdk = 36
  }
}
GRADLE
init_args=()
for s in mirror compile-sdk; do [ -f "$HOME/.gradle/init.d/$s.gradle" ] || init_args+=(--init-script "$cache/$s.gradle"); done

net_re='\b(429|50[234])\b|Could not (GET|HEAD|resolve|download)|Read timed out|Connection reset|connect timed out|Could not install Gradle distribution|UnknownHostException'

cd "$proj" || warn "no copy"
proj="$(pwd -P)"  # macOS: TMPDIR is /var/..., the compiler prints /private/var/...
out=""; rc=0
# Anything the build needs before Gradle (a Rust core for jniLibs): the project's own script, as in the pack.
if [ -f p2a-android-prebuild.sh ]; then
  if find . -name Cargo.toml -not -path '*/target/*' | grep -q .; then
    command -v rustup >/dev/null 2>&1 && rustup target add aarch64-linux-android >/dev/null 2>&1 || true
    command -v cargo-ndk >/dev/null 2>&1 || cargo install cargo-ndk --locked >/dev/null 2>&1 || true
  fi
  out=$(timeout --foreground 1500 bash p2a-android-prebuild.sh 2>&1); rc=$?
  if [ $rc -ne 0 ]; then
    if printf '%s\n' "$out" | grep -qE "$net_re"; then printf '%s\n' "$out" | tail -n 20; warn "prebuild failed (network)"; fi
    echo "GATE FAILED: p2a-android-prebuild.sh fails (exit $rc); the APK pack runs it first and would fail the same way."
    printf '%s\n' "$out" | tail -n 60 | sed "s#$proj/##g"
    exit 1
  fi
fi

for i in 1 2 3; do
  # Kotlin in Gradle's own JVM: a separate Kotlin daemon ran out of memory next to the session's other builds.
  out=$(timeout --foreground 1800 ./gradlew --console=plain -Dorg.gradle.jvmargs=-Xmx3g -Pkotlin.compiler.execution.strategy=in-process \
    -Pkotlin.jvm.target.validation.mode=warning "${init_args[@]}" "$task" 2>&1); rc=$?
  [ $rc -eq 0 ] && break
  [ $rc -eq 124 ] && warn "gradle timed out"
  # A compile error fails the same way again: only network trouble is retried.
  printf '%s\n' "$out" | grep -qE '^e: |error:|AAPT|Manifest merger failed|Unresolved reference|Missing classes' && break
  printf '%s\n' "$out" | grep -qE "$net_re" || break
  [ $i -lt 3 ] && sleep $((i * 20))
done

if [ $rc -eq 0 ]; then
  if [ -n "${APK_OUT:-}" ]; then
    apk=$(find . -path '*/build/outputs/apk/*' -name '*.apk' -not -name '*unaligned*' | sort | head -1)
    [ -n "$apk" ] && cp "$apk" "$APK_OUT" && echo "android-native-check: APK $apk"
  fi
  echo "android-native-check: passed ($task)"
  exit 0
fi

# Errors in the app's own code (Kotlin / Java / resources / manifest / R8 / a dependency that does not exist) fail;
# the network, or a tool missing on this machine, only warns.
code_re='^e: |\.(kt|java):[0-9]+(:[0-9]+)?: error|error: |AAPT|Manifest merger failed|Unresolved reference|Missing classes|Could not find [A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+:|Plugin \[id:|Script compilation error|Build file .* line: '
if ! printf '%s\n' "$out" | grep -qE "$code_re" && printf '%s\n' "$out" | grep -qE "$net_re|SDK location not found|NDK is not installed|No version of NDK matched"; then
  printf '%s\n' "$out" | tail -n 30
  warn "gradle failed outside the app's own code"
fi
echo "GATE FAILED: the native Android project does not build (./gradlew $task, what the APK pack runs)."
echo "Fix every error below: every name used must be defined or imported, every library (e.g. material-icons-extended"
echo "for icons beyond the core set) must be declared in build.gradle, every method must exist in the declared version."
printf '%s\n' "$out" | grep -vE '^\s*$|^> Task |^w: |^Download|^Unable to strip' | sed "s#file://##g; s#$proj/##g" | \
  grep -E -A3 "$code_re|FAILURE|What went wrong|^\* " | head -n 120
exit 1
