import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import memory
import session


class CompactTest(unittest.TestCase):
    @patch('memory.context_tokens', return_value=170000)
    @patch('memory.subprocess.run', side_effect=subprocess.TimeoutExpired('claude', 120))
    def test_gpt_only_handoff(self, run, _):
        for model in ('gpt-6.3-astra', 'gpt-6.2-sol', 'gemini-4-neon', 'gemini-helium',
                      'deepseek-flash', 'claude-opus-5-5', ''):
            with self.subTest(model=model):
                gpt = model.startswith('gpt-')
                self.assertEqual('800～1200' in ' '.join(session.speed_args(model)), gpt)
                env = {'CLAUDE_MODEL': 'deepseek-flash' if gpt else 'gpt-6.2-sol'}
                self.assertEqual(memory.compact('work', model=model, env=env), 'timeout')
                prompt = run.call_args.args[0][2]
                self.assertTrue(prompt.startswith('/compact '))
                self.assertEqual('800～1200' in prompt, gpt)
                self.assertEqual('under 5000 tokens' in prompt, not gpt)

    def test_windows(self):
        shell = Path(__file__).with_name('ai-env.sh')
        for custom in ('', '180000'):
            env = {'AUTO_COMPACT_WINDOW': custom}
            actual = subprocess.check_output(['bash', '-c', 'source "$1"; printf %s "$CLAUDE_CODE_AUTO_COMPACT_WINDOW"', 'test', str(shell)], env=env, text=True)
            self.assertEqual(actual, custom or '500000')
        self.assertEqual(session.child_env(ai=True)['CLAUDE_CODE_AUTO_COMPACT_WINDOW'], '500000')

    def test_gateway_models(self):
        shell = Path(__file__).with_name('ai-env.sh')
        for model in ('gpt-6.2-sol', 'gpt-6.3-astra', 'gemini-helium', 'gemini-4-neon', 'deepseek-flash'):
            with self.subTest(model=model), patch.dict(os.environ, {
                'CLAUDE_MODEL': model, 'GPT_AUTH_TOKEN': 'fake', 'GPT_BASE_URL': 'https://gateway.invalid',
                'DEEPSEEK_API_KEY': 'fake' if model.startswith('deepseek-') else ''
            }, clear=True):
                dev = session.child_env(ai=True, model=model)
                result = subprocess.check_output(['bash', '-c', 'source "$1"; printf "%s %s %s" "$CLAUDE_CODE_AUTO_COMPACT_WINDOW" "$ANTHROPIC_BASE_URL" "$ANTHROPIC_DEFAULT_SONNET_MODEL"', 'test', str(shell)], text=True)
                asked = 'gemini-4-neon-high' if model == 'gemini-4-neon' else model  # the gateway's tier suffix
                self.assertEqual(result, f"500000 {dev['ANTHROPIC_BASE_URL']} {asked}")
                self.assertEqual(dev['ANTHROPIC_DEFAULT_SONNET_MODEL'], asked)
                self.assertEqual(dev['CLAUDE_CODE_AUTO_COMPACT_WINDOW'], '500000')

    @patch('memory.subprocess.run')
    def test_short_or_near_deadline(self, run):
        with patch('memory.context_tokens', return_value=150000):
            self.assertEqual(memory.compact('work'), 'short')
        with patch('memory.context_tokens', return_value=190000), patch.dict(os.environ, {'MEMORY_COMPACT_UNTIL': '1'}):
            self.assertEqual(memory.compact('work'), 'late')
        run.assert_not_called()

    @patch('memory.context_tokens', return_value=150001)
    @patch('memory.subprocess.run', side_effect=subprocess.TimeoutExpired('claude', 120))
    def test_bounded_summary(self, run, _):
        env = {'CALLBACK_SECRET': 'fake'}
        self.assertEqual(memory.compact('work', env=env), 'timeout')
        opts = run.call_args.kwargs
        self.assertEqual(opts['timeout'], 120)
        self.assertEqual(opts['env']['CLAUDE_CODE_MAX_OUTPUT_TOKENS'], '5000')
        self.assertNotIn('CALLBACK_SECRET', opts['env'])
        self.assertNotIn('CLAUDE_CODE_MAX_OUTPUT_TOKENS', env)


if __name__ == '__main__':
    unittest.main()
