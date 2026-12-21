"""Read only build metadata. Run with python -I from the unpacked app, before Cargo."""
import json
import os
from pathlib import Path
import sys
import tomllib

SRC = Path('src-tauri')
TEMPLATE = Path(__file__).resolve().parents[1] / 'templates/tauri-app/src-tauri'
DEFAULT = {'codegen-units': 1, 'lto': True, 'opt-level': 3, 'panic': 'abort', 'strip': True}


def read(path, limit=500_000):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('unsupported metadata')
    return path.read_text(encoding='utf-8')


def default_profile():
    if SRC.is_symlink() or any(k.startswith('CARGO_PROFILE_RELEASE_') for k in os.environ):
        return False
    for root in (Path('.'), SRC):
        if any((root / name).exists() for name in ('.cargo/config', '.cargo/config.toml')):
            return False
    release = tomllib.loads(read(SRC / 'Cargo.toml')).get('profile', {}).get('release')
    # Python considers True equal to 1; Cargo does not.
    return release == DEFAULT and all(type(release[k]) is type(v) for k, v in DEFAULT.items())


def core(root, names):
    packages = tomllib.loads(read(root / 'Cargo.lock', 1_000_000))['package']
    return {k: [(p['version'], p.get('source'), p.get('checksum')) for p in packages if p['name'] == k]
            for k in names}


def select(mode):
    if not default_profile():
        return None
    if mode == 'profile':
        return mode
    if mode not in ('windows', 'android', 'macos'):
        return None
    for root in (Path('.'), SRC):
        for name in ('rust-toolchain', 'rust-toolchain.toml', '.cargo', 'target'):
            path = root / name
            if path.exists() or path.is_symlink():
                return None
    names = ['tauri', 'tauri-build', 'tauri-utils', 'tauri-runtime', 'serde', 'serde_json']
    if mode != 'android':
        names.extend(['tauri-runtime-wry', 'wry', 'tao'])
    # Extra plugins and local crates are normal. Cargo checks features and
    # transitive fingerprints on the runner, never reuse an app binary.
    expected = core(TEMPLATE, names)
    if not all(expected.values()) or core(SRC, names) != expected:
        return None
    if mode != 'macos':
        return mode
    if any((SRC / f).exists() for f in ('tauri.macos.conf.json', 'tauri.macos.conf.json5', 'Tauri.macos.toml')):
        return None
    config = json.loads(read(SRC / 'tauri.conf.json'))
    target = config.get('bundle', {}).get('macOS', {}).get('minimumSystemVersion', '10.13')
    return target if target in ('10.13', '12.3') else None


if __name__ == '__main__':
    try:
        selected = select(sys.argv[1])
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        selected = None
    if not selected:
        sys.exit(1)
    print(selected)
