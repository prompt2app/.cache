import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPTS = Path(__file__).resolve().parent
TEMPLATES = SCRIPTS.parent / 'templates'
JOB = '00000000-0000-4000-8000-000000000001'
HOSTS = 'https://prompt2app.cn https://prompt2app.dev'


def load(name):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Base(unittest.TestCase):
    template = 'tauri-app'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name).resolve() / 'app'
        shutil.copytree(TEMPLATES / self.template, self.app)

    def run_it(self, platform='windows', **env):
        return subprocess.check_output([sys.executable, '-I', str(SCRIPTS / 'app-update.py'), str(self.app), JOB, platform],
                                       text=True, env={**os.environ, **env})

    def files(self):
        return {p: p.read_bytes() for p in self.app.rglob('*') if p.is_file()}


class Tauri(Base):
    def conf(self, name='tauri.conf.json'):
        return json.loads((self.app / 'src-tauri' / name).read_text())

    def edit(self, change, name='tauri.conf.json'):
        c = self.conf(name) if (self.app / 'src-tauri' / name).exists() else {}
        change(c)
        (self.app / 'src-tauri' / name).write_text(json.dumps(c))

    def untouched(self, **kw):
        before = self.files()
        self.assertIn('not added', self.run_it(**kw))
        self.assertEqual(before, self.files())

    def test_template(self):
        self.assertIn('added for windows', self.run_it())
        c = self.conf()
        self.assertTrue(c['build']['beforeBuildCommand'].startswith('pnpm build && node /'))
        self.assertIn(f"connect-src 'self' ipc: http://ipc.localhost {HOSTS}", c['app']['security']['csp'])
        self.assertIn(JOB, (self.app / 'src-tauri/p2a-update/update.js').read_text())
        self.assertNotIn('__P2A', (self.app / 'src-tauri/p2a-update/update.js').read_text())
        self.assertEqual(self.conf('capabilities/p2a-update.json')['permissions'], ['opener:default'])

    def test_inject(self):
        self.run_it('macos')
        dist = self.app / 'dist'
        dist.mkdir()
        page = dist / 'index.html'
        page.write_text('<html><head><meta http-equiv="Content-Security-Policy" content="default-src \'self\'"></head><body></body></html>')
        cmd = ['node', str(self.app / 'src-tauri/p2a-update/inject.mjs')]
        for _ in range(2):  # a retried build does not add it twice
            subprocess.check_call(cmd, stdout=subprocess.DEVNULL)
        html = page.read_text()
        self.assertEqual(html.count('p2a-update.js'), 1)
        self.assertIn(f"connect-src 'self' {HOSTS}", html)
        self.assertTrue((dist / 'p2a-update.js').exists())
        page.unlink()
        self.assertIn('not added', subprocess.check_output(cmd, text=True))  # exit code 0

    def test_platform_file_decides(self):
        self.edit(lambda c: c.update(build={'beforeBuildCommand': 'pnpm win'}, app={'security': {'csp': {'connect-src': ["'none'"]}}}), 'tauri.windows.conf.json')
        self.run_it()
        self.assertTrue(self.conf('tauri.windows.conf.json')['build']['beforeBuildCommand'].startswith('pnpm win && node'))
        self.assertEqual(self.conf('tauri.windows.conf.json')['app']['security']['csp']['connect-src'], HOSTS.split())
        self.assertEqual(self.conf()['build']['beforeBuildCommand'], 'pnpm build')

    def test_no_policy_stays_open(self):
        self.edit(lambda c: c['app']['security'].update(csp=None))
        self.run_it()
        self.assertIsNone(self.conf()['app']['security']['csp'])

    def test_listed_capabilities(self):
        self.edit(lambda c: c['app']['security'].update(capabilities=['default']))
        self.run_it()
        self.assertEqual(self.conf()['app']['security']['capabilities'], ['default', 'p2a-update'])

    def test_without_opener_no_permission(self):
        p = self.app / 'src-tauri/Cargo.toml'
        p.write_text(p.read_text().replace('tauri-plugin-opener = "2"\n', ''))
        self.assertIn('added', self.run_it())
        self.assertFalse((self.app / 'src-tauri/capabilities/p2a-update.json').exists())

    def test_left_alone(self):
        for change in (lambda c: c['app']['windows'][0].update(transparent=True),
                       lambda c: c['app']['windows'][0].update(transparent=False, url='https://example.com'),
                       lambda c: c['build'].update(frontendDist='https://example.com')):
            self.edit(change)
            self.untouched()

    def test_switch(self):
        before = self.files()
        self.assertIn('turned off', self.run_it(DISABLE_APP_UPDATE='1'))
        self.assertEqual(before, self.files())


class Android(Base):
    template = 'android-native'

    def test_native(self):
        self.assertIn('added for android', self.run_it('android'))
        m = (self.app / 'app/src/main/AndroidManifest.xml').read_text()
        self.assertEqual(m.count('android.permission.INTERNET'), 1)
        self.assertIn('dev.prompt2app.update.P2aUpdate', m)
        self.assertIn(JOB, (self.app / 'app/src/main/java/dev/prompt2app/update/P2aUpdate.java').read_text())

    def test_offline_on_purpose(self):
        p = self.app / 'app/src/main/AndroidManifest.xml'
        p.write_text(p.read_text().replace('<application', '<uses-permission android:name="android.permission.INTERNET" tools:node="remove" />\n<application', 1))
        before = self.files()
        self.assertIn('not added', self.run_it('android'))
        self.assertEqual(before, self.files())


class Notes(unittest.TestCase):
    def notes(self, text, version='1.2.0'):
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / 's.zip'
            with zipfile.ZipFile(z, 'w') as f:
                f.writestr('a/app.json', '{}')
                if text is not None:
                    f.writestr('a/CHANGELOG.md', text)
            return load('publish').whats_new(z, version)

    def test_top_entry(self):
        self.assertEqual(self.notes('# 更新\n\n## 1.2.0 (2026-12-31)\n\n### 新增\n- **导出** `CSV`\n  - 细节\n- 见 [说明](x.md)\n\n## 1.1.0\n- 旧的\n'), '· 导出 CSV\n· 见 说明')

    def test_other_version_or_none(self):
        self.assertEqual(self.notes('## 1.1.0\n- 旧的\n'), '')
        self.assertEqual(self.notes('## 11.2.0\n- x\n'), '')
        self.assertEqual(self.notes(None), '')


if __name__ == '__main__':
    unittest.main()
