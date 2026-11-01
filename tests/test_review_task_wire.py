"""The task API must be live on a page the platform itself produced.

Measured 2026-11-01: the served review page embeds
``const FINDING_REVIEW = {..};`` (spaces, shared DATA/FINDING_REVIEW script
block) while the server registry only matched the unspaced, standalone
literal — never matched, ``files.reviews`` stayed empty, every /api/tasks
call 404'd and the page's assignment panel read "Assignment unavailable"
forever.  This test drives the REAL producer→registry→store chain:
page.write → ReviewFiles (registry carries the merged review id) →
make_server (registers reports) → HTTP GET tasks / POST assign /
POST disposition / stale-revision conflict.
"""
import json
import sqlite3
import tempfile
import threading
import unicodedata
import urllib.request
from pathlib import Path

from kicad_fusion.review import page as review_page
from kicad_fusion.review import server as review_server
from kicad_fusion.review.tasks import TaskStore, review_id

import unittest


def findings_report(board_sha, finding_id='endpoint-gap', title='An open ending'):
    rep = {'schema_version': 1,
           'board_sha256': board_sha,
           'findings': [{'id': finding_id, 'title': title, 'kind': 'loose',
                         'severity': 'low', 'status': 'open',
                         'references': [], 'side': 'top', 'score': None,
                         'stable_key': 'the-loose-end'}]}
    rep['review_id'] = review_id(rep)
    return rep


class TaskWireTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='review-wire-'))
        self.prep = self.root / 'prep'
        self.prep.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def build_page(self):
        board_sha = 'a' * 64
        rep = findings_report(board_sha)
        merged = review_page.merged_findings([rep], board_sha)
        # The merged report re-hashes itself: its review_id is its own,
        # NOT the role report's -- assignments bind to the merged id.
        self.assertNotEqual(merged['review_id'], rep['review_id'])
        self.assertEqual([f['id'] for f in merged['findings']], ['endpoint-gap'])
        data = review_page.payload(
            self.root, self.prep,
            {'review_id': 'trial-1', 'kind': 'trial', 'title': 'T',
             'fingerprint': 'f'},
            {}, [], [], {}, {},
            board={'board_sha256': board_sha},
            findings_review=merged)
        review_page.write(self.root, self.prep, data)
        return merged

    def test_page_has_review(self):
        merged = self.build_page()
        text = (self.prep / 'review.html').read_text(encoding='utf-8')
        self.assertIn('FINDING_REVIEW', text)
        files = review_server.ReviewFiles(self.root, self.prep / 'review.html')
        self.assertIn(merged['review_id'], files.reviews)
        self.assertEqual(files.reviews[merged['review_id']]['findings'][0]['id'],
                         'endpoint-gap')

    def test_registry_refuses_unparseable_blob(self):
        (self.prep / 'review.html').write_text(
            '<script>const FINDING_REVIEW = {"review_id": "a",,};</script>',
            encoding='utf-8')
        with self.assertRaises(ValueError):
            review_server.ReviewFiles(self.root, self.prep / 'review.html')

    def test_http_round_trip(self):
        merged = self.build_page()
        key = merged['review_id']
        store = TaskStore(self.root / 'tasks.sqlite3')
        store.register(merged)
        files = review_server.ReviewFiles(self.root, self.prep / 'review.html')
        with review_server.make_server(files, 0, store) as srv:
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f'http://127.0.0.1:{port}'
            url = urllib.request.Request(base + '/api/tasks?review=' + key,
                                         headers={'Host': f'127.0.0.1:{port}'})
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read())
            self.assertEqual(payload['review_id'], key)
            self.assertEqual(payload['disposition_api_version'], 2)
            token = payload['csrf_token']
            self.assertEqual(payload['tasks'][0]['owner'], 'unassigned')

            def post(op, body):
                req = urllib.request.Request(
                    base + op, data=json.dumps(body).encode(),
                    method='POST', headers={
                        'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json',
                        'Origin': f'http://127.0.0.1:{port}',
                        'X-Review-Token': token})
                return urllib.request.urlopen(req)

            with post('/api/tasks/assign',
                      {'review_id': key,
                       'assignments': [{'finding_id': 'endpoint-gap',
                                        'expected_revision': 0}], 'owner': 'user'}) as resp:
                saved = json.loads(resp.read())
            self.assertEqual(saved['assignments'][0]['owner'], 'user')
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read())
            self.assertEqual(payload['tasks'][0]['owner'], 'user')
            self.assertEqual(payload['tasks'][0]['revision'], 1)
            # stale revision must be rejected (optimistic concurrency)
            stale = urllib.request.Request(
                base + '/api/tasks/assign', data=json.dumps(
                    {'review_id': key,
                     'assignments': [{'finding_id': 'endpoint-gap',
                                      'expected_revision': 0}], 'owner': 'ai'}).encode(),
                method='POST', headers={
                    'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json',
                    'Origin': f'http://127.0.0.1:{port}', 'X-Review-Token': token})
            try:
                urllib.request.urlopen(stale)
                self.fail('stale revision accepted')
            except urllib.error.HTTPError as err:
                self.assertEqual(err.code, 409)
            with post('/api/tasks/instructions',
                      {'review_id': key,
                       'items': [{'finding_id': 'endpoint-gap', 'expected_revision': 1,
                                  'expected_instruction_revision': 0}],
                       'message': 'Check the pad anchor before shortening.',
                       'edit_only': False}) as resp:
                saved = json.loads(resp.read())
            self.assertEqual(saved['instructions'][0]['owner'], 'ai')
            self.assertEqual(saved['instructions'][0]['instruction_message'],
                             'Check the pad anchor before shortening.')
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read())
            self.assertEqual(payload['instructions_api_version'], 1)
            self.assertEqual(payload['tasks'][0]['owner'], 'ai')
            self.assertFalse(payload['tasks'][0]['instruction_needs_review'])
            # edit_only must REFUSE to touch a user-owned finding (Conflict)
            with post('/api/tasks/assign',
                      {'review_id': key,
                       'assignments': [{'finding_id': 'endpoint-gap',
                                        'expected_revision': payload['tasks'][0]['revision']}],
                       'owner': 'user'}) as resp:
                pass
            edit = urllib.request.Request(
                base + '/api/tasks/instructions', data=json.dumps(
                    {'review_id': key,
                     'items': [{'finding_id': 'endpoint-gap', 'expected_revision': 2,
                                'expected_instruction_revision': 0}],
                     'message': 'x', 'edit_only': True}).encode(),
                method='POST', headers={
                    'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json',
                    'Origin': f'http://127.0.0.1:{port}', 'X-Review-Token': token})
            try:
                urllib.request.urlopen(edit)
                self.fail('edit_only accepted a user-owned finding')
            except urllib.error.HTTPError as err:
                self.assertEqual(err.code, 409)
            # a reviewer Ignore also takes ownership from the AI
            with post('/api/tasks/disposition',
                      {'review_id': key,
                       'items': [{'finding_id': 'endpoint-gap', 'expected_revision': 0}],
                       'disposition': 'ignored', 'message': 'covered by another review'}) as resp:
                dispositions = json.loads(resp.read())
            self.assertEqual(dispositions['dispositions'][0]['disposition'], 'ignored')
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read())
            self.assertEqual(payload['tasks'][0]['owner'], 'user')
            self.assertEqual(payload['tasks'][0]['disposition'], 'ignored')
            srv.shutdown()

    def test_successor_publishes_from_chain_head(self):
        """A page regenerated out of band leaves the pointer's parent one
        recorded successor behind. Measured 2026-11-01: serve then published
        the stale generation edge and raised Conflict at startup -- the whole
        serve crashed with the task API down. The chain, not the pointer, is
        the authority for the current review, so the publish must walk to the
        living head and carry state from it."""
        store = TaskStore(self.root / 'chain.sqlite3')
        board = 'e' * 64
        grandparent = findings_report(board)
        parent = findings_report(board, title='An open ending (renamed)')
        current = findings_report(board, title='An open ending (regenerated)')
        store.register(grandparent)
        # the build recorded this edge when the middle generation published
        store.publish_successor(grandparent, parent)
        # the served page now regenerates its review out of band: the pointer
        # still names only the grandparent
        store.assign(parent['review_id'], 'endpoint-gap', 'user', 0)
        store.register_successor_from(grandparent, current)
        with store.connect() as db:
            db.row_factory = sqlite3.Row
            edge = db.execute(
                'SELECT current_review FROM review_successors WHERE previous_review=?',
                (parent['review_id'],)).fetchone()
        self.assertIsNotNone(edge, 'state must be carried from the living head, not the pointer')
        self.assertEqual(edge['current_review'], current['review_id'])
        tasks = store.list(current['review_id'])['tasks']
        self.assertEqual(tasks[0]['owner'], 'user')
        self.assertEqual(tasks[0]['revision'], 1)
        # idempotent: a re-serve of the same page re-publishes harmlessly
        store.register_successor_from(grandparent, current)
        # and the superseded generations refuse saves (require_current)
        with self.assertRaises(Exception):
            store.assign(grandparent['review_id'], 'endpoint-gap', 'user', 0)

    def test_finding_work_endpoint(self):
        """The read-only evidence surface: GET /api/finding-work serves the
        frozen ledger for a review ('frozen' honest about open timers), and
        the store it reads is the real tasks store."""
        merged = self.build_page()
        key = merged['review_id']
        store = TaskStore(self.root / 'tasks-work.sqlite3')
        store.register(merged)
        files = review_server.ReviewFiles(self.root, self.prep / 'review.html')
        with review_server.make_server(files, 0, store) as srv:
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            url = urllib.request.Request(
                f'http://127.0.0.1:{port}/api/finding-work?review=' + key,
                headers={'Host': f'127.0.0.1:{port}'})
            with urllib.request.urlopen(url) as resp:
                payload = json.loads(resp.read())
            self.assertEqual(payload['schema_version'], 1)
            self.assertTrue(payload['frozen'], 'no timers were opened on this review')
            self.assertEqual(payload['findings'], [])
            srv.shutdown()

    def test_transfer_carries_instructions(self):
        board_sha = 'b' * 64
        first = findings_report(board_sha)
        store = TaskStore(self.root / 'tasks2.sqlite3')
        src = store.register(first)
        store.assign_ai_instructions(src, [{'finding_id': 'endpoint-gap',
                                            'expected_revision': 0,
                                            'expected_instruction_revision': 0}],
                                     'measure the loose end')
        # a successor board: same finding identity, CHANGED evidence + moved board
        changed = findings_report('c' * 64, title='An open ending (moved)')
        store.publish_successor(first, changed, lambda: None)
        tasks = store.list(store.register(changed))['tasks']
        self.assertEqual(tasks[0]['owner'], 'ai')
        self.assertTrue(tasks[0]['instruction_needs_review'])
        self.assertEqual(tasks[0]['instruction_message'], 'measure the loose end')
        # unchanged evidence, on its own chain: instructions carried, no flag
        store2 = TaskStore(self.root / 'tasks3.sqlite3')
        first2 = findings_report(board_sha)
        src2 = store2.register(first2)
        store2.assign_ai_instructions(src2, [{'finding_id': 'endpoint-gap',
                                              'expected_revision': 0,
                                              'expected_instruction_revision': 0}],
                                      'measure the loose end')
        unchanged_findings = findings_report('d' * 64)
        store2.publish_successor(first2, unchanged_findings, lambda: None)
        tasks = store2.list(store2.register(unchanged_findings))['tasks']
        self.assertFalse(tasks[0]['instruction_needs_review'])


if __name__ == '__main__':
    unittest.main()