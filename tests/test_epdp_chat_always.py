"""The EPDP page's chat starts every time, or the server says why it cannot.

Measured (2026-11-28): a new playground had no review-chat.json, and a second review server
bound the same port on Windows and answered every request without chat; the page said "not
connected" and nothing refused. Synthetic data only.
"""
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.review import codex_chat


def fake_executable(folder, name):
    path = Path(folder) / name
    path.write_bytes(b'')
    return path.as_posix()


class Readiness(unittest.TestCase):
    def test_no_configuration_is_not_ready(self):
        root = tempfile.mkdtemp()
        ready, problems, providers = codex_chat.readiness(root)
        self.assertFalse(ready)
        self.assertIn('no review-chat.json', problems[0])

    def test_a_missing_executable_is_named(self):
        root = Path(tempfile.mkdtemp())
        (root / 'review-chat.json').write_text(json.dumps({
            'schema_version': 1, 'workspace': str(root), 'command': [str(root / 'missing-codex.exe')]}), encoding='utf-8')
        ready, problems, _ = codex_chat.readiness(root)
        self.assertFalse(ready)
        self.assertTrue(any('codex executable not found' in p for p in problems), problems)

    def test_a_template_configures_a_new_project_for_exactly_that_project(self):
        machine = Path(tempfile.mkdtemp()); root = Path(tempfile.mkdtemp())
        template = machine / 'review-chat.json'
        template.write_text(json.dumps({
            'schema_version': 1, 'workspace': str(machine), 'command': [fake_executable(machine, 'codex.exe')],
            'claude': {'command': [fake_executable(machine, 'claude.exe')], 'workspace': str(machine),
                       'allow_edits_in': ['{playground}']}}), encoding='utf-8')
        with mock.patch.dict(os.environ, {codex_chat.CHAT_TEMPLATE_ENV: str(template)}):
            outcome = codex_chat.write_from_template(root)
            self.assertTrue(outcome['written'])
            data = json.loads((root / 'review-chat.json').read_text(encoding='utf-8'))
            self.assertEqual(data['claude']['allow_edits_in'], [root.resolve().as_posix()])
            import subprocess
            signed = subprocess.CompletedProcess([], 0, stdout='Logged in using ChatGPT', stderr='')
            with mock.patch.object(codex_chat.subprocess, 'run', return_value=signed):
                ready, problems, providers = codex_chat.readiness(root)
            self.assertTrue(ready, problems)
            self.assertEqual(providers, ['codex', 'claude'])
            self.assertFalse(codex_chat.write_from_template(root)['written'])        # never replaced

    def test_a_template_must_not_name_a_session(self):
        machine = Path(tempfile.mkdtemp()); root = Path(tempfile.mkdtemp())
        template = machine / 'review-chat.json'
        template.write_text(json.dumps({'schema_version': 1, 'workspace': str(machine),
                                        'claude': {'command': ['x'], 'fork_from': 'some-session'}}), encoding='utf-8')
        with mock.patch.dict(os.environ, {codex_chat.CHAT_TEMPLATE_ENV: str(template)}):
            with self.assertRaisesRegex(ValueError, 'fork_from'):
                codex_chat.write_from_template(root)


class OneServerPerPort(unittest.TestCase):
    def test_a_second_server_on_the_same_port_is_refused(self):
        from kicad_fusion.review import server
        source = Path(server.__file__).read_text(encoding='utf-8')
        self.assertIn('allow_reuse_address = False', source)
        self.assertIn('SO_EXCLUSIVEADDRUSE', source)
        # the socket behaviour the server relies on, measured on this platform
        first = socket.socket(); second = socket.socket()
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                first.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                second.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            first.bind(('127.0.0.1', 0)); first.listen()
            with self.assertRaises(OSError):
                second.bind(('127.0.0.1', first.getsockname()[1]))
        finally:
            first.close(); second.close()


class ServeRefusesWithoutChat(unittest.TestCase):
    def test_serve_checks_the_chat_of_an_epdp_review(self):
        import inspect
        from kicad_fusion import cli
        source = inspect.getsource(cli._review)
        self.assertIn("(policy.get('page') or {}).get('workbench') and not args.allow_no_chat", source)
        self.assertIn('the EPDP page chat cannot start', source)


class CodexSignIn(unittest.TestCase):
    def test_a_project_whose_codex_is_signed_out_is_not_ready(self):
        import subprocess
        root = Path(tempfile.mkdtemp())
        (root / 'review-chat.json').write_text(json.dumps({
            'schema_version': 1, 'workspace': str(root), 'command': [fake_executable(root, 'codex.exe')]}), encoding='utf-8')
        answer = subprocess.CompletedProcess([], 1, stdout='Not logged in' + chr(10), stderr='')
        with mock.patch.object(codex_chat.subprocess, 'run', return_value=answer) as run:
            ready, problems, providers = codex_chat.readiness(root)
        self.assertFalse(ready)
        self.assertTrue(any('Codex is not signed in for this project' in p and 'codex_chat login' in p for p in problems), problems)
        called = run.call_args
        self.assertIn('cli_auth_credentials_store="keyring"', called.args[0])
        self.assertTrue(called.kwargs['env']['CODEX_HOME'].endswith(str(Path('review/chat/codex'))))
        signed = subprocess.CompletedProcess([], 0, stdout='Logged in using ChatGPT' + chr(10), stderr='')
        with mock.patch.object(codex_chat.subprocess, 'run', return_value=signed):
            self.assertEqual(codex_chat.readiness(root)[2], ['codex'])


if __name__ == '__main__':
    unittest.main()
