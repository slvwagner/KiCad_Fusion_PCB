"""A denied or broken Windows tree-kill must not strand the owned chat process."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from kicad_fusion.review import chat_process


class ChatProcessTests(unittest.TestCase):
    def test_tree_kill_failure_still_reaps_the_real_child(self):
        failures = [subprocess.CompletedProcess([], 1),
                    FileNotFoundError('taskkill unavailable'),
                    subprocess.TimeoutExpired('taskkill', 3)]
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
                try:
                    with patch.object(chat_process.os, 'name', 'nt'), \
                         patch.object(subprocess, 'CREATE_NO_WINDOW', 0, create=True), \
                         patch.object(chat_process.subprocess, 'run') as run:
                        if isinstance(failure, Exception):
                            run.side_effect = failure
                        else:
                            run.return_value = failure
                        warning = chat_process.terminate_chat_process(proc)
                    self.assertIsNotNone(proc.poll())
                    self.assertIn('descendant termination is not verified', warning)
                    self.assertEqual(run.call_args.kwargs['timeout'], 3)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=5)

    def test_already_exited_child_needs_no_tree_kill(self):
        proc = subprocess.Popen([sys.executable, '-c', 'pass'])
        proc.wait(timeout=5)
        with patch.object(chat_process.subprocess, 'run') as run:
            self.assertIsNone(chat_process.terminate_chat_process(proc))
        run.assert_not_called()
