"""The component review surface (row 1.9): the registered COMPONENT_REVIEW
identity carries its QUEUE (one synthesized finding per populated component),
and the surface's full action set works over the served task API — never
touching the geometric findings queue."""
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from kicad_fusion.review import page as review_page
from kicad_fusion.review import server as review_server
from kicad_fusion.review.tasks import TaskStore, review_id


def page_with_components(tmp, components):
    prep = tmp / 'prep'
    prep.mkdir(parents=True, exist_ok=True)
    rep = {'schema_version': 1, 'board_sha256': 'b' * 64, 'findings': [],
           'review_id': review_id({'schema_version': 1, 'board_sha256': 'b' * 64,
                                   'findings': []})}
    blob = {'schema_version': 1, 'width': 10, 'height': 10,
            'board_sha256': 'b' * 64, 'components': components,
            'routes': [], 'pours': [], 'faces': {}, 'substrate': '',
            'outline': [], 'origin': [0, 0]}
    data = review_page.payload(tmp, prep, {'review_id': 't', 'kind': 'trial'},
                               {}, [], [], {}, {}, board=blob, findings_review=rep)
    review_page.write(tmp, prep, data)
    return review_server.ReviewFiles(tmp, prep / 'review.html')


COMPONENTS = [
    {'reference': 'J3', 'value': 'VAL', 'package': 'PKG', 'mpn': None,
     'side': 'top', 'population': 'Yes', 'bounds': [0, 0, 1, 1]},
    {'reference': 'J4', 'value': 'VAL', 'package': 'PKG', 'mpn': None,
     'side': 'top', 'population': 'Yes', 'bounds': [2, 0, 3, 1]},
    {'reference': 'R1', 'value': 'OTHER', 'package': 'PKG2', 'mpn': None,
     'side': 'bottom', 'population': 'Yes', 'bounds': [4, 0, 5, 1]},
]


class ComponentSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='comprev-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_single_component_surface_has_rich_edit_controls(self):
        files = page_with_components(self.tmp, COMPONENTS)
        text = (self.tmp / 'prep/review.html').read_text(encoding='utf-8')
        self.assertEqual(text.count('id="component-review"'), 1)
        self.assertNotIn('id="prep-components"', text)
        for name in ('component-edit-instructions', 'component-edit-ignore', 'component-filter'):
            self.assertIn('id="' + name + '"', text)
        self.assertIn('review-components-focus', text)
        self.assertIn('ArrowDown', text)

    def test_the_queue_is_one_task_per_populated_component(self):
        files = page_with_components(self.tmp, COMPONENTS)
        comp = next(v for v in files.reviews.values()
                    if v.get('domain') == 'components')
        self.assertEqual([f['id'] for f in comp['findings']],
                         ['component-J3', 'component-J4', 'component-R1'])
        self.assertEqual(comp['source_review_id'], 't')
        # identical rows group; distinct ones stay separate: the presentation
        # grouping is the page's, the TASK identity stays per reference
        self.assertEqual(comp['findings'][0]['component']['reference'], 'J3')

    def test_a_board_without_a_component_row_yields_no_findings_but_still_registers(self):
        files = page_with_components(self.tmp, [])
        comp = next(v for v in files.reviews.values()
                    if v.get('domain') == 'components')
        self.assertEqual(comp['findings'], [])
        self.assertTrue(review_id(comp))

    def test_full_action_set_over_the_served_api(self):
        files = page_with_components(self.tmp, COMPONENTS)
        merged = next(v for v in files.reviews.values()
                      if v.get('domain') != 'components')
        comp_id = next(k for k, v in files.reviews.items()
                       if v.get('domain') == 'components')
        store = TaskStore(self.tmp / 'tasks.sqlite3')
        for report in files.reviews.values():
            store.register(report)
        with review_server.make_server(files, 0, store) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{srv.server_port}'

            def read():
                return json.load(urllib.request.urlopen(
                    base + '/api/tasks?review=' + comp_id, timeout=5))

            def post(op, body):
                import urllib.error
                req = urllib.request.Request(
                    base + op, data=json.dumps(body).encode(), method='POST',
                    headers={'Content-Type': 'application/json',
                             'X-Review-Token': read()['csrf_token'],
                             'Origin': base})
                try:
                    return urllib.request.urlopen(req, timeout=5)
                except urllib.error.HTTPError as error:
                    raise AssertionError('%s -> %s %s' % (op, error.code,
                                                          error.read())) 

            got = read()
            self.assertEqual([t['id'] for t in got['tasks']],
                             ['component-J3', 'component-J4', 'component-R1'])
            rev = {t['id']: t['revision'] for t in got['tasks']}
            post('/api/tasks/assign', {'review_id': comp_id,
                                       'finding_id': 'component-J3',
                                       'owner': 'user',
                                       'expected_revision': rev['component-J3']})
            got = read()
            rev = {t['id']: t['revision'] for t in got['tasks']}
            post('/api/tasks/disposition', {
                'review_id': comp_id,
                'items': [{'finding_id': 'component-J3',
                           'expected_revision': 0}],
                'disposition': 'ignored', 'message': 'not populated in this build'})
            got = read()
            t3 = next(t for t in got['tasks'] if t['id'] == 'component-J3')
            self.assertEqual(t3['disposition'], 'ignored')
            self.assertEqual(t3['owner'], 'user')  # a reviewer ignore takes ownership
            self.assertEqual(t3['ignore_message'], 'not populated in this build')
            # restore keeps the recorded reason but returns to active
            post('/api/tasks/disposition', {
                'review_id': comp_id,
                'items': [{'finding_id': 'component-J3',
                           'expected_revision': t3['disposition_revision']}],
                'disposition': 'active'})
            got = read()
            t3 = next(t for t in got['tasks'] if t['id'] == 'component-J3')
            self.assertEqual(t3['disposition'], 'active')
            self.assertEqual(t3['ignore_message'], 'not populated in this build')

    def test_component_actions_never_touch_the_geometric_queue(self):
        # the two surfaces' stores live under different review ids; assigning
        # on the component id must not move the findings review's rows
        files = page_with_components(self.tmp, COMPONENTS)
        comp_id = next(k for k, v in files.reviews.items()
                       if v.get('domain') == 'components')
        merged_id = next(k for k, v in files.reviews.items()
                         if v.get('domain') != 'components')
        store = TaskStore(self.tmp / 't.sqlite3')
        for report in files.reviews.values():
            store.register(report)
        with review_server.make_server(files, 0, store) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f'http://127.0.0.1:{srv.server_port}'

            def post(op, body):
                import urllib.error
                req = urllib.request.Request(
                    base + op, data=json.dumps(body).encode(), method='POST',
                    headers={'Content-Type': 'application/json',
                             'X-Review-Token': json.load(urllib.request.urlopen(
                                 base + '/api/tasks?review=' + comp_id,
                                 timeout=5))['csrf_token'],
                             'Origin': base})
                return urllib.request.urlopen(req, timeout=5)

            post('/api/tasks/assign', {'review_id': comp_id,
                                       'finding_id': 'component-J3',
                                       'owner': 'ai', 'expected_revision': 0})
            merged_rows = json.load(urllib.request.urlopen(
                base + '/api/tasks?review=' + merged_id, timeout=5))['tasks']
            self.assertTrue(all(t['owner'] == 'unassigned'
                                for t in merged_rows),
                            'the geometric queue stayed untouched')


if __name__ == '__main__':
    unittest.main()