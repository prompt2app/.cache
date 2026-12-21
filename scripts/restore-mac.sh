#!/usr/bin/env bash
# The ID and inner digest must come from trusted workflow code, never from an app.
set -euo pipefail
id=${1:?artifact id}
sha=${2:?archive digest}
[[ $id =~ ^[0-9]+$ && $sha =~ ^[0-9a-f]{64}$ ]] || exit 1
[[ -d src-tauri && ! -L src-tauri && ! -e src-tauri/target && ! -L src-tauri/target ]] || exit 1
work=$(mktemp -d "$RUNNER_TEMP/seed.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
curl --silent --show-error --fail --location --proto '=https' --max-time 45 \
  -H "Authorization: Bearer $GH_TOKEN" \
  "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/artifacts/$id/zip" -o "$work/artifact.zip"
unzip -p "$work/artifact.zip" deps.tar.zst > "$work/deps.tar.zst"
[[ $(shasum -a 256 "$work/deps.tar.zst" | cut -d' ' -f1) == "$sha" ]] || { echo 'Dependency digest mismatch' >&2; exit 1; }
zstd -dc "$work/deps.tar.zst" | tar -xf - -C "$work"
rustc -Vv | cmp -s - "$work/target/seed-rustc"
mv "$work/target" src-tauri/target
echo 'mac dependencies restored'
