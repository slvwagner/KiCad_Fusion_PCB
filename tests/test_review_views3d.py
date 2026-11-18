"""The interactive GLB model on the review page (still renders retired).

The views3d evidence binds the engine's GLB export, hash- and board-bound
exactly like findings reports; the page links it literally so the serving
guard's crawl hash-binds it, and a moved byte cancels the build.  The
still-rendered view PNGs are retired: a record that still binds them fails
the build loudly.  No engine launch in the default suite -- synthetic bytes
stand in for the GLB.
"""
import json, unittest
from pathlib import Path

from kicad_fusion.review import build as build_mod
from tests.test_review_build import BuildTests


class Views3dTests(BuildTests):
    def add_views(self, src, views, model=None, families=None):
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
        if families is not None:
            fam_doc = {'schema_version': 1, 'model_sha256': rec['sha256'],
                       'families': families.get('refs', {}),
                       'board_pivots': families.get('pivots', {}),
                       'board_origins': families.get('origins', {})}
            frec = self.write('in/board3d-families.json', json.dumps(fam_doc).encode())
            doc['families'] = {'path': frec['path'], 'sha256': frec['sha256'], 'note': 'synthetic'}
            self._fam_doc = fam_doc
        rec = self.write('in/views3d.json', doc)
        cfg['inputs']['views3d'] = rec
        cfg['policy'] = build_mod.record(self.root, self._files['in/policy.json'])
        src.write_bytes(json.dumps(cfg).encode())

    def test_retired_stills_cancel_the_build(self):
        """Rendered stills were retired 2026-10-31 (the GLB viewer supersedes
        them); a views3d record still binding them fails loudly, so no stale
        evidence rides along unbeknownst."""
        src = self.make_source()
        self.add_views(src, [('top', 'Top view', b'png-top')])
        with self.assertRaisesRegex(ValueError, 'retired'):
            build_mod.build(self.root, 'review-source.json')

    def test_model_embedded_as_live_viewer_and_literal_hash_bound_link(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes')
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('<section id="views3d-live" hidden data-model="../../in/board3d.glb"', page)
        self.assertIn('<a download href="../../in/board3d.glb"', page)
        self.assertIn('data-sha256="' + build_mod.sha(self.root / 'in/board3d.glb') + '"', page)
        # The viewer runtime is inlined (three.js UMD + loader + viewer +
        # adopted controller modules).  The rotation card rides the model
        # section; the row set the card's controller reads rides with it.
        self.assertIn('THREE.GLTFLoader', page)
        self.assertIn('THREE.OrbitControls', page)
        for probe in ('id="board3d-rotation"', 'id="board3d-rotation-scope"',
                      'id="board3d-rotate-plus"', 'window.BOARD3D_DATA='):
            self.assertIn(probe, page)
        self.assertIn("applyLight('dusk')", page)
        self.assertIn("mergeStatic(gltf.scene)", page)
        build_mod.verify_delivery(self.root, json.loads(self.pointer_path().read_bytes()))

    def test_families_map_embedded_hash_bound_for_kin_rotation(self):
        """The reference -> family map (plus the per-instance board-frame
        pivots/origins the preview calibrates its rotation from) embeds
        inline, hash- and model-bound; a moved or mismatched byte cancels
        the build."""
        src = self.make_source()
        fam = {'refs': {'C84': 'ELCO_X'}, 'pivots': {'C84': [10.0, 20.0]},
               'origins': {'C84': [10.0, 20.0]}}
        self.add_views(src, [], model=b'glb-bytes', families=fam)
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertIn('id="views3d-families-data"', page)
        self.assertIn('ELCO_X', page)
        self.assertIn('board_pivots', page)
        build_mod.verify_delivery(self.root, json.loads(self.pointer_path().read_bytes()))

    def test_moved_families_bytes_cancel_the_build(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes',
                       families={'refs': {'C84': 'ELCO_X'}, 'pivots': {}, 'origins': {}})
        (self.root / 'in/board3d-families.json').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'families hash'):
            build_mod.build(self.root, 'review-source.json')

    def test_families_built_against_another_glb_rejected(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes',
                       families={'refs': {'C84': 'ELCO_X'}, 'pivots': {}, 'origins': {}})
        doc = json.loads((self.root / 'in/views3d.json').read_bytes())
        doc['model']['sha256'] = build_mod.sha(self.root / 'in/board3d.glb')
        doc['families']['sha256'] = build_mod.sha(self.root / 'in/board3d-families.json')
        # rewrite the families sidecar against a foreign model sha
        siders = json.loads((self.root / 'in/board3d-families.json').read_bytes())
        siders['model_sha256'] = 'f' * 64
        (self.root / 'in/board3d-families.json').write_bytes(json.dumps(siders).encode())
        doc['families']['sha256'] = build_mod.sha(self.root / 'in/board3d-families.json')
        (self.root / 'in/views3d.json').write_bytes(json.dumps(doc).encode())
        src = json.loads((self.root / 'review-source.json').read_bytes())
        src['inputs']['views3d']['sha256'] = build_mod.sha(self.root / 'in/views3d.json')
        (self.root / 'review-source.json').write_bytes(json.dumps(src).encode())
        with self.assertRaisesRegex(ValueError, 'another GLB'):
            build_mod.build(self.root, 'review-source.json')

    def test_no_families_embed_when_record_carries_none(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes')
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertNotIn('<script type="application/json" id="views3d-families-data">', page)

    def test_moved_model_bytes_cancel_the_build(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes')
        (self.root / 'in/board3d.glb').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'model hash'):
            build_mod.build(self.root, 'review-source.json')

    def test_step_model_binds_its_source_and_alignment_and_names_its_engine(self):
        src=self.make_source();self.add_views(src,[],model=b'glb-bytes')
        doc=json.loads(self._files['in/views3d.json'].read_bytes())
        doc['source_kind']='step_assembly';doc['source_step']=self.write('in/source.step',b'STEP bytes')
        doc['alignment']=self.write('in/alignment.json',{'board_sha256':doc['board_sha256'],
            'model_sha256':doc['model']['sha256'],'step_sha256':doc['source_step']['sha256']})
        cfg=json.loads(src.read_bytes());cfg['inputs']['views3d']=self.write('in/views3d.json',doc);src.write_text(json.dumps(cfg))
        result=build_mod.build(self.root,'review-source.json')
        text=(self.root/result['preparation']/'review.html').read_text(encoding='utf-8')
        self.assertIn('GLB tessellated from the supplied STEP assembly',text)
        self.assertNotIn('GLB exported by the engine from the model-injected derived board',text)
        self.assertIn('STEP placement evidence',text)
        (self.root/'in/source.step').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'source_step hash moved'):build_mod.build(self.root,'review-source.json')

    def test_page_carries_no_viewer_without_a_model(self):
        src = self.make_source()
        self.add_views(src, [], model=None)
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        # The live viewer is bound evidence: without a model no section, no
        # runtime, no rotation card and no row set are emitted at all (the
        # mode bar lives inside the adopted controller, which is absent too).
        self.assertNotIn('id="views3d-live"', page)
        self.assertNotIn('THREE.GLTFLoader', page)
        self.assertNotIn('window.BOARD3D_DATA=', page)
        self.assertNotIn('id="board3d-rotation"', page)
        self.assertNotIn('data-v3d', page)

    def test_page_untouched_without_views3d_role(self):
        self.make_source()
        result = build_mod.build(self.root, 'review-source.json')
        page = (self.root / result['preparation'] / 'review.html').read_text(encoding='utf-8')
        self.assertNotIn('id="views3d-live"', page)
        self.assertNotIn('window.BOARD3D_DATA=', page)
        self.assertNotIn('data-v3d', page)

    def test_model_for_another_board_is_rejected(self):
        src = self.make_source()
        self.add_views(src, [], model=b'glb-bytes')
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
