"""Opt-in browser check for the rendered release-review page.

Skipped unless ``KFR_BROWSER_TESTS`` is set (node + Chrome required): builds
the same synthetic review as ``test_review_build``, serves it on a throwaway
port, and asks headless Chrome to assert that the page renders its gates,
checks and downloads without exceptions -- the harness in
``tests/browser/test_release_review_browser.mjs``, following the skill's
throwaway-profile rules (``skills/design-review-page``).  A second test binds
a synthetic one-triangle GLB and asserts the interactive 3D viewer boots and
mounts its canvas (load succeeds over the served loopback, no page exception).
"""
import json, os, shutil, struct, subprocess, tempfile, threading, unittest
from pathlib import Path

from tests.test_review_build import BuildTests

RUN = os.environ.get('KFR_BROWSER_TESTS')


def tiny_glb():
    """The smallest valid glTF 2.0 binary: one red double-sided triangle."""
    positions = struct.pack('<9f', 0, 0, 0, 1, 0, 0, 0, 1, 0)
    doc = {
        'asset': {'version': '2.0'}, 'scene': 0,
        'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0}, 'material': 0}]}],
        'materials': [{'doubleSided': True,
                       'pbrMetallicRoughness': {'baseColorFactor': [1, 0, 0, 1]}}],
        'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3,
                       'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]}],
        'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(positions)}],
        'buffers': [{'byteLength': len(positions)}],
    }
    js = json.dumps(doc, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    bin_ = positions + b'\0' * (-len(positions) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin_)
    return (struct.pack('<III', 0x46546C67, 2, total)
            + struct.pack('<II', len(js), 0x4E4F534A) + js
            + struct.pack('<II', len(bin_), 0x004E4942) + bin_)


def serve(root, page):
    from kicad_fusion.review.server import ReviewFiles, make_server
    from kicad_fusion.review.tasks import TaskStore
    files = ReviewFiles(root, page)
    server = make_server(files, 0, TaskStore(root / '.tools/review/tasks.sqlite3'))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def run_harness(case, url, *extra):
    node = shutil.which('node')
    case.assertIsNotNone(node, 'node is required for the browser harness')
    script = Path(__file__).parent / 'browser' / 'test_release_review_browser.mjs'
    proc = subprocess.run(
        [node, str(script), url, *extra], capture_output=True, text=True, timeout=120, cwd=str(case.root))
    case.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


@unittest.skipUnless(RUN, 'browser checks opt in via KFR_BROWSER_TESTS')
class ReleaseReviewBrowserTests(BuildTests):
    def test_rendered_page_contract(self):
        from kicad_fusion.review import build as build_mod
        self.make_source(evidence_status='passed')
        result = build_mod.build(self.root, 'review-source.json')
        server, thread = serve(self.root, self.root / result['review_page'])
        try:
            url = 'http://127.0.0.1:%d/%s' % (server.server_port, result['review_page'])
            run_harness(self, url, '--gates', '2', '--checks', '1', '--downloads', '1')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def add_model(self, src, body):
        """Bind a synthetic GLB as the views3d model evidence, like Views3dTests."""
        from kicad_fusion.review import build as build_mod
        policy = self.policy()
        policy['page']['views3d_role'] = 'views3d'
        self._files['in/policy.json'].write_bytes(json.dumps(policy).encode())
        cfg = json.loads(src.read_bytes())
        board_sha = cfg['inputs']['board']['sha256']
        glb = self.write('in/board3d.glb', body)
        rec = self.write('in/views3d.json', {'schema_version': 1, 'board_sha256': board_sha,
                                             'views': [], 'model': {'path': glb['path'],
                                                                    'sha256': glb['sha256'],
                                                                    'note': 'synthetic triangle'}})
        cfg['inputs']['views3d'] = rec
        cfg['policy'] = build_mod.record(self.root, self._files['in/policy.json'])
        src.write_bytes(json.dumps(cfg).encode())

    def test_interactive_viewer_boots(self):
        from kicad_fusion.review import build as build_mod
        src = self.make_source(evidence_status='passed')
        self.add_model(src, tiny_glb())
        result = build_mod.build(self.root, 'review-source.json')
        server, thread = serve(self.root, self.root / result['review_page'])
        try:
            url = 'http://127.0.0.1:%d/%s' % (server.server_port, result['review_page'])
            run_harness(self, url, '--gates', '2', '--checks', '1', '--downloads', '2', '--viewer', '1')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main(verbosity=2)
