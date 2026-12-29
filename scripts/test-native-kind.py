"""The "Project kind" steps of build-app.yml: a native Android project must not ask for Windows / Mac runners."""
import re
import shutil
import subprocess
import tempfile
import textwrap
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
workflow = (root / '.github/workflows/build-app.yml').read_text()


def job(name):
    return re.split(r'\n  [a-z-]+:\n', workflow.split(f'\n  {name}:\n', 1)[1], maxsplit=1)[0]


NATIVE = ['app.json', 'gradlew', 'settings.gradle.kts']
CASES = [
    (NATIVE, 'true'),
    (['app.json', 'gradlew', 'settings.gradle'], 'true'),
    (NATIVE + ['src-tauri/tauri.conf.json'], 'false'),
    (NATIVE + ['desktop/src-tauri/tauri.conf.json'], 'false'),  # 增加平台: its Windows / Mac version
    (NATIVE + ['uniapp/package.json'], 'true'),
    (['app.json', 'src-tauri/tauri.conf.json'], 'false'),
    (None, 'false'),  # unreadable zip: the check fails, the jobs run as before
]
for name in ('generate', 'prepare'):
    text = job(name)
    assert 'native: ${{ steps.kind.outputs.native }}' in text, name
    step = text.split('      - name: Project kind\n', 1)[1].split('run: |\n', 1)[1]
    script = textwrap.dedent(re.split(r'\n(?=\s*\n|      - )', step, maxsplit=1)[0])
    for files, expected in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            shutil.copytree(root / 'scripts', tmp / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
            if files is None:
                (tmp / 'source.zip').write_bytes(b'broken')
            else:
                with zipfile.ZipFile(tmp / 'source.zip', 'w') as z:
                    for f in files:
                        z.writestr('demo/' + f, '{}')
            run = subprocess.run(['bash', '-eo', 'pipefail', '-c', script], cwd=tmp, capture_output=True, text=True,
                                 env={'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin', 'GITHUB_OUTPUT': str(tmp / 'out')})
            assert run.returncode == 0, run.stderr
            assert (tmp / 'out').read_text() == f'native={expected}\n', (name, files, run.stderr)

for name in ('windows', 'macos', 'android'):
    gate = next(line for line in job(name).splitlines() if line.startswith('    if: '))
    for source in ('generate', 'prepare'):
        assert (f"needs.{source}.outputs.native != 'true'" in gate) == (name != 'android'), (name, source)
# desktop-part.sh: the Windows / Mac jobs build desktop/ of a native Android project, any other project as it is.
for name in ('windows', 'macos'):
    assert 'scripts/clean-build-dirs.sh app && scripts/desktop-part.sh app\n' in job(name), name
for name in ('android', 'web'):
    assert 'desktop-part.sh' not in job(name), name
for files, swapped in ((NATIVE + ['desktop/src-tauri/tauri.conf.json', 'desktop/package.json'], True), (NATIVE, False),
                       (['app.json', 'src-tauri/tauri.conf.json', 'desktop/src-tauri/tauri.conf.json'], False)):
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / 'app'
        for f in files:
            (app / f).parent.mkdir(parents=True, exist_ok=True)
            (app / f).write_text(f)
        subprocess.run(['bash', str(root / 'scripts/desktop-part.sh'), 'app'], cwd=tmp, check=True, capture_output=True)
        assert (app / 'app.json').read_text() == 'app.json'
        assert (app / 'gradlew').exists() == (not swapped and 'gradlew' in files)
        assert (app / 'desktop').exists() == (not swapped and len(files) == 3 and 'gradlew' not in files)
        if swapped:
            assert (app / 'src-tauri/tauri.conf.json').read_text() == 'desktop/src-tauri/tauri.conf.json'
            assert sorted(p.name for p in Path(tmp).iterdir()) == ['app']
print('ok')
