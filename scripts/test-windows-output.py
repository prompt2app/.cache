import os
import subprocess
import tempfile
import textwrap
import zipfile
from pathlib import Path

import publish

workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/build-app.yml').read_text()
step = workflow.split('  windows:\n', 1)[1].split('      - name: Collect installers\n', 1)[1]
collect = textwrap.dedent(step.split('run: |\n', 1)[1].split('\n      - ', 1)[0])

for installer, portable, expected in [(False, True, 'windows-portable'), (True, True, 'windows-setup'), (False, False, None)]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = root / 'app/src-tauri/target/release/bundle/nsis'
        bundle.mkdir(parents=True)
        release = root / 'app/release'
        release.mkdir()
        (root / 'windows-build-start').touch()
        os.utime(root / 'windows-build-start', (1, 1))
        stale = release / 'old-windows-portable.zip'
        with zipfile.ZipFile(stale, 'w') as archive:
            archive.writestr('old.exe', b'MZ')
        os.utime(stale, (0, 0))
        with zipfile.ZipFile(release / 'empty-windows-portable.zip', 'w') as archive:
            archive.writestr('readme.txt', 'no binary')
        if installer:
            (bundle / 'demo-setup.exe').write_bytes(b'MZ')
        with zipfile.ZipFile(release / ('demo-1.0-windows-portable.zip' if portable else 'source.zip'), 'w') as archive:
            archive.writestr('demo.exe', b'MZ')
        result = subprocess.run(['bash', '-eo', 'pipefail', '-c', collect], cwd=root, capture_output=True, text=True)
        assert (result.returncode == 0) == bool(expected), result.stderr
        if not expected:
            assert "No Windows installer" in result.stdout
        publish.ARTIFACTS = root
        publish.OUT = root / 'dist'
        publish.OUT.mkdir()
        (root / 'out').rename(root / 'bin-windows')
        files = publish.collect('windows', 'demo', '1.0')
        assert [f['kind'] for f in files] == ([expected] if expected else []), files
        if expected == 'windows-portable':
            assert zipfile.is_zipfile(publish.OUT / 'demo-1.0-windows-portable.zip')
