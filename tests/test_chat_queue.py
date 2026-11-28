"""The page chat queues messages while an agent works, or sends one at once.

Queued messages run in order as each turn ends; "send now" puts a message first and stops the
current turn; a reviewer's Stop pauses the queue until it is run again. Synthetic provider only.
"""
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch
from contextlib import contextmanager
from pathlib import Path

from kicad_fusion.review.codex_chat import ChatBusy, ChatService


class GatedProvider:
    """Each turn waits until the test opens its gate (or the turn is cancelled)."""
    name = 'codex'; title = 'Codex'; sandbox = 'read-only'

    def __init__(self):
        self.calls = []; self.gate = threading.Event()

    def run(self, text, session, emit, cancel):
        self.calls.append(text); session = session or str(uuid.uuid4()); emit('session', session)
        while not self.gate.wait(.01):
            if cancel.is_set():
                raise InterruptedError('Stopped')
        self.gate.clear()
        emit('assistant', 'Reply: ' + text)
        return session


def until(check, seconds=5):
    deadline = time.monotonic() + seconds
    while not check() and time.monotonic() < deadline:
        time.sleep(.01)
    if not check():
        raise AssertionError('condition not reached')


class ChatQueue(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.agent = GatedProvider()
        self.chat = ChatService(self.root / 'chat.sqlite3', [self.agent], self.root)
        self.addCleanup(self.chat.close)

    def started(self, count):
        until(lambda: len(self.agent.calls) >= count and 'codex' in self.chat.running)

    def test_queued_messages_run_in_order_after_the_current_turn(self):
        self.chat.send('codex', 'first'); self.started(1)
        status = self.chat.send('codex', 'second', delivery='queue')
        self.chat.send('codex', 'third', delivery='queue')
        self.assertEqual([q['text'] for q in self.chat.status('codex')['queue']], ['second', 'third'])
        self.assertFalse(status['queue_paused'])
        self.agent.gate.set(); self.started(2)
        self.assertEqual(self.agent.calls, ['first', 'second'])
        self.agent.gate.set(); self.started(3)
        self.agent.gate.set(); until(lambda: 'codex' not in self.chat.running)
        self.assertEqual(self.agent.calls, ['first', 'second', 'third'])
        self.assertEqual(self.chat.status('codex')['queue'], [])

    def test_send_now_stops_the_turn_and_goes_ahead_of_the_queue(self):
        self.chat.send('codex', 'long task'); self.started(1)
        self.chat.send('codex', 'later', delivery='queue')
        self.chat.send('codex', 'urgent', delivery='now')
        self.started(2)
        self.assertEqual(self.agent.calls, ['long task', 'urgent'])
        self.agent.gate.set(); self.started(3)
        self.assertEqual(self.agent.calls[-1], 'later')

    def test_stop_pauses_the_queue_and_run_queue_resumes_it(self):
        self.chat.send('codex', 'work'); self.started(1)
        self.chat.send('codex', 'waiting', delivery='queue')
        self.chat.stop('codex'); until(lambda: 'codex' not in self.chat.running)
        time.sleep(.1)
        status = self.chat.status('codex')
        self.assertEqual(self.agent.calls, ['work'])                     # nothing sent after Stop
        self.assertTrue(status['queue_paused'])
        self.chat.queue_run('codex'); self.started(2)
        self.assertEqual(self.agent.calls, ['work', 'waiting'])

    def test_a_queued_message_can_be_removed_and_the_old_api_still_refuses(self):
        self.chat.send('codex', 'work'); self.started(1)
        with self.assertRaises(ChatBusy):
            self.chat.send('codex', 'no delivery given')
        item = self.chat.send('codex', 'drop me', delivery='queue')['queue'][0]
        self.assertEqual(self.chat.queue_remove('codex', item['id'])['queue'], [])
        with self.assertRaises(ChatBusy):
            self.chat.queue_remove('codex', item['id'])
        with self.assertRaises(ValueError):
            self.chat.send('codex', 'x', delivery='later')

    def paused_message(self):
        self.chat.send('codex','active');self.started(1)
        item=self.chat.send('codex','queued instruction',delivery='queue')['queue'][0]
        self.chat.stop('codex');until(lambda:'codex' not in self.chat.running)
        return item

    def test_reset_refuses_pending_queue_without_changing_session_or_text(self):
        item=self.paused_message();before=self.chat.status('codex')
        with self.assertRaisesRegex(ChatBusy,'Run or remove queued messages'):
            self.chat.reset('codex')
        after=self.chat.status('codex')
        self.assertEqual(after['session'],before['session'])
        self.assertEqual(after['messages'],before['messages'])
        self.assertEqual(after['queue'],[item])
        self.chat.queue_remove('codex',item['id'])
        self.assertIsNone(self.chat.reset('codex')['session'])
        self.chat.send('codex','new task');self.started(2)
        self.agent.gate.set();until(lambda:'codex' not in self.chat.running)
        self.assertEqual(self.agent.calls,['active','new task'])

    def test_failed_dispatch_preserves_message_and_pauses_for_retry(self):
        item=self.paused_message()
        with patch.object(self.chat,'_start',side_effect=OSError('startup unavailable')):
            result=self.chat.queue_run('codex')
        self.assertEqual(result['queue'],[item])
        self.assertTrue(result['queue_paused'])
        self.assertIn('startup unavailable',result['error'])
        self.chat.queue_run('codex');self.started(2)
        self.assertEqual(self.agent.calls,['active','queued instruction'])

    def test_thread_start_failure_rolls_back_transcript_and_running_state(self):
        item=self.paused_message()
        with patch('threading.Thread.start',side_effect=RuntimeError('cannot start thread')):
            result=self.chat.queue_run('codex')
        self.assertEqual(result['queue'],[item])
        self.assertTrue(result['queue_paused'])
        self.assertNotIn('codex',self.chat.running)
        self.assertFalse(any(m['role']=='user' and m['text']==item['text'] for m in result['messages']))
        self.chat.queue_run('codex');self.started(2)
        status=self.chat.status('codex')
        self.assertEqual(status['queue'],[])
        self.assertEqual(sum(m['role']=='user' and m['text']==item['text'] for m in status['messages']),1)

    def test_transaction_failure_never_reaches_the_provider(self):
        item=self.paused_message();original_db=self.chat.db;failed=False
        @contextmanager
        def fail_first_write():
            nonlocal failed
            with original_db() as db:
                before=db.total_changes
                yield db
                if not failed and db.total_changes>before:
                    failed=True
                    raise OSError('commit failed')
        with patch.object(self.chat,'db',fail_first_write):
            result=self.chat.queue_run('codex')
        self.assertTrue(failed)
        self.assertEqual(result['queue'],[item])
        self.assertTrue(result['queue_paused'])
        self.assertNotIn('codex',self.chat.running)
        self.chat.queue_run('codex');self.started(2)
        self.assertEqual(self.agent.calls,['active','queued instruction'])

    def test_the_queue_survives_a_server_restart_paused(self):
        self.chat.send('codex', 'work'); self.started(1)
        self.chat.send('codex', 'kept', delivery='queue')
        self.chat.close()
        again = ChatService(self.root / 'chat.sqlite3', [GatedProvider()], self.root)
        self.addCleanup(again.close)
        status = again.status('codex')
        self.assertEqual([q['text'] for q in status['queue']], ['kept'])
        self.assertTrue(status['queue_paused'])                          # not sent on its own


if __name__ == '__main__':
    unittest.main()
