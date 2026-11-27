"""Opt-in browser check for the combined page's board+findings view.

Skipped unless ``KFR_BROWSER_TESTS`` is set. Builds the board-view fixture from
``test_review_page_board`` and serves it through the review server, then drives
headless Chrome through the display-chain invariants (throwaway profile).
"""
import json, os, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path

from tests.test_review_page_board import PageBoardTests

RUN = os.environ.get('KFR_BROWSER_TESTS')


@unittest.skipUnless(RUN, 'browser checks opt in via KFR_BROWSER_TESTS')
class ReleaseReviewBoardBrowserTests(PageBoardTests):
    def test_interactive_findings_page(self):
        from kicad_fusion.review import build as build_mod
        from kicad_fusion.review.server import ReviewFiles, make_server
        from kicad_fusion.review.tasks import TaskStore
        self.make_source()
        cfg = json.loads((self.root / 'review-source.json').read_bytes())
        from tests.test_review_boarddata import BOARD
        board = self.write('in/board.kicad_pcb', BOARD.encode())
        cfg['inputs']['board'] = board
        cfg['evidence_binding']['board_sha256'] = board['sha256']
        from kicad_fusion.review.tasks import review_id
        report = {'schema_version': 1, 'board_sha256': board['sha256'], 'findings': [
            {'id': 'open-1', 'title': 'U9 / C4', 'kind': 'routing_open', 'status': 'open',
             'references': ['U9', 'C4'], 'side': 'top', 'severity': 'review', 'bounds': [15, 15, 75, 55]},
            {'id': 'open-2', 'title': 'A stub', 'kind': 'wire_stub', 'status': 'open',
             'references': ['U9'], 'side': 'bottom', 'severity': 'review', 'bounds': [18, 28, 22, 32]},
        ]}
        report['review_id'] = review_id(report)
        cfg['inputs']['openness'] = self.write('in/openness.json', report)
        import hashlib
        pol = json.loads((self.root / 'in/policy.json').read_bytes())
        pol['findings_roles'] = ['openness']
        (self.root / 'in/policy.json').write_text(json.dumps(pol))
        cfg['policy'] = {'path': 'in/policy.json',
                         'sha256': hashlib.sha256((self.root / 'in/policy.json').read_bytes()).hexdigest()}
        (self.root / 'review-source.json').write_text(json.dumps(cfg))
        result = build_mod.build(self.root, 'review-source.json')
        files = ReviewFiles(self.root, self.root / result['review_page'])
        server = make_server(files, 0, TaskStore(self.root / '.tools/review/tasks.sqlite3'))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            node = shutil.which('node')
            self.assertIsNotNone(node, 'node is required for the browser harness')
            url = 'http://127.0.0.1:%d/%s' % (server.server_port, result['review_page'])
            script = Path(__file__).parent / 'browser' / 'test_review_board_browser.mjs'
            proc = subprocess.run([node, str(script), url, '--parts', '5', '--findings', '2',
                                   '--references', 'U9,C4,D5,C7,R7'],
                                  capture_output=True, text=True, timeout=120, cwd=str(self.root))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main(verbosity=2)
