# Sourced from the app directory. Never rewrite the delivered project.
if "$(command -v python3 || command -v python)" -I "$(dirname "${BASH_SOURCE[0]}")/release-match.py" profile >/dev/null; then
  export CARGO_PROFILE_RELEASE_LTO=thin
  export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
  export CARGO_PROFILE_RELEASE_OPT_LEVEL=2
  echo 'Desktop release: thin LTO, 16 codegen units, opt-level 2'
fi
