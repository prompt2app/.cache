"""The workflow's `effort` input reaches only the model it names (scripts/ai-env.sh, scripts/session.py)."""
import importlib.util
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent
BASE = {'PATH': os.environ['PATH'], 'GPT_BASE_URL': 'https://gw', 'GPT_AUTH_TOKEN': 'x', 'DEEPSEEK_API_KEY': 'x'}
CASES = [  # model, effort input, model asked for, effort sent
    ('gpt-6.3-astra', '', 'gpt-6.3-astra', 'medium'),
    ('gpt-6.3-astra', 'gpt-6.3-astra:max', 'gpt-6.3-astra', 'max'),
    ('gpt-6.2-sol', 'gpt-6.2-sol:xhigh', 'gpt-6.2-sol', 'xhigh'),
    ('gpt-6.2-sol', 'gpt-6.3-astra:max', 'gpt-6.2-sol', 'medium'),
    ('gpt-6.3-astra', 'gpt-6.3-astra:ultra', 'gpt-6.3-astra', 'medium'),
    ('deepseek-flash', 'deepseek-flash:max', 'deepseek-flash', 'max'),
    ('deepseek-flash', 'gpt-6.3-astra:max', 'deepseek-flash', ''),
    ('gemini-4-neon', 'gemini-4-neon:xhigh', 'gemini-4-neon-xhigh', 'xhigh'),
    ('gemini-4-neon', 'gpt-6.3-astra:max', 'gemini-4-neon-high', 'high'),
]


class ModelEffort(unittest.TestCase):
    def test_build_steps(self):
        for model, effort, name, want in CASES:
            out = subprocess.run(['bash', '-c', f'source {ROOT}/ai-env.sh; echo "$CLAUDE_MODEL ${{CLAUDE_CODE_EFFORT_LEVEL:-}}"'],
                                 env={**BASE, 'CLAUDE_MODEL': model, 'MODEL_EFFORT': effort}, check=True, capture_output=True, text=True).stdout
            self.assertEqual(out.rstrip('\n'), f'{name} {want}', (model, effort))

    def test_dev_session(self):
        spec = importlib.util.spec_from_file_location('session', ROOT / 'session.py')
        session = importlib.util.module_from_spec(spec)
        os.environ.update({**BASE, 'SESSION_ID': 's', 'CALLBACK_SECRET': 'x', 'ORIGIN': 'https://x'})
        spec.loader.exec_module(session)
        for model, effort, name, want in CASES:
            os.environ.update(BASE)
            env = session.child_env(ai=True, model=model, picked=effort)
            self.assertEqual((env['CLAUDE_CODE_SUBAGENT_MODEL'], env.get('CLAUDE_CODE_EFFORT_LEVEL', '')), (name, want), (model, effort))


if __name__ == '__main__':
    unittest.main()
