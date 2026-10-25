"""Opt-in browser check for the rendered release-review page.

Skipped unless ``KFR_BROWSER_TESTS`` is set (node + Chrome required): builds
the same synthetic review as ``test_review_build``, serves it on a throwaway
port, and asks headless Chrome to assert that the page renders its gates,
checks and downloads without exceptions -- the harness in
``tests/browser/test_release_review_browser.mjs``, following the skill's
throwaway-profile rules (``skills/design-review-page``).
"""
import json, os, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path

from tests.test_review_build import BuildTests

RUN = os.environ.get('KFR_BROWSER_TESTS')


@unittest.skipUnless(RUN, 'browser checks opt in via KFR_BROWSER_TESTS')
class ReleaseReviewBrowserTests(BuildTests):
    def test_rendered_page_contract(self):
        from kicad_fusion.review import build as build_mod
        from kicad_fusion.review.server import ReviewFiles, make_server
        from kicad_fusion.review.tasks import TaskStore
        self.make_source(evidence_status='passed')
        result = build_mod.build(self.root, 'review-source.json')
        page = self.root / result['review_page']
        files = ReviewFiles(self.root, page)
        server = make_server(files, 0, TaskStore(self.root / '.tools/review/tasks.sqlite3'))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            node = shutil.which('node')
            self.assertIsNotNone(node, 'node is required for the browser harness')
            url = 'http://127.0.0.1:%d/%s' % (server.server_port, result['review_page'])
            script = Path(__file__).parent / 'browser' / 'test_release_review_browser.mjs'
            proc = subprocess.run(
                [node, str(script), url, '--gates', '2', '--checks', '1', '--downloads', '1'],
                capture_output=True, text=True, timeout=120, cwd=str(self.root))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main(verbosity=2)
