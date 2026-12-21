import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent
TEMPLATE = SCRIPTS.parent / 'templates/tauri-app/src-tauri'


class ReleaseMatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / 'app'
        self.src = self.app / 'src-tauri'
        self.src.mkdir(parents=True)
        for name in ('Cargo.toml', 'Cargo.lock', 'tauri.conf.json'):
            shutil.copyfile(TEMPLATE / name, self.src / name)
        self.manifest = self.src / 'Cargo.toml'
        self.stock = self.manifest.read_text()

    def profile(self, **extra):
        out = subprocess.check_output(['bash', '-eu', '-c',
            'source "$1"; printf "%s" "${CARGO_PROFILE_RELEASE_LTO:-off}"', 'test',
            str(SCRIPTS / 'desktop-release.sh')], cwd=self.app,
            env={'PATH': os.environ['PATH'], **extra}, text=True)
        return out.splitlines()[-1]

    def match(self, platform):
        return subprocess.run(['python3', '-I', SCRIPTS / 'release-match.py', platform],
                              cwd=self.app, capture_output=True, text=True).stdout.strip()

    def test_extra_section(self):
        self.manifest.write_text(self.stock.replace('lto = true', 'lto=true # default') +
                                 '\n[target.\'cfg(windows)\'.dependencies]\nhelper = { path = "../helper" }\n', newline='\r\n')
        self.assertEqual(self.profile(), 'thin')
        for platform in ['windows', 'android', 'macos']:
            self.assertEqual(self.match(platform), '10.13' if platform == 'macos' else platform)

    def test_custom_and_invalid(self):
        self.assertEqual(self.profile(CARGO_PROFILE_RELEASE_LTO='fat'), 'fat')
        for suffix in ['\n[profile.release.package.foo]\nopt-level=1', '\n[broken', '\ndebug=true']:
            self.manifest.write_text(self.stock + suffix)
            self.assertEqual(self.profile(), 'off')
        self.manifest.write_text(self.stock.replace('lto = true', 'lto = 1'))
        self.assertEqual(self.profile(), 'off')
        self.manifest.write_text(self.stock)
        (self.app / '.cargo').mkdir()
        (self.app / '.cargo/config.toml').write_text('[profile.release]\nlto=false')
        self.assertEqual(self.profile(), 'off')

    def test_local_module_and_target(self):
        lock = self.src / 'Cargo.lock'
        lock.write_text(lock.read_text() + '\n[[package]]\nname="helper"\nversion="0.1.0"\n')
        for ver in ['10.13', '12.3', '14.0']:
            (self.src / 'tauri.conf.json').write_text(json.dumps({'bundle': {'macOS': {'minimumSystemVersion': ver}}}))
            self.assertEqual(self.match('macos'), ver if ver != '14.0' else '')
        (self.src / 'tauri.conf.json').write_text('{}')
        lock.write_text(lock.read_text().replace('name = "tauri"', 'name = "different"'))
        for platform in ['windows', 'android', 'macos']:
            self.assertEqual(self.match(platform), '')


if __name__ == '__main__':
    unittest.main()
