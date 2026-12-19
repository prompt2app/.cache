"""Exercise workflow model selection without running a build or using secrets."""
import ast
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'gpt-6.3-astra'
DEFAULT = 'claude-sonnet-5-5'


def run_steps(file, step, env, stop=None):
    source = (ROOT / '.github' / 'workflows' / file).read_text()
    blocks = re.findall(r'^      - name: ' + re.escape(step) + r'\n(.*?)(?=^      - name: |\Z)', source, re.M | re.S)
    assert blocks, (file, step)
    for block in blocks:
        script = block.split('        run: |\n', 1)[1]
        script = '\n'.join(line[10:] for line in script.splitlines() if line.startswith('          '))
        if stop:
            assert stop in script
            script = script.split(stop, 1)[0] + '\nprintf "%s" "$CLAUDE_MODEL"'
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'output'
            run = subprocess.run(['bash', '-e', '-c', script], check=True, capture_output=True, text=True,
                                 env={**os.environ, 'GITHUB_OUTPUT': str(output), **env})
            yield run.stdout if stop else dict(line.split('=', 1) for line in output.read_text().splitlines())


class FactoryModelAllowlist(unittest.TestCase):
    def test_all_build_steps_preserve_astra_and_deepseek_fallback(self):
        results = list(run_steps('build-app.yml', 'Resolve model',
                                 {'MODEL_INPUT': f'{MODEL},deepseek-flash,invalid-model', 'DEFAULT_MODEL': DEFAULT}))
        self.assertEqual(len(results), 5)
        for result in results:
            self.assertEqual(result, {'model': MODEL, 'fallbacks': 'deepseek-flash'})

    def test_dev_session_accepts_astra(self):
        self.assertEqual(list(run_steps('dev-session.yml', 'Resolve model', {'DEFAULT_MODEL': MODEL})), [{'model': MODEL}])

    def test_screenshots_use_astra(self):
        self.assertEqual(list(run_steps('screenshots.yml', 'Claude Code takes the screenshots',
                                       {'MODEL_INPUT': MODEL, 'CLAUDE_MODEL': DEFAULT}, 'source scripts/ai-env.sh')), [MODEL])

    def test_round_allowlist_accepts_astra(self):
        module = ast.parse((ROOT / 'scripts' / 'session.py').read_text())
        target = next(node.value for node in module.body if isinstance(node, ast.Assign)
                      and any(isinstance(name, ast.Name) and name.id == 'ALLOWED_MODELS' for name in node.targets))
        self.assertIn(MODEL, ast.literal_eval(target))

    def test_gemini_models_allowed_everywhere(self):
        module = ast.parse((ROOT / 'scripts' / 'session.py').read_text())
        target = next(node.value for node in module.body if isinstance(node, ast.Assign)
                      and any(isinstance(name, ast.Name) and name.id == 'ALLOWED_MODELS' for name in node.targets))
        allowed = ast.literal_eval(target)
        for model in ('gemini-helium', 'gemini-4-neon'):
            self.assertIn(model, allowed)
            results = list(run_steps('build-app.yml', 'Resolve model',
                                     {'MODEL_INPUT': f'{model},deepseek-flash,invalid-model', 'DEFAULT_MODEL': DEFAULT}))
            self.assertEqual(len(results), 5)
            for result in results:
                self.assertEqual(result, {'model': model, 'fallbacks': 'deepseek-flash'})
            self.assertEqual(list(run_steps('dev-session.yml', 'Resolve model', {'DEFAULT_MODEL': model})), [{'model': model}])
            self.assertEqual(list(run_steps('screenshots.yml', 'Claude Code takes the screenshots',
                                           {'MODEL_INPUT': model, 'CLAUDE_MODEL': DEFAULT}, 'source scripts/ai-env.sh')), [model])


if __name__ == '__main__':
    unittest.main()
