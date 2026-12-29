#!/usr/bin/env bash
# A native Android project may carry its Windows / Mac version as a Tauri project in desktop/ (agent/CLAUDE.md "Desktop
# version of a native Android project"). The Windows and Mac packs build only that part: it takes the place of the app
# folder, with the app's own app.json. Any other project is left as it is.
set -euo pipefail
app=${1:?usage: desktop-part.sh <app dir>}
[ -f "$app/desktop/src-tauri/tauri.conf.json" ] && [ ! -f "$app/src-tauri/tauri.conf.json" ] && [ -f "$app/gradlew" ] || exit 0
whole="$app-whole"
rm -rf -- "$whole"
mv -- "$app" "$whole"
mv -- "$whole/desktop" "$app"
[ -f "$app/app.json" ] || cp -- "$whole/app.json" "$app/app.json"
rm -rf -- "$whole"
echo "desktop/ of a native Android project: building that part"
