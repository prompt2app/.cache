#!/usr/bin/env bash
# Run from the checkout before installing packages or running any project code.
# Rotate the ID, inner SHA and toolchain together after reviewing a successful
# mac-deps run. Never select a cache by name or accept a digest from the app.
set -euo pipefail
[[ -d app && ! -L app && -d app/src-tauri && ! -L app/src-tauri ]] || exit 0
[[ $(uname -m) == arm64 && $(rustc -V) == 'rustc 1.100.1 (20ddd0171 2026-11-25)' ]] || exit 0
[[ $(date -u +%Y%m%d) < 20270120 ]] || exit 0
if ! python3 -I - <<'PY'
from pathlib import Path
import json, tomllib

def dependencies(root):
    file = root / 'src-tauri/Cargo.lock'
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 500000:
        raise SystemExit(1)
    packages = tomllib.loads(file.read_text())['package']
    local, = [p for p in packages if 'source' not in p]
    return local['dependencies'], [p for p in packages if 'source' in p]

app = Path('app')
config = app / 'src-tauri/tauri.conf.json'
if config.is_symlink() or not config.is_file() or config.stat().st_size > 500000:
    raise SystemExit(1)
if json.loads(config.read_text()).get('bundle', {}).get('macOS', {}).get('minimumSystemVersion', '10.13') != '10.13':
    raise SystemExit(1)
for root in (app, app / 'src-tauri'):
    if any((root / name).exists() for name in ('rust-toolchain', 'rust-toolchain.toml', '.cargo', 'target')):
        raise SystemExit(1)
raise SystemExit(dependencies(app) != dependencies(Path('templates/tauri-app')))
PY
then
  echo 'mac dependencies: non-template build, skipping'
  exit 0
fi
cd app
source ../scripts/desktop-release.sh
[[ ${CARGO_PROFILE_RELEASE_LTO:-} == thin ]] || exit 0
# Run 50718341175, template-only seed, 2026-12-21.
bash ../scripts/restore-mac.sh 17402927948 e7b0353e252726d443fd77d2185ceababdc1fa7411a514ba3e7c7f66c292386d
