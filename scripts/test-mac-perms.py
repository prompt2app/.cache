import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent
TEMPLATE = SCRIPTS.parent / 'templates/tauri-app'
MIC, CAM = 'com.apple.security.device.audio-input', 'com.apple.security.device.camera'


class MacPerms(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / 'app'
        shutil.copytree(TEMPLATE, self.app)
        self.tauri = self.app / 'src-tauri'

    def run_it(self):
        return subprocess.check_output([sys.executable, '-I', str(SCRIPTS / 'mac-perms.py'), str(self.app)], text=True)

    def plist(self, name):
        p = self.tauri / name
        return plistlib.loads(p.read_bytes()) if p.exists() else {}

    def add(self, name, text):
        with open(self.app / name, 'a', encoding='utf-8') as f:
            f.write('\n' + text + '\n')

    def test_template_is_left_alone(self):
        before = (self.tauri / 'tauri.conf.json').read_bytes()
        self.run_it()
        self.assertEqual(before, (self.tauri / 'tauri.conf.json').read_bytes())
        self.assertFalse((self.tauri / 'Entitlements.plist').exists())

    def test_cpal(self):
        self.add('src-tauri/Cargo.toml', 'cpal = "0.18"')
        self.run_it()
        self.assertEqual(self.plist('Entitlements.plist'), {MIC: True})
        self.assertIn('NSMicrophoneUsageDescription', self.plist('Info.plist'))
        conf = json.loads((self.tauri / 'tauri.conf.json').read_text())
        self.assertEqual(conf['bundle']['macOS']['entitlements'], 'Entitlements.plist')
        self.assertIn('nothing', self.run_it())

    def test_comment_is_not_use(self):
        self.add('src-tauri/Cargo.toml', '# cpal would record sound')
        self.add('src/main.ts', '// navigator.geolocation is not used\n/* CLLocationManager */')
        self.run_it()
        self.assertFalse((self.tauri / 'Entitlements.plist').exists())

    def test_get_user_media(self):
        self.add('src/main.ts', 'navigator.mediaDevices.getUserMedia({ audio: true, video: false });')
        self.run_it()
        self.assertEqual(set(self.plist('Entitlements.plist')), {MIC})

    def test_constraints_in_a_variable(self):
        self.add('src/main.ts', 'const c = { video: { width: 640 } };\nnavigator.mediaDevices.getUserMedia(c);')
        self.run_it()
        self.assertEqual(set(self.plist('Entitlements.plist')), {CAM})

    def test_declared_values_stay(self):
        self.add('src-tauri/Cargo.toml', 'cpal = "0.18"')
        conf = json.loads((self.tauri / 'tauri.conf.json').read_text())
        conf['bundle']['macOS'] = {'entitlements': 'my.entitlements'}
        (self.tauri / 'tauri.conf.json').write_text(json.dumps(conf))
        (self.tauri / 'my.entitlements').write_bytes(plistlib.dumps({'com.apple.security.network.client': True}))
        (self.tauri / 'Info.plist').write_bytes(plistlib.dumps({'NSMicrophoneUsageDescription': '录会议'}))
        self.run_it()
        self.assertEqual(self.plist('my.entitlements'), {'com.apple.security.network.client': True, MIC: True})
        self.assertEqual(self.plist('Info.plist')['NSMicrophoneUsageDescription'], '录会议')


if __name__ == '__main__':
    unittest.main()
