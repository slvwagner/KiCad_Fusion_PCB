"""Claude provider of the review chat, against a fake CLI that speaks stream-json."""
import json
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

from kicad_fusion.review.claude_chat import ClaudeProvider, from_config
from kicad_fusion.review.codex_chat import ChatService, configured

FAKE = r'''
import json, sys, time, uuid
args = sys.argv[1:]
open(sys.argv[0] + '.args', 'a').write(json.dumps(args) + chr(10))
if '--resume' in args and '--fork-session' not in args:
    sid = args[args.index('--resume') + 1]
elif '--session-id' in args:
    sid = args[args.index('--session-id') + 1]
else:
    sid = str(uuid.uuid4())
def out(obj):
    print(json.dumps(obj), flush=True)
def read():
    while True:
        line = sys.stdin.readline()
        if not line:
            return None
        if line.strip():
            return json.loads(line)
init = read()
assert init['type'] == 'control_request' and init['request']['subtype'] == 'initialize'
out({"type": "control_response", "response": {"subtype": "success", "request_id": init['request_id'], "response": {}}})
user = read()
msg = user['message']['content']
out({"type": "system", "subtype": "init", "session_id": sid})
if 'slow' in msg:
    time.sleep(30)
answer = ''
if 'perm' in msg:
    out({"type": "control_request", "request_id": "r1", "request": {
        "subtype": "can_use_tool", "tool_name": "Write", "input": {"file_path": "x.txt"},
        "permission_suggestions": [{"type": "addRules", "destination": "session",
                                    "rules": [{"toolName": "Write"}], "behavior": "allow"}]}})
    reply = read()
    answer = ' ' + reply['response']['response']['behavior']
    if reply['response']['response'].get('updatedPermissions'):
        answer += ' always'
for chunk in ('Rep', 'ly: '):
    out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": chunk}}})
    time.sleep(0.4 if 'stream' in msg else 0)
out({"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Bash", "input": {"description": "List files"}},
    {"type": "text", "text": "Reply: " + msg + answer}]}})
out({"type": "result", "subtype": "success", "is_error": msg == "fail",
     "result": "boom" if msg == "fail" else "ok", "session_id": sid,
     "permission_denials": [{"tool_name": "Write"}] if "deny" in msg else []})
assert read() is None  # the provider closes stdin after the result
'''


def finished(service):
    deadline = time.monotonic() + 15
    while service.running and time.monotonic() < deadline:
        time.sleep(.02)
    if service.running:
        raise AssertionError('Chat worker did not finish')


class ClaudeChatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fake = self.root / 'fake_claude.py'
        self.fake.write_text(FAKE, encoding='utf-8')
        self.command = [sys.executable, str(self.fake)]

    def calls(self):
        return [json.loads(l) for l in (self.root / 'fake_claude.py.args').read_text().splitlines()]

    def service(self, provider):
        s = ChatService(self.root / 'chat.sqlite3', [provider])
        self.addCleanup(s.close)
        return s

    def test_turns_resume_the_owned_session_and_show_activity(self):
        s = self.service(ClaudeProvider(self.command, self.root))
        s.send('claude', 'hello'); finished(s)
        first = s.status('claude')
        self.assertEqual(first['state'], 'idle', first['error'])
        session = first['session']
        s.send('claude', 'again'); finished(s)
        calls = self.calls()
        self.assertIn('--session-id', calls[0])
        self.assertEqual(calls[1][calls[1].index('--resume') + 1], session)
        texts = [(m['role'], m['text']) for m in s.status('claude')['messages']]
        self.assertIn(('activity', 'Bash: List files'), texts)
        self.assertIn(('assistant', 'Reply: again'), texts)

    def test_copy_of_a_session_forks_it_and_never_resumes_the_original_afterwards(self):
        original = str(uuid.uuid4())
        s = self.service(ClaudeProvider(self.command, self.root, fork_from=original))
        s.send('claude', 'one'); finished(s)
        s.send('claude', 'two'); finished(s)
        first, second = self.calls()
        self.assertEqual(first[first.index('--resume') + 1], original)
        self.assertIn('--fork-session', first)
        own = s.status('claude')['session']
        self.assertNotEqual(own, original)
        self.assertEqual(second[second.index('--resume') + 1], own)
        self.assertNotIn('--fork-session', second)

    def test_no_bypass_and_refusals_are_reported(self):
        for bad in ('bypassPermissions', 'dontAsk', 'manual-bypass', ''):
            with self.assertRaises(ValueError):
                ClaudeProvider(self.command, self.root, permission_mode=bad)
        p = ClaudeProvider(self.command, self.root)
        self.assertFalse(any('bypass' in a.lower() or 'skip-permissions' in a.lower() for a in p.argv(None)))
        s = self.service(p)
        s.send('claude', 'please deny'); finished(s)
        self.assertIn('Not allowed: Write', [m['text'] for m in s.status('claude')['messages']])

    def test_failure_and_stop_are_visible(self):
        s = self.service(ClaudeProvider(self.command, self.root))
        s.send('claude', 'fail'); finished(s)
        st = s.status('claude')
        self.assertEqual((st['state'], st['error']), ('failed', 'boom'))
        s.send('claude', 'slow'); time.sleep(1.5); s.stop('claude'); finished(s)
        self.assertEqual(s.status('claude')['state'], 'stopped')

    def pending(self, s):
        deadline = time.monotonic() + 15
        while not s.status('claude')['pending'] and time.monotonic() < deadline:
            time.sleep(.05)
        return s.status('claude')['pending'][0]

    def test_permission_is_asked_on_the_page_and_the_answer_reaches_the_cli(self):
        grants = self.root / 'review' / 'chat' / 'claude-allowed.json'
        for decision, expected in (('allow_once', 'allow'), ('deny', 'deny'), ('allow_project', 'allow')):
            s = ChatService(self.root / f'chat-{decision}.sqlite3',
                            [ClaudeProvider(self.command, self.root, grants_file=grants)])
            self.addCleanup(s.close)
            s.send('claude', 'perm')
            request = self.pending(s)
            self.assertEqual(request['summary'], 'Write: x.txt')
            self.assertEqual(request['always'], ['Write'])          # the CLI's own rule suggestion
            self.assertEqual(s.status('claude')['state'], 'working')
            s.answer('claude', request['request_id'], decision)
            finished(s)
            self.assertIn('Reply: perm ' + expected, [m['text'] for m in s.status('claude')['messages']])
            with self.assertRaises(ValueError):  # answered once only
                s.answer('claude', request['request_id'], 'allow_once')

    def test_always_allow_is_kept_in_the_project_and_passed_on_later_turns(self):
        grants = self.root / 'review' / 'chat' / 'claude-allowed.json'
        p = ClaudeProvider(self.command, self.root, grants_file=grants)
        self.assertNotIn('--allowedTools', p.argv(None))
        s = self.service(p)
        s.send('claude', 'perm')
        s.answer('claude', self.pending(s)['request_id'], 'allow_project')
        finished(s)
        kept = json.loads(grants.read_text(encoding='utf-8'))['rules']
        self.assertEqual([r['rule'] for r in kept], ['Write'])
        self.assertTrue(kept[0]['granted'])
        s.send('claude', 'again'); finished(s)
        last = self.calls()[-1]
        self.assertEqual(last[last.index('--allowedTools') + 1], 'Write')
        self.assertTrue(any(m['text'].startswith('Always allowed in this project (Write)') for m in s.status('claude')['messages']))
        p.grant(['Write'])                                       # no duplicate
        self.assertEqual(len(json.loads(grants.read_text(encoding='utf-8'))['rules']), 1)

    def test_project_rules_are_narrow_when_the_cli_offers_none(self):
        from kicad_fusion.review.claude_chat import project_rules
        self.assertEqual(project_rules('Write', {'file_path': 'D:/data/sub/a.txt'}, []), ['Write(D:/data/sub/**)'])
        self.assertEqual(project_rules('Bash', {'command': 'git   status'}, []), ['Bash(git status)'])
        self.assertEqual(project_rules('WebFetch', {'url': 'https://example.com/a?b'}, []), ['WebFetch(domain:example.com)'])
        self.assertEqual(project_rules('Grep', {'pattern': 'x'}, []), ['Grep'])
        offered = [{'type': 'addRules', 'behavior': 'allow', 'destination': 'session',
                    'rules': [{'toolName': 'Bash', 'ruleContent': 'npm test:*'}]}]
        self.assertEqual(project_rules('Bash', {'command': 'npm test'}, offered), ['Bash(npm test:*)'])
        self.assertEqual(project_rules('Bash', {'command': 'a\nb'}, []), ['Bash(a b)'])

    def test_permission_mode_is_chosen_on_the_page_kept_in_the_project_and_never_bypass(self):
        grants = self.root / 'review' / 'chat' / 'claude-allowed.json'
        p = ClaudeProvider(self.command, self.root, grants_file=grants)
        s = self.service(p)
        self.assertEqual(s.status('claude')['modes'],
                         {'default': 'Ask', 'acceptEdits': 'Accept edits', 'auto': 'Auto', 'plan': 'Plan only'})
        for bad in ('bypassPermissions', 'dontAsk', '', 'auto; rm'):
            with self.assertRaises(ValueError):
                s.set_mode('claude', bad)
        st = s.set_mode('claude', 'auto')
        self.assertEqual(st['mode'], 'auto')
        self.assertIn('permission mode Auto', st['sandbox'])
        s.send('claude', 'hello'); finished(s)
        last = self.calls()[-1]
        self.assertEqual(last[last.index('--permission-mode') + 1], 'auto')
        again = ClaudeProvider(self.command, self.root, grants_file=grants)   # after a server restart
        self.assertEqual(again.permission_mode, 'auto')
        self.assertEqual(ClaudeProvider(self.command, self.root).permission_mode, 'default')

    def test_bad_decisions_are_refused_and_stop_withdraws_the_request(self):
        s = self.service(ClaudeProvider(self.command, self.root))   # no project folder: no rule offered
        s.send('claude', 'perm')
        request = self.pending(s)
        self.assertEqual(request['always'], [])
        for bad in ('allow_project', 'bypass', 'allow_always'):
            with self.assertRaises(ValueError):
                s.answer('claude', request['request_id'], bad)
        s.stop('claude'); finished(s)
        self.assertEqual(s.status('claude')['pending'], [])

    def test_text_is_shown_while_it_is_written(self):
        s = self.service(ClaudeProvider(self.command, self.root))
        s.send('claude', 'stream')
        seen, deadline = set(), time.monotonic() + 15
        while s.running and time.monotonic() < deadline:
            seen.add(s.status('claude')['partial'])
            time.sleep(.05)
        self.assertTrue({'Rep', 'Reply: '} & seen, seen)
        self.assertEqual(s.status('claude')['partial'], '')

    def test_upload_lands_in_the_project_inbox_without_choosing_its_path(self):
        import base64, hashlib
        from kicad_fusion.review.codex_chat import save_upload
        data = base64.b64encode(b'hello').decode()
        for name in ('../../evil.txt', 'C:\\Windows\\x.txt', 'NUL', 'con.txt', 'a b?.pdf', ''):
            r = save_upload(self.root, name, data)
            path = Path(r['path'])
            self.assertEqual(path.parent, (self.root / 'inbox' / 'chat').resolve())
            self.assertEqual(r['sha256'], hashlib.sha256(b'hello').hexdigest())
            self.assertNotIn(path.name.split('-', 2)[-1].split('.')[0].upper(), {'NUL', 'CON'})
        first = save_upload(self.root, 'same.txt', data)['path']
        second = save_upload(self.root, 'same.txt', data)['path']
        self.assertNotEqual(first, second)
        for bad in (('x', 'not base64!'), ('x', ''), (1, data)):
            with self.assertRaises(ValueError):
                save_upload(self.root, *bad)

    def test_edit_folders_become_scoped_rules_and_roots_are_refused(self):
        data = self.root / 'project data'
        data.mkdir()
        p = from_config({'command': self.command, 'allow_edits_in': [str(data)]}, str(self.root))
        args = p.argv(None)
        self.assertEqual(args[args.index('--add-dir') + 1], str(data.resolve()))
        rules = args[args.index('--allowedTools') + 1:args.index('--allowedTools') + 5]
        self.assertEqual(rules, [f'{t}({data.resolve().as_posix()}/**)' for t in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')])
        self.assertIn('edits allowed in project data', p.sandbox)
        self.assertNotIn('--add-dir', ClaudeProvider(self.command, self.root).argv(None))
        root = Path(self.root.anchor)
        for bad in ([str(root)], [str(self.root / 'missing')], 'not-a-list', [''], [1]):
            with self.assertRaises(ValueError):
                from_config({'command': self.command, 'allow_edits_in': bad}, str(self.root))

    def test_bad_configuration_is_refused(self):
        for block in ({'command': 'claude'}, {'command': ['c'], 'shell': True},
                      {'command': ['c'], 'fork_from': 'not-a-uuid'}, {'command': ['c'], 'model': 'x; rm'}):
            with self.assertRaises((ValueError, KeyError)):
                from_config(block, str(self.root))

    def test_project_config_can_name_claude_alone_or_beside_codex(self):
        (self.root / 'review-chat.json').write_text(json.dumps({
            'schema_version': 1, 'storage': 'review/chat.sqlite3',
            'claude': {'command': self.command, 'workspace': str(self.root)}}), encoding='utf-8')
        s = configured(self.root)
        self.addCleanup(s.close)
        self.assertEqual([p['id'] for p in s.catalog()], ['claude'])
        self.assertTrue((self.root / 'review').is_dir())


if __name__ == '__main__':
    unittest.main()
