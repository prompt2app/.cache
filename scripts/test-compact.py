import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import memory
import session


class CompactTest(unittest.TestCase):
    def test_windows(self):
        shell = Path(__file__).with_name('ai-env.sh')
        for custom in ('', '180000'):
            env = {'AUTO_COMPACT_WINDOW': custom}
            actual = subprocess.check_output(['bash', '-c', 'source "$1"; printf %s "$CLAUDE_CODE_AUTO_COMPACT_WINDOW"', 'test', str(shell)], env=env, text=True)
            self.assertEqual(actual, custom or '500000')
        self.assertEqual(session.child_env(ai=True)['CLAUDE_CODE_AUTO_COMPACT_WINDOW'], '500000')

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
