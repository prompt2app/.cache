#!/usr/bin/env bash
# Run from the checkout before installing packages or running any project code.
# Rotate the ID, inner SHA and toolchain together after reviewing a successful
# mac-deps run. Never select a cache by name or accept a digest from the app.
set -euo pipefail
[[ -d app && ! -L app && -d app/src-tauri && ! -L app/src-tauri ]] || exit 0
[[ $(uname -m) == arm64 && $(rustc -V) == 'rustc 1.100.1 (20ddd0171 2026-11-25)' ]] || exit 0
[[ $(date -u +%Y%m%d) < 20270120 ]] || exit 0
if ! target=$(cd app && python3 -I ../scripts/release-match.py macos); then
  echo 'mac dependencies: custom profile, system version or incompatible dependencies; skipping'
  exit 0
fi
# Keep IDs and digests in the checkout, never build a URL from app metadata.
case "$target" in
  10.13) # Template run 50718341175
    id=17402927948
    sha=e7b0353e252726d443fd77d2185ceababdc1fa7411a514ba3e7c7f66c292386d ;;
  12.3) # Store plugin template run 50748831109
    id=17416140837
    sha=284a082f5c6fc8aea6e3671e8268dc3d65cd44e4ba5c7a1f74897cf840420141 ;;
  *) exit 0 ;;
esac
cd app
bash ../scripts/restore-mac.sh "$id" "$sha"
