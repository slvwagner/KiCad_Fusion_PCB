"""Two projects side by side stay apart: chat, queues, attachments, design updates, publication.

Release evidence for 0.2.0 (docs/releases/generalisation-0.2.0-review.md, "two-project
end-to-end isolation matrix"). Synthetic projects and a fake agent only: no native KiCad
session and no real agent turn runs here; those parts of the matrix stay not_verified until a
native check is recorded.
"""
import base64
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid
from pathlib import Path
from unittest import mock

from kicad_fusion.review import chat_runtime, codex_chat
from kicad_fusion.review.codex_chat import ChatService, save_upload
from kicad_fusion.review.server import ReviewFiles, make_server
from kicad_fusion.review.tasks import TaskStore


class GatedAgent:
    """A turn waits until its gate opens, so two projects' turns run at the same time."""
    name = 'codex'; title = 'Codex'; sandbox = 'read-only'

    def __init__(self):
        self.calls = []; self.gate = threading.Event()

    def run(self, text, session, emit, cancel):
        self.calls.append(text); session = session or str(uuid.uuid4()); emit('session', session)
        while not self.gate.wait(.01):
            if cancel.is_set():
                raise InterruptedError('Stopped')
        self.gate.clear(); emit('assistant', 'Reply: ' + text)
        return session


def until(check, seconds=5):
    deadline = time.monotonic() + seconds
    while not check() and time.monotonic() < deadline:
        time.sleep(.01)
    if not check():
        raise AssertionError('condition not reached')


def tree_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path(root).rglob('*') if p.is_file()}


