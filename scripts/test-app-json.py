import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class MetadataGate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.app = self.work / 'app.json'
        self.log = self.work / 'verify.log'

    def verify(self, revise=False):
        # Empty target list: exercise the real gate without invoking a build tool.
        for file in ('README.md', 'LICENSE'):
            (self.work / file).touch()
        result = subprocess.run(['bash', Path(__file__).with_name('verify-app.sh'), self.work, self.log],
                                env=dict(os.environ, ONLY_JEECG='1' if revise else '', PLATFORMS='none', APP_KIND=''))
        return result.returncode, self.log.read_text()

    def test_repair(self):
        self.app.write_text(chr(0xfeff) + '{"name":"相册,]", "tags":["a,}",\n  ],}')
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual(json.loads(self.app.read_text()), {'name': '相册,]', 'tags': ['a,}']})

    def test_valid_unchanged(self):
        original = b'{  "name": "test" }\r\n'
        self.app.write_bytes(original)
        self.assertEqual(self.verify(revise=True)[0], 0)
        self.assertEqual(self.app.read_bytes(), original)

    def test_invalid_goes_to_repair(self):
        for bad in ('{"name":"test", "a":[1,], "b":}', '[]', '{"name":" "}', '{"name":"a","x":NaN}'):
            self.app.write_text(bad)
            for revise in (True, False):
                code, log = self.verify(revise)
                self.assertNotEqual(code, 0)
                self.assertIn('GATE FAILED: app.json', log)
                self.assertEqual(self.app.read_text(), bad)


if __name__ == '__main__':
    unittest.main()
