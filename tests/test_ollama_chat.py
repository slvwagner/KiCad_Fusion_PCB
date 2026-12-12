"""Ollama page-chat agents: configuration always; a real turn against the local daemon on request.

Set ``KFR_OLLAMA_MODEL`` to an installed model (and ``KFR_OLLAMA_HOST`` when the daemon is not on
the default port) to run the native tests; without it they are skipped, never counted as passes.
"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from kicad_fusion.review import codex_chat, ollama_chat
from kicad_fusion.review.codex_chat import ChatService

MODEL = os.environ.get('KFR_OLLAMA_MODEL')
HOST = os.environ.get('KFR_OLLAMA_HOST', ollama_chat.DEFAULT_HOST)


class Configuration(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_each_model_is_its_own_agent_beside_the_others(self):
        providers = ollama_chat.from_config({'agents': [{'model': 'example-a:latest', 'title': 'Example A'},
                                                        {'model': 'example-b:7b'}]}, self.root)
        self.assertEqual([(p.name, p.title) for p in providers],
                         [('ollama:example-a:latest', 'Example A'), ('ollama:example-b:7b', 'example-b:7b')])
        self.assertTrue(all(p.history_dir == (self.root / 'review' / 'chat' / 'ollama').resolve() for p in providers))
        self.assertFalse(any(p.supports_images for p in providers))

    def test_bad_configuration_is_refused(self):
        for block in ({}, {'agents': []}, {'agents': [{'title': 'x'}]}, {'agents': [{'model': 'a b'}]},
                      {'agents': [{'model': 'm'}], 'extra': 1}, {'agents': [{'model': 'm'}], 'host': 'file:///x'},
                      {'agents': [{'model': 'm'}], 'host': 'http://127.0.0.1:11434/api'}):
            with self.assertRaises(ValueError, msg=block):
                ollama_chat.from_config(block, self.root)

    def test_review_chat_json_may_name_ollama_agents_alone(self):
        (self.root / 'review-chat.json').write_text(json.dumps(
            {'schema_version': 1, 'ollama': {'agents': [{'model': 'example-a:latest'}]}}), encoding='utf-8')
        chat = codex_chat.configured(self.root)
        self.addCleanup(chat.close)
        self.assertEqual(chat.catalog(), [{'id': 'ollama:example-a:latest', 'title': 'example-a:latest'}])

    def test_an_unreachable_daemon_is_a_reported_problem(self):
        ready, problems = ollama_chat.readiness({'host': 'http://127.0.0.1:9', 'agents': [{'model': 'm'}]})
        self.assertEqual(ready, [])
        self.assertIn('not reachable', problems[0])


@unittest.skipUnless(MODEL, 'set KFR_OLLAMA_MODEL to an installed Ollama model to run this')
class LocalDaemon(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.name = 'ollama:' + MODEL
        self.chat = ChatService(self.root / 'chat.sqlite3',
                                ollama_chat.from_config({'host': HOST, 'agents': [{'model': MODEL}]}, self.root), self.root)
        self.addCleanup(self.chat.close)

    def wait(self, seconds=600):
        deadline = time.monotonic() + seconds
        while self.name in self.chat.running and time.monotonic() < deadline:
            time.sleep(.2)
        return self.chat.status(self.name)

    def test_the_model_is_installed_and_ready(self):
        self.assertEqual(ollama_chat.readiness({'host': HOST, 'agents': [{'model': MODEL}]}), ([self.name], []))

    def test_a_second_turn_carries_the_conversation(self):
        self.chat.send(self.name, 'Remember the code word PLOVER. Reply with one short sentence.')
        self.wait()
        self.chat.send(self.name, 'Which code word did I give you? Answer with the word only.')
        status = self.wait()
        self.assertEqual((status['state'], status['error']), ('idle', None))
        self.assertIn('PLOVER', status['messages'][-1]['text'].upper())
        history = json.loads(next((self.root / 'review' / 'chat' / 'ollama').glob('*.json')).read_text(encoding='utf-8'))
        self.assertEqual([m['role'] for m in history], ['system', 'user', 'assistant', 'user', 'assistant'])

    def test_stop_ends_the_turn_at_once(self):
        self.chat.send(self.name, 'Write a long essay about printed circuit boards.')
        time.sleep(3)
        started = time.monotonic()
        self.chat.stop(self.name)
        status = self.wait(10)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(status['state'], 'stopped')


if __name__ == '__main__':
    unittest.main()
