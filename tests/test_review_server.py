"""HTTP-level tests for the review server (``review/server.py``).

Ported from the predecessor repository's task-API and download-contract tests:
the frozen page never changes while it is served, downloads answer with the
exact bytes they advertise, a changed file is a 409, a saved older page is a
410 with a recovery link, and write endpoints demand loopback origin plus the
CSRF token -- all against a throwaway loopback server, no KiCad, no browser.
"""
import hashlib, json, tempfile, threading, unittest, urllib.request, urllib.error
from pathlib import Path
from urllib.parse import quote

from kicad_fusion.review.tasks import TaskStore
from kicad_fusion.review.server import ReviewFiles, make_server
from tests.test_review_tasks import report


class HttpFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.r = report()
        self.page = self.root / 'review.html'
        self.page.write_text('<html><script>const FINDING_REVIEW=' + json.dumps(self.r) + ';</script></html>')
        self.before = self.page.read_bytes()
        self.store = TaskStore(self.root / 'tasks.sqlite3')
        self.server = make_server(ReviewFiles(self.root, self.page), 0, self.store)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)
        with urllib.request.urlopen(self.url + '/api/tasks?review=' + self.r['review_id']) as response:
            self.token = json.load(response)['csrf_token']

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def post(self, data=None, origin=None, token=None, path='/api/tasks/assign'):
        if data is None:
            data = {'review_id': self.r['review_id'], 'finding_id': 'crowding-C110',
                    'owner': 'ai', 'expected_revision': 0}
        req = urllib.request.Request(self.url + path, data=json.dumps(data).encode(),
                                     headers={'Content-Type': 'application/json',
                                              'Origin': origin or self.url,
                                              'X-Review-Token': token or self.token})
        try:
            with urllib.request.urlopen(req) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as e:
            return e.code, e.read()


class TaskHttpTests(HttpFixture):
    def test_assign_read_and_frozen_page_unchanged(self):
        self.assertEqual(self.post()[0], 200)
        with urllib.request.urlopen(self.url + '/api/tasks?review=' + self.r['review_id']) as response:
            data = json.load(response)
        self.assertEqual(next(t for t in data['tasks'] if t['id'] == 'crowding-C110')['owner'], 'ai')
        self.assertEqual(self.page.read_bytes(), self.before)
        self.assertFalse(data['automatic_execution'])
        self.assertFalse(data['manufacturing_approved'])

    def test_foreign_origin_and_bad_token_rejected(self):
        self.assertEqual(self.post(origin='http://example.com')[0], 403)
        self.assertEqual(self.post(token='wrong')[0], 403)

    def test_conflict_and_unknown_review(self):
        self.assertEqual(self.post()[0], 200)
        self.assertEqual(self.post()[0], 409)
        d = {'review_id': 'f' * 64, 'finding_id': 'crowding-C110', 'owner': 'ai', 'expected_revision': 0}
        self.assertEqual(self.post(d)[0], 400)

    def test_extra_request_fields_rejected(self):
        d = {'review_id': self.r['review_id'], 'finding_id': 'crowding-C110', 'owner': 'ai',
             'expected_revision': 0, 'execute': True}
        self.assertEqual(self.post(d)[0], 400)

    def test_bulk_http_request(self):
        d = {'review_id': self.r['review_id'], 'owner': 'user',
             'assignments': [{'finding_id': 'crowding-C110', 'expected_revision': 0},
                             {'finding_id': 'body-A-B', 'expected_revision': 0}]}
        status, result = self.post(d)
        self.assertEqual(status, 200)
        self.assertEqual(len(result['assignments']), 2)


class DispositionHttpTests(HttpFixture):
    def request(self, **kwargs):
        state = kwargs.get('state', 'ignored')
        data = dict(review_id=self.r['review_id'],
                    items=[dict(finding_id='crowding-C110', expected_revision=kwargs.get('revision', 0))],
                    disposition=state,
                    message=kwargs.get('message', 'Reviewed HTTP reason') if state == 'ignored' else None)
        data.update(kwargs.get('extra', {}))
        return self.post(data, origin=kwargs.get('origin'), token=kwargs.get('token'),
                         path='/api/tasks/disposition')

    def test_endpoint_persists_and_does_not_mutate_report_or_release(self):
        self.assertEqual(self.request()[0], 200)
        with urllib.request.urlopen(self.url + '/api/tasks?review=' + self.r['review_id']) as r:
            data = json.load(r)
        self.assertEqual(next(t for t in data['tasks'] if t['id'] == 'crowding-C110')['disposition'], 'ignored')
        self.assertEqual(self.page.read_bytes(), self.before)
        self.assertEqual(self.request(revision=1, state='active')[0], 200)

    def test_csrf_and_concurrency_and_invalid_fields(self):
        self.assertEqual(self.request(origin='http://example.com')[0], 403)
        self.assertEqual(self.request(token='bad')[0], 403)
        self.assertEqual(self.request(extra={'execute': True})[0], 400)
        self.assertEqual(self.request(message='   ')[0], 400)
        self.assertEqual(self.request(message=None)[0], 400)
        self.assertEqual(self.request()[0], 200)
        self.assertEqual(self.request()[0], 409)


class DownloadHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.file = self.root / 'Fusion design ä.f3z'
        self.file.write_bytes(b'PK-synthetic-archive')
        self.page = self.root / 'review.html'
        self.page.write_text('<a download href="Fusion design ä.f3z">Design</a>', encoding='utf-8')
        self.server = make_server(ReviewFiles(self.root, self.page), 0, TaskStore(self.root / 'tasks.sqlite3'))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_head_and_download_match_exact_artifact(self):
        for method in ('HEAD', 'GET'):
            with urllib.request.urlopen(urllib.request.Request(self.base + '/' + quote(self.file.name), method=method)) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers['X-Content-SHA256'], hashlib.sha256(self.file.read_bytes()).hexdigest())
                self.assertEqual(r.headers['Content-Type'], 'application/octet-stream')
                self.assertIn("filename*=UTF-8''Fusion%20design%20", r.headers['Content-Disposition'])
                self.assertEqual(r.read(), b'' if method == 'HEAD' else self.file.read_bytes())

    def test_health_identifies_pages_currently_served(self):
        with urllib.request.urlopen(self.base + '/health') as r:
            d = json.load(r)
        self.assertEqual(d['download_contract_version'], 1)
        self.assertEqual(d['review_pages'], ['review.html'])

    def test_saved_older_page_has_explicit_recovery_link(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + '/releases/preparations/OLD/board-review.html')
        self.assertEqual(e.exception.code, 410)
        self.assertIn(b'href="/"', e.exception.read())

    def test_old_artifact_never_redirects_to_different_design(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + '/old.f3z')
        self.assertEqual(e.exception.code, 404)
        self.assertIsNone(e.exception.headers.get('Content-Disposition'))
        self.assertIsNone(e.exception.headers.get('Location'))

    def test_changed_or_missing_file_cannot_be_downloaded_as_error_document(self):
        self.file.write_bytes(b'changed')
        for method in ('HEAD', 'GET'):
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(urllib.request.Request(self.base + '/' + quote(self.file.name), method=method))
            self.assertEqual(e.exception.code, 409)
            self.assertIsNone(e.exception.headers.get('Content-Disposition'))
        self.file.unlink()
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.base + '/' + quote(self.file.name))
        self.assertEqual(e.exception.code, 409)


class RotationsApiTests(unittest.TestCase):
    """The viewer's adjustment read-back: POST binds to the currently served
    model sha, lands as rotations-posted.json (+ append-only log), and GET
    returns it.  Loopback gating without the task CSRF token -- the binding
    stands in for it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.glb = self.root / 'review' / 'board3d.glb'
        self.glb.parent.mkdir(parents=True)
        self.glb.write_bytes(b'GLB-synthetic')
        self.sha = hashlib.sha256(self.glb.read_bytes()).hexdigest()
        self.page = self.root / 'review.html'
        self.page.write_text('<a download href="review/board3d.glb">model</a>')
        self.server = make_server(ReviewFiles(self.root, self.page), 0, TaskStore(self.root / 'tasks.sqlite3'))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def payload(self, sha=None, rotations=None):
        return {'schema_version': 1, 'model_sha256': sha or self.sha,
                'rotations': {'CAPPRD508W65D800H1100B': 2} if rotations is None else rotations}

    def post(self, data, origin=None, path='/api/rotations'):
        req = urllib.request.Request(self.base + path, data=json.dumps(data).encode(),
                                     headers={'Content-Type': 'application/json',
                                              'Origin': origin or self.base})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def get(self, path='/api/rotations'):
        try:
            with urllib.request.urlopen(self.base + path) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_post_lands_file_log_and_get_roundtrip(self):
        code, body = self.post(self.payload())
        self.assertEqual(code, 200)
        self.assertTrue(body['saved'])
        target = self.glb.parent / 'rotations-posted.json'
        self.assertTrue(target.is_file())
        posted = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(posted['rotations'], {'CAPPRD508W65D800H1100B': 2})
        self.assertIn('received_at', posted)
        log = (self.glb.parent / 'rotations-posted.json.log').read_text(encoding='utf-8')
        self.assertEqual(len(log.strip().splitlines()), 1)
        code, back = self.get()
        self.assertEqual(code, 200)
        self.assertEqual(back['rotations'], {'CAPPRD508W65D800H1100B': 2})

    def test_second_post_replaces_latest_and_appends_log(self):
        self.post(self.payload())
        self.post(self.payload(rotations={'ELCO_AXIAL_D6.3_12.8': -1, 'CAPPRD508W65D800H1100B': 2}))
        code, back = self.get()
        self.assertEqual(code, 200)
        self.assertEqual(back['rotations']['ELCO_AXIAL_D6.3_12.8'], -1)
        log = (self.glb.parent / 'rotations-posted.json.log').read_text(encoding='utf-8')
        self.assertEqual(len(log.strip().splitlines()), 2)

    def test_payload_made_against_another_model_is_refused(self):
        code, body = self.post(self.payload(sha='0' * 64))
        self.assertEqual(code, 409)
        self.assertIn(b'another 3D model', body)
        self.assertNotIn('rotations-posted.json', [p.name for p in self.glb.parent.iterdir()])

    def test_bad_schema_bad_step_counts_refused(self):
        self.assertEqual(self.post({'schema_version': 9, 'model_sha256': self.sha, 'rotations': {}})[0], 400)
        self.assertEqual(self.post(self.payload(rotations={}))[0], 400)
        self.assertEqual(self.post(self.payload(rotations={'F': True}))[0], 400)
        self.assertEqual(self.post(self.payload(rotations={'F': 0}))[0], 400)
        self.assertEqual(self.post(self.payload(rotations={'F': 1.5}))[0], 400)
        self.assertEqual(self.post(self.payload(rotations={str(i): 1 for i in range(65)}))[0], 400)
        code, _ = self.get()
        self.assertEqual(code, 404)

    def test_foreign_origin_and_cross_host_refused(self):
        self.assertEqual(self.post(self.payload(), origin='http://evil.example')[0], 403)
        self.assertEqual(self.get('/health')[0], 200)  # GET routes untouched


if __name__ == '__main__':
    unittest.main(verbosity=2)
