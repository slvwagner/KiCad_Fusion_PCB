"""Hermes Agent page-chat agents over ACP, against a synthetic ACP agent; the real Hermes on request.

Set ``KFR_HERMES_COMMAND`` (the hermes executable) and ``KFR_HERMES_MODEL`` (a model id Hermes
offers, see ``python -m kicad_fusion.review.hermes_chat probe``) to run the native test; without
them it is skipped, never counted as a pass.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from kicad_fusion.review import codex_chat, hermes_chat
from kicad_fusion.review.codex_chat import ChatService

FAKE = [sys.executable, str(Path(__file__).with_name('fake_acp_agent.py'))]
REAL_COMMAND = os.environ.get('KFR_HERMES_COMMAND')
REAL_MODEL = os.environ.get('KFR_HERMES_MODEL')


class Fixture(unittest.TestCase):
    command = FAKE
    model = 'example:model-a'

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.name = 'hermes:' + self.model
        self.chat = ChatService(self.root / 'chat.sqlite3', hermes_chat.from_config(
            {'command': self.command, 'agents': [{'model': self.model}]}, str(self.root), self.root), self.root)
        self.addCleanup(self.chat.close)

    def turn(self, text, decide=None, seconds=60):
        before = len(self.chat.status(self.name)['messages'])
        self.chat.send(self.name, text)
        deadline = time.monotonic() + seconds
        while self.name in self.chat.running and time.monotonic() < deadline:
            for request in self.chat.status(self.name)['pending']:
                self.chat.answer(self.name, request['request_id'], decide)
            time.sleep(.05)
        status = self.chat.status(self.name)
        return status, status['messages'][before:]


class Protocol(Fixture):
    def test_a_new_session_answers_and_a_second_turn_resumes_it_without_replaying_history(self):
        status, messages = self.turn('first question')
        self.assertEqual((status['state'], status['session']), ('idle', '11111111-2222-3333-4444-555555555555'))
        self.assertTrue(messages[-1]['text'].startswith('echo: first question'))
        status, messages = self.turn('second question')
        self.assertEqual([m['role'] for m in messages], ['user', 'assistant'])
        self.assertEqual(messages[-1]['text'], 'echo: second question')

    def test_a_permission_request_is_the_reviewers_decision(self):
        _, messages = self.turn('please write', 'allow_once')
        self.assertIn('Waiting for your permission: Approve edit: out.txt', [m['text'] for m in messages])
        self.assertEqual(messages[-1]['text'], 'allowed')
        _, messages = self.turn('please write again', 'deny')
        self.assertEqual(messages[-1]['text'], 'denied')
        self.assertIn('Tool failed: Approve edit: out.txt', [m['text'] for m in messages])

    def test_stop_cancels_the_session_turn_at_once(self):
        self.chat.send(self.name, 'be slow')
        deadline = time.monotonic() + 10
        while not self.chat.status(self.name)['partial'] and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(self.chat.status(self.name)['partial'].startswith('Thinking ...'))
        started = time.monotonic()
        self.chat.stop(self.name)
        while self.name in self.chat.running and time.monotonic() - started < 10:
            time.sleep(.05)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.chat.status(self.name)['state'], 'stopped')

    def test_the_mode_selector_offers_hermes_modes(self):
        status = self.chat.set_mode(self.name, 'accept_edits')
        self.assertEqual(status['mode'], 'accept_edits')
        self.assertEqual(set(status['modes']), set(hermes_chat.MODES))
        with self.assertRaises(ValueError):
            self.chat.set_mode(self.name, 'bypass_everything')


class Configuration(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_bad_configuration_is_refused(self):
        for block in ({}, {'command': FAKE}, {'command': FAKE, 'agents': []}, {'command': 'hermes', 'agents': [{'model': 'm'}]},
                      {'command': FAKE, 'agents': [{'model': 'a b'}]}, {'command': FAKE, 'agents': [{'model': 'm'}], 'x': 1},
                      {'command': FAKE, 'agents': [{'model': 'm'}], 'permission_mode': 'yolo'}):
            with self.assertRaises(ValueError, msg=block):
                hermes_chat.from_config(block, str(self.root), self.root)

    def test_readiness_asks_hermes_which_models_it_offers(self):
        block = {'command': FAKE, 'agents': [{'model': 'example:model-a'}, {'model': 'example:absent'}]}
        ready, problems = hermes_chat.readiness(block, str(self.root))
        self.assertEqual(ready, ['hermes:example:model-a'])
        self.assertEqual(len(problems), 1)
        self.assertIn('example:absent', problems[0])
        self.assertEqual(hermes_chat.readiness({'command': [str(self.root / 'missing.exe')], 'agents': []}, '.')[0], [])

    def test_review_chat_json_may_name_hermes_agents(self):
        (self.root / 'review-chat.json').write_text(json.dumps({'schema_version': 1, 'workspace': str(self.root),
            'hermes': {'command': FAKE, 'agents': [{'model': 'example:model-a', 'title': 'Example A'}]}}), encoding='utf-8')
        chat = codex_chat.configured(self.root)
        self.addCleanup(chat.close)
        self.assertEqual(chat.catalog(), [{'id': 'hermes:example:model-a', 'title': 'Example A'}])


@unittest.skipUnless(REAL_COMMAND and REAL_MODEL, 'set KFR_HERMES_COMMAND and KFR_HERMES_MODEL to run this')
class RealHermes(Fixture):
    command = [REAL_COMMAND or 'hermes']
    model = REAL_MODEL or 'unset'

    def test_hermes_reads_a_project_file_and_writes_only_with_permission(self):
        (self.root / 'notes.txt').write_text('The code word is PLOVER.\n', encoding='utf-8')
        status, messages = self.turn('Read notes.txt in the project folder and give me the code word only.', seconds=600)
        self.assertEqual((status['state'], status['error']), ('idle', None))
        self.assertIn('PLOVER', messages[-1]['text'].upper())
        self.turn('Create the file denied.txt in the project folder containing the code word.', 'deny', seconds=600)
        self.assertFalse((self.root / 'denied.txt').exists())


if __name__ == '__main__':
    unittest.main()
