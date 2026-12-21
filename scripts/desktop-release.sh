# Sourced from the desktop packaging steps only. Keep custom profiles and
# explicit Cargo settings intact; never rewrite the delivered source.
manifest=src-tauri/Cargo.toml
if [[ -f $manifest && ! -e .cargo/config && ! -e .cargo/config.toml &&
      ! -e src-tauri/.cargo/config && ! -e src-tauri/.cargo/config.toml &&
      -z ${CARGO_PROFILE_RELEASE_LTO+x}${CARGO_PROFILE_RELEASE_CODEGEN_UNITS+x}${CARGO_PROFILE_RELEASE_OPT_LEVEL+x} ]] &&
   [[ $(tr -d '\r' < "$manifest" | sed -n '/^\[profile\.release\]$/,$p') == '[profile.release]
codegen-units = 1
lto = true
opt-level = 3
panic = "abort"
strip = true' ]]; then
  export CARGO_PROFILE_RELEASE_LTO=thin
  export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
  export CARGO_PROFILE_RELEASE_OPT_LEVEL=2
  echo 'Desktop release: thin LTO, 16 codegen units, opt-level 2'
fi
