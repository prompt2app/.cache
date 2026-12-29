#!/usr/bin/env bash
# Compiled dependencies of this app from its last 打包 (kept 7 days, one file per app and platform): a pack after a
# 修改 then compiles only the app's own code. Without them, or with another Rust version, everything is compiled as
# before; a failure here is never a packaging error.
#
#   app-deps.sh restore <windows|macos>    before the build (and before the shared seed, which steps aside)
#   app-deps.sh save    <windows|macos>    after the installer was handed over; only when dependencies were compiled
#
# Only the third-party part of target/ is kept: no code, binary or bundle of the app (app-deps.py strip).
set -euo pipefail
cmd=${1:?restore or save}; platform=${2:?platform}
py=$(command -v python3 || command -v python)
src=app/src-tauri
[[ -d app && ! -L app && -d $src && ! -L $src ]] || exit 0
work=$(mktemp -d "$RUNNER_TEMP/app-deps.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
start=$SECONDS

if [[ $cmd == restore ]]; then
  [[ ! -e $src/target && ! -L $src/target ]] || exit 0
  code=0; "$py" scripts/app-deps.py get "$platform" "$work/deps.tar.zst" || code=$?
  if [[ $code == 3 ]]; then echo "no dependencies kept for this app"; exit 0; fi
  [[ $code == 0 ]] || exit 0
  mkdir "$work/x"
  (cd "$work/x"; zstd -dc ../deps.tar.zst | tar -xf -)
  if ! rustc -Vv | cmp -s - "$work/x/target/app-rustc"; then echo "kept dependencies are from another Rust version"; exit 0; fi
  mv "$work/x/target" "$src/target"
  echo "app dependencies restored in $((SECONDS - start))s"
  exit 0
fi

[[ -d $src/target && ! -L $src/target && -f pack.log ]] || exit 0
built=$("$py" scripts/app-deps.py built pack.log)
if (( built < 10 )); then echo "$built dependencies compiled: nothing new to keep"; exit 0; fi
"$py" scripts/app-deps.py strip "$src" pack.log
rustc -Vv > "$src/target/app-rustc"
(
  cd "$src"
  list=(target/app-rustc)
  for f in target/.rustc_info.json target/CACHEDIR.TAG; do [[ -f $f ]] && list+=("$f"); done
  for d in target/release target/*/release; do
    for p in deps build .fingerprint; do [[ -d $d/$p ]] && list+=("$d/$p"); done
  done
  tar -cf - "${list[@]}" | zstd -q -T0 -1 -o "$work/deps.tar.zst"
)
size=$(($(wc -c < "$work/deps.tar.zst") / 1048576))
if (( size > 900 )); then echo "$size MB of dependencies: too much to keep"; exit 0; fi
packed=$((SECONDS - start))
"$py" scripts/app-deps.py put "$platform" "$work/deps.tar.zst" && echo "app dependencies kept: $size MB, packed in ${packed}s, sent in $((SECONDS - start - packed))s"
