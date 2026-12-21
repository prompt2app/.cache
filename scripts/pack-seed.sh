#!/usr/bin/env bash
# Called from the checkout before any project code. Only the reviewed template
# run 50722801734 can supply data. A miss is not a packaging error.
set -euo pipefail
kind=${1:?platform}
[[ $(date -u +%Y%m%d) < 20270120 && -d app && ! -L app ]] || exit 0
case $kind in
  windows) id=17405646503; digest=c85b3d0bf9af8c1649151793628b21dfc939ecb22d67bed947caab1d652ddc5d ;;
  android) id=17405328197; digest=213471ba72d4480b87bf90fe39b27ee81eb8626219322e60a6ffc442fc6c8f18 ;;
  native) id=17405302085; digest=604af562880ac689dba577dbb92168c604c7398482ee00182d088a8893546c87 ;;
  *) exit 1 ;;
esac
if [[ $kind == native ]]; then
  cmp -s app/gradle/wrapper/gradle-wrapper.properties templates/android-native/gradle/wrapper/gradle-wrapper.properties || exit 0
  cmp -s app/gradle/wrapper/gradle-wrapper.jar templates/android-native/gradle/wrapper/gradle-wrapper.jar || exit 0
  grep -q 'com.android.application.*8\.5\.2' app/build.gradle.kts || exit 0
else
  [[ $(rustc -V) == 'rustc 1.100.1 (20ddd0171 2026-11-25)' ]] || exit 0
  [[ -d app/src-tauri && ! -L app/src-tauri && ! -e app/src-tauri/target && ! -L app/src-tauri/target ]] || exit 0
  for dir in app app/src-tauri; do
    [[ ! -e $dir/rust-toolchain && ! -e $dir/rust-toolchain.toml && ! -e $dir/.cargo ]] || exit 0
  done
  (cd app; source ../scripts/desktop-release.sh; [[ ${CARGO_PROFILE_RELEASE_LTO:-} == thin ]]) || exit 0
  python -I - "$kind" <<'PY' || exit 0
from pathlib import Path
import sys, tomllib

def crates(root):
    p = Path(root) / 'src-tauri/Cargo.lock'
    if not p.is_file() or p.is_symlink() or p.stat().st_size > 1000000:
        raise SystemExit(1)
    return {c['name']:c['version'] for c in tomllib.loads(p.read_text())['package'] if 'source' in c}
app, seed = crates('app'), crates('templates/tauri-app')
keys = ['tauri', 'tauri-build', 'tauri-utils', 'tauri-runtime', 'serde', 'serde_json']
if sys.argv[1] == 'windows':
    keys += ['tauri-runtime-wry', 'wry', 'tao']
raise SystemExit(any(app.get(k) != seed[k] for k in keys))
PY
fi
if [[ $kind != windows ]]; then
  [[ ! -e ~/.gradle/caches && ! -e ~/.gradle/wrapper ]] || exit 0
fi
work=$(mktemp -d "$RUNNER_TEMP/pack-seed.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
curl -fsSL --proto '=https' --max-time 60 -H "Authorization: Bearer $GH_TOKEN" \
  "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/artifacts/$id/zip" -o "$work/archive.zip"
unset GH_TOKEN
python -I - "$work" "$digest" <<'PY' || exit 1
from pathlib import Path
import hashlib, sys, zipfile
root = Path(sys.argv[1])
sha = hashlib.sha256()
with zipfile.ZipFile(root/'archive.zip') as z, z.open('deps.tar.zst') as src, (root/'deps.tar.zst').open('wb') as dest:
    while chunk := src.read(1024 * 1024):
        sha.update(chunk)
        dest.write(chunk)
if sha.hexdigest() != sys.argv[2]:
    raise SystemExit('Dependency digest mismatch')
PY
(cd "$work"; zstd -dc deps.tar.zst | tar -xf -)
seed=$work/seed
if [[ $kind != native ]]; then rustc -Vv | cmp -s - "$seed/target/seed-rustc"; fi
if [[ $kind != windows ]]; then
  mkdir -p ~/.gradle
  mv "$seed/gradle/"{wrapper,caches} ~/.gradle/
fi
if [[ $kind != native ]]; then mv "$seed/target" app/src-tauri/target; fi
echo "verified dependencies restored: $kind"
