"""Engine-rendered 3D views on the review page.

Views are produced once by the engine and then bound by hash, exactly like
findings reports: the preparation re-reads every view byte, the page links
each file literally so the serving guard's crawl hash-binds it, and a moved
byte cancels the build. No engine launch in the default suite -- synthetic
PNG bytes stand in for renders.
"""
import json, unittest
from pathlib import Path

from kicad_fusion.review import build as build_mod
from tests.test_review_build import BuildTests


class Views3dTests(BuildTests):
    def add_views(self, src, views, model=None):
        policy = self.policy()
        policy['page']['views3d_role'] = 'views3d'
        self._files['in/policy.json'].write_bytes(json.dumps(policy).encode())
        cfg = json.loads(src.read_bytes())
        board_sha = cfg['inputs']['board']['sha256']
        view_recs = []
        for ident, label, body in views:
            rec = self.write('in/view-%s.png' % ident, body)
            view_recs.append({'id': ident, 'label': label, 'path': rec['path'], 'sha256': rec['sha256']})
        doc = {'schema_version': 1, 'board_sha256': board_sha, 'views': view_recs}
        if model is not None:
            rec = self.write('in/board3d.glb', model)
            doc['model'] = {'path': rec['path'], 'sha256': rec['sha256'], 'note': 'synthetic'}
        rec = self.write('in/views3d.json', doc)
        cfg['inputs']['views3d'] = rec
        cfg['policy'] = build_mod.record(self.root, self._files['in/policy.json'])
        src.write_bytes(json.dumps(cfg).encode())

    def test_views_embedded_as_literal_hash_bound_links(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top'), ('iso', 'Isometric', b'png-iso')])
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('data-v3d="top"', page)
        self.assertIn('src="../../in/view-top.png"', page)
        self.assertIn('data-sha256="' + build_mod.sha(self.root / 'in/view-top.png') + '"', page)
        build_mod.verify_delivery(self.root, json.loads(self.pointer_path().read_bytes()))

    def test_model_embedded_as_live_viewer_and_literal_hash_bound_link(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')], model=b'glb-bytes')
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('id="views3d-live" data-model="../../in/board3d.glb"', page)
        self.assertIn('<a download href="../../in/board3d.glb"', page)
        self.assertIn('data-sha256="' + build_mod.sha(self.root / 'in/board3d.glb') + '"', page)
        # The viewer runtime is inlined (three.js UMD + loader + controls + mount).
        self.assertIn('THREE.GLTFLoader', page)
        self.assertIn('THREE.OrbitControls', page)
        build_mod.verify_delivery(self.root, json.loads(self.pointer_path().read_bytes()))

    def test_moved_model_bytes_cancel_the_build(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')], model=b'glb-bytes')
        (self.root / 'in/board3d.glb').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'model hash'):
            build_mod.build(self.root, 'review-source.json')

    def test_page_carries_no_viewer_without_a_model(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')])
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('data-v3d="top"', page)
        self.assertNotIn('id="views3d-live"', page)
        self.assertNotIn('THREE.GLTFLoader', page)

    def test_page_untouched_without_views3d_role(self):
        self.make_source()
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('id="views3d-view" hidden', page)
        self.assertNotIn('data-v3d=', page)

    def test_moved_view_bytes_cancel_the_build(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')])
        (self.root / 'in/view-top.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'hash'):
            build_mod.build(self.root, 'review-source.json')

    def test_views_for_another_board_are_rejected(self):
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')])
        doc = json.loads(self._files['in/views3d.json'].read_bytes())
        doc['board_sha256'] = '0' * 64
        rec = self.write('in/views3d.json', doc)
        cfg = json.loads(src.read_bytes())
        cfg['inputs']['views3d'] = rec
        src.write_bytes(json.dumps(cfg).encode())
        with self.assertRaisesRegex(ValueError, 'another'):
            build_mod.build(self.root, 'review-source.json')


if __name__ == '__main__':
    unittest.main()
