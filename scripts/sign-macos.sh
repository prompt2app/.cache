#!/usr/bin/env bash
# The fixed certificate for Mac apps (build-app.yml: the macOS build jobs and sign-macos).
#
#   sign-macos.sh pack <dmg> <app.tgz>      macOS: takes the ad-hoc signed app out of the dmg
#   sign-macos.sh sign <app.tgz> <out.tgz>  Linux: signs it; env MAC_CERT_B64 (a .p12, base64), MAC_CERT_PASSWORD
#   sign-macos.sh swap <dmg> <out.tgz>      macOS: puts the signed app into the dmg (untouched when anything is wrong)
#
# macOS remembers a permission (screen recording, microphone, accessibility ...) together with who signed the app. Ad
# hoc, "who" is the hash of that very build: after every update the switch in System Settings still looks on and the app
# is refused (P2APP-7). With one certificate it is "this identifier, this certificate", the same for every version. The
# certificate is self-signed: the warning at the first start stays as it was.
#
# The build jobs run AI-written code and must never see the certificate, so `sign` has its own job, as sign-android has.
# On Linux: a second Mac next to the build can take the only free one, and then the app is not built at all.
set -euo pipefail
cmd=$1; in=$2; out=$3
tmp=$(mktemp -d); mnt="$tmp/mnt"; mkdir "$mnt" "$tmp/x"
finish() { if [ "$cmd" != sign ]; then hdiutil detach "$mnt" -force >/dev/null 2>&1 || true; fi; rm -rf "$tmp"; }
trap finish EXIT
the_app() { local a; a=$(find "$1" -maxdepth 1 -name '*.app' -type d); [ -n "$a" ] && [ "$(printf '%s\n' "$a" | wc -l)" -eq 1 ] || { echo "not exactly one app in $1" >&2; return 1; }; printf '%s' "$a"; }

case "$cmd" in
pack)
  hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$in" >/dev/null
  app=$(the_app "$mnt")
  if codesign -dvv "$app" 2>&1 | grep -q '^Authority='; then echo "signed with the project's own certificate: keeping it"; exit 1; fi
  COPYFILE_DISABLE=1 tar -C "$mnt" --no-xattrs -czf "$out" "$(basename "$app")"
  ;;
sign)
  # https://github.com/indygreg/apple-platform-rs, pinned
  v=0.29.0; n="apple-codesign-$v-x86_64-unknown-linux-musl"
  curl -fsSL --retry 3 -o "$tmp/r.tgz" "https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign%2F$v/$n.tar.gz"
  echo "dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002  $tmp/r.tgz" | sha256sum -c - >/dev/null
  tar -C "$tmp" -xzf "$tmp/r.tgz"
  tar -C "$tmp/x" -xzf "$in"
  app=$(the_app "$tmp/x")
  ( umask 077; printf '%s' "$MAC_CERT_B64" | base64 -d > "$tmp/c.p12"; printf '%s' "$MAC_CERT_PASSWORD" > "$tmp/c.pw" )
  # Keeps each binary's identifier, entitlements and hardened runtime; signs everything inside the bundle.
  "$tmp/$n/rcodesign" sign --p12-file "$tmp/c.p12" --p12-password-file "$tmp/c.pw" --timestamp-url none "$app"
  tar -C "$tmp/x" -czf "$out" "$(basename "$app")"
  ;;
swap)
  tar -C "$tmp/x" -xzf "$out"
  new=$(the_app "$tmp/x")
  codesign --verify --deep --strict "$new"
  req=$(codesign -d -r- "$new" 2>&1 | sed -nE 's/^(# )?designated => //p')
  case "$req" in *'certificate root = H"'*|*'certificate leaf = H"'*) ;; *) echo "not tied to the certificate: $req"; exit 1 ;; esac
  hdiutil convert "$in" -format UDRW -o "$tmp/rw.dmg" >/dev/null
  hdiutil resize -size "$(( $(stat -f %z "$tmp/rw.dmg") / 1048576 + $(du -sm "$new" | cut -f1) + 40 ))m" "$tmp/rw.dmg" >/dev/null
  hdiutil attach -nobrowse -noautoopen -owners off -mountpoint "$mnt" "$tmp/rw.dmg" >/dev/null
  app=$(the_app "$mnt")
  [ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" = "$(plutil -extract CFBundleIdentifier raw "$new/Contents/Info.plist")" ]
  # The same name: the window layout of the dmg places its icons by name.
  rm -rf "$app"; ditto "$new" "$app"
  codesign --verify --deep --strict "$app"
  hdiutil detach "$mnt" >/dev/null || { sleep 3; hdiutil detach "$mnt" -force >/dev/null; }
  hdiutil convert "$tmp/rw.dmg" -format UDZO -imagekey zlib-level=9 -o "$tmp/new.dmg" >/dev/null
  mv "$tmp/new.dmg" "$in"
  echo "macOS will know this app as: $req"
  ;;
*) echo "usage: sign-macos.sh pack|sign|swap <in> <out>" >&2; exit 2 ;;
esac