class TwoProjects(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.a, self.b = self.base / 'project-a', self.base / 'project-b'
        for root in (self.a, self.b):
            root.mkdir()


class ChatAndQueues(TwoProjects):
    def test_two_projects_chat_and_queue_at_the_same_time_without_mixing(self):
        agents = {root: GatedAgent() for root in (self.a, self.b)}
        chats = {root: ChatService(root / 'review' / 'chat.sqlite3', [agents[root]], root) for root in (self.a, self.b)}
        for chat in chats.values():
            self.addCleanup(chat.close)
        chats[self.a].send('codex', 'a: first'); chats[self.b].send('codex', 'b: first')
        until(lambda: all('codex' in c.running for c in chats.values()))                # both turns run
        chats[self.a].send('codex', 'a: queued', delivery='queue')
        chats[self.b].send('codex', 'b: queued', delivery='queue')
        self.assertEqual([q['text'] for q in chats[self.a].status('codex')['queue']], ['a: queued'])
        self.assertEqual([q['text'] for q in chats[self.b].status('codex')['queue']], ['b: queued'])
        for root in (self.a, self.b):
            agents[root].gate.set()
        until(lambda: all(len(agents[r].calls) == 2 for r in (self.a, self.b)))
        self.assertEqual(agents[self.a].calls, ['a: first', 'a: queued'])
        self.assertEqual(agents[self.b].calls, ['b: first', 'b: queued'])
        for root in (self.a, self.b):
            agents[root].gate.set()
        until(lambda: not any('codex' in c.running for c in chats.values()))
        texts = {root: [m['text'] for m in chats[root].status('codex')['messages']] for root in (self.a, self.b)}
        self.assertTrue(all(t.startswith(('a:', 'Reply: a:')) for t in texts[self.a]), texts[self.a])
        self.assertTrue(all(t.startswith(('b:', 'Reply: b:')) for t in texts[self.b]), texts[self.b])
        self.assertNotEqual(chats[self.a].path, chats[self.b].path)

    def test_one_server_per_project_but_two_projects_may_each_have_one(self):
        first = ChatService(self.a / 'review' / 'chat.sqlite3', [GatedAgent()], self.a)
        other = ChatService(self.b / 'review' / 'chat.sqlite3', [GatedAgent()], self.b)
        self.addCleanup(first.close); self.addCleanup(other.close)
        with self.assertRaisesRegex(ValueError, 'already owned'):
            ChatService(self.a / 'review' / 'chat.sqlite3', [GatedAgent()], self.a)


class RuntimeAndAttachments(TwoProjects):
    def test_each_project_gets_its_own_codex_runtime_linked_only_into_itself(self):
        machine = self.base / 'machine-runtime'
        with mock.patch.dict(os.environ, {'KFR_CODEX_RUNTIME_HOME': str(machine)}):
            homes = {root: chat_runtime.prepare(root / 'review' / 'chat' / 'codex', root) for root in (self.a, self.b)}
        self.assertNotEqual(homes[self.a], homes[self.b])
        for root, home in homes.items():
            for name in chat_runtime.DATA_DIRECTORIES:
                target = (home / name).resolve()
                self.assertTrue(target.is_relative_to(root.resolve()), (name, target))

    def test_an_attachment_lands_only_in_its_own_project(self):
        data = base64.b64encode(b'screenshot bytes').decode()
        saved = save_upload(self.a, 'shot.png', data)
        self.assertTrue(Path(saved['path']).resolve().is_relative_to(self.a.resolve()))
        self.assertFalse((self.b / 'inbox').exists())

    def test_the_chat_template_gives_each_project_its_own_edit_folder(self):
        template = self.base / 'review-chat.json'
        executable = self.base / 'claude.exe'; executable.write_bytes(b'')
        template.write_text(json.dumps({'schema_version': 1, 'workspace': str(self.base),
                                        'claude': {'command': [executable.as_posix()], 'workspace': str(self.base),
                                                   'allow_edits_in': ['{playground}']}}), encoding='utf-8')
        with mock.patch.dict(os.environ, {codex_chat.CHAT_TEMPLATE_ENV: str(template)}):
            for root in (self.a, self.b):
                codex_chat.write_from_template(root)
        for root in (self.a, self.b):
            folders = json.loads((root / 'review-chat.json').read_text(encoding='utf-8'))['claude']['allow_edits_in']
            self.assertEqual(folders, [root.resolve().as_posix()])


class ServersAndPublication(TwoProjects):
    def serve(self, root, text):
        page = root / 'review.html'; page.write_text('<html><body>%s</body></html>' % text, encoding='utf-8')
        agent = GatedAgent(); agent.gate.set()
        chat = ChatService(root / 'review' / 'chat.sqlite3', [agent], root)
        server = make_server(ReviewFiles(root, page), 0, TaskStore(root / 'tasks.sqlite3'), chat_service=chat)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        return 'http://127.0.0.1:%d' % server.server_port, chat

    def test_two_servers_each_serve_only_their_own_review_and_chat(self):
        url_a, chat_a = self.serve(self.a, 'Review A')
        url_b, chat_b = self.serve(self.b, 'Review B')
        self.assertNotEqual(url_a, url_b)
        for url, chat, mine, theirs in ((url_a, chat_a, 'Review A', 'Review B'), (url_b, chat_b, 'Review B', 'Review A')):
            with urllib.request.urlopen(url + '/') as response:
                body = response.read().decode('utf-8')
            self.assertIn(mine, body); self.assertNotIn(theirs, body)
            with urllib.request.urlopen(url + '/api/agent-chat?provider=codex') as response:
                state = json.load(response)
            request = urllib.request.Request(url + '/api/agent-chat/send', data=json.dumps(dict(
                provider='codex', page=state['page'], page_sha256=state['page_sha256'], message='to ' + mine)).encode(),
                headers={'Content-Type': 'application/json', 'Origin': url, 'X-Review-Token': state['csrf_token']})
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 200)
        until(lambda: not chat_a.running and not chat_b.running)
        texts_a = [m['text'] for m in chat_a.status('codex')['messages']]
        texts_b = [m['text'] for m in chat_b.status('codex')['messages']]
        self.assertTrue(any('to Review A' in t for t in texts_a)); self.assertFalse(any('Review B' in t for t in texts_a))
        self.assertTrue(any('to Review B' in t for t in texts_b)); self.assertFalse(any('Review A' in t for t in texts_b))

    def test_building_and_publishing_one_project_changes_nothing_in_the_other(self):
        from tests import test_review_page_board as board_fixture
        from kicad_fusion.review import build as build_mod
        projects = []
        for _ in range(2):
            fixture = board_fixture.PageBoardTests('build_page'); fixture.setUp(); self.addCleanup(fixture.tearDown)
            fixture.build_page(findings=True, use_kicad_board=True)
            projects.append(Path(fixture.root))
        first, second = projects
        before = tree_hashes(first)
        result = build_mod.build(second, 'review-source.json')
        self.assertTrue((second / result['preparation']).is_dir())
        self.assertEqual(tree_hashes(first), before, 'a build in one project wrote into the other')
        manifest = json.loads((second / result['preparation'] / 'manifest.json').read_bytes())
        named = json.dumps(manifest)
        self.assertNotIn(first.as_posix(), named); self.assertNotIn(str(first), named)


if __name__ == '__main__':
    unittest.main()
