"""Gate subpages in a real browser (docs/plan.md, Phase 9, step 4).

Skipped unless ``KFR_BROWSER_TESTS`` is set (node + Chrome required): builds a
synthetic review whose policy opts into the product ledger, serves it on
loopback and runs ``tests/browser/test_gate_pages.mjs`` against it.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import ledger as ledger_mod
from kicad_fusion.review import build as build_mod
from tests.test_review_browser import serve

RUN = bool(os.environ.get('KFR_BROWSER_TESTS'))


@unittest.skipUnless(RUN, 'browser checks opt in via KFR_BROWSER_TESTS')
class GatePagesBrowser(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(data).encode())
        return build_mod.record(self.root, path)

    def test_every_gate_opens_its_subpage(self):
        board = self.write('in/board.json', {'board': True})
        sch = self.write('in/schematic.json', {'sch': True})
        gates = [{'id': 'R0', 'title': 'Source and identity'},
                 {'id': 'R1', 'title': 'Routing state'}]
        policy = self.write('in/policy.json', {
            'schema_version': 1, 'gates': gates,
            'checks': [{'id': 'identity', 'gate': 'R0', 'mode': 'fresh_identity',
                        'description': 'hashes'}],
            'downloads': ['board'],
            'page': {'layout': 'combined', 'aliases': ['board-review.html'],
                     'ledger': {'gates': {'R0': 'G0', 'R1': 'G2'}}},
            'pointer': 'releases/current-review.json'})
        self.write('review-source.json', {
            'schema_version': 1, 'review_id': 'trial-gates', 'kind': 'trial',
            'title': 'Synthetic', 'scope': 'Test', 'missing_inputs': [],
            'inputs': {'board': board, 'schematic': sch},
            'evidence_binding': {'board_sha256': board['sha256'],
                                 'schematic_sha256': sch['sha256']},
            'policy': policy})
        result = build_mod.build(self.root, 'review-source.json')
        grouped = ledger_mod.by_gate(ledger_mod.load())
        expected = 'R0=%d,R1=%d' % (len(grouped['G0']), len(grouped['G2']))
        server, thread = serve(self.root, self.root / result['review_page'])
        try:
            url = 'http://127.0.0.1:%d/%s' % (server.server_port, result['review_page'])
            node = shutil.which('node')
            self.assertIsNotNone(node, 'node is required for the browser harness')
            script = Path(__file__).parent / 'browser' / 'test_gate_pages.mjs'
            proc = subprocess.run([node, str(script), url, '--gates', 'R0,R1',
                                   '--features', expected],
                                  capture_output=True, text=True, timeout=120, cwd=str(self.root))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
