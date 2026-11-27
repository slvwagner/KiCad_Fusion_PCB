"""The KiCad package builder (review/kicad_package.py): the identity audit
and the portable-copy build, all pure python (no KiCad in tests)."""
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import kicad_package as kp

SCH = """(kicad_sch (version 20240108)
\t(lib_symbols)
\t(symbol (lib_id "PKG:J3") (at 0 0 0) (unit 1)
\t\t(property "Reference" "J3" (at 0 0 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "X" (at 0 0 0) (effects (font (size 1.27 1.27))))
\t\t(instances (project "C"
\t\t\t(path "/11111111-2222-3333-4444-555555555555/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
\t\t\t\t(reference "J3") (unit 1))))
\t\t(uuid aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee))
)"""

PCB = """(kicad_pcb (version 20240108) (generator test)
\t(footprint "PKG:C" (layer "F.Cu") (at 10 10)
\t\t(property "Reference" "J3")
\t\t(path "/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
\t\t(pad "1" thru_hole circle (at 0 0) (size 1.2 1.2) (layers "*.Cu" "*.Mask")))
)"""


def project(tmp, with_paths=True):
    root = tmp / 'proj'
    root.mkdir(parents=True)
    board = PCB if with_paths else PCB.replace('\t\t(path "/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")\n', '')
    (root / 'Example.kicad_pcb').write_text(board, encoding='utf-8')
    (root / 'Example.kicad_sch').write_text(SCH, encoding='utf-8')
    (root / 'Example.kicad_pro').write_text('{}', encoding='utf-8')
    return root


class PackageBuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='kicadpkg-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_identity_audit_resolves_a_well_linked_project(self):
        proj = project(self.tmp)
        audit = kp.identity_audit(proj / 'Example.kicad_pcb', proj)
        self.assertTrue(audit['live_update_paths'])
        self.assertEqual(audit['footprints'], 1)
        self.assertEqual(audit['unresolved'], [])

    def test_the_measured_conversion_defect_reports_false(self):
        # a converted board with zero path tokens: the audit must say so
        proj = project(self.tmp, with_paths=False)
        audit = kp.identity_audit(proj / 'Example.kicad_pcb', proj)
        self.assertFalse(audit['live_update_paths'])
        self.assertEqual(audit['path_tokens'], 0)

    def test_build_packages_copies_manifest_and_doc(self):
        proj = project(self.tmp)
        out = self.tmp / 'review'
        out.mkdir()
        doc, audit = kp.build(
            self.tmp, proj,
            out_zip='review/example-review-kicad.zip',
            doc_path='review/kicad-review.json')
        self.assertFalse(audit is None)
        import zipfile, json as j
        with zipfile.ZipFile(self.tmp / 'review/example-review-kicad.zip') as z:
            names = z.namelist()
            manifest = j.loads(z.read('Example/project-manifest.json'))
        self.assertIn('Example/Example.kicad_pro', names)
        self.assertIn('Example/project-manifest.json', names)
        self.assertEqual(manifest['board_sha256'], doc['board_sha256'])
        self.assertEqual({n.rsplit('/', 1)[-1] for n in names} | {'project-manifest.json'},
                         set(manifest['files']) | {'project-manifest.json'})
        self.assertEqual(doc['identity']['live_update_paths'], True)
        # the linking document's archive sha matches the zip's own bytes
        self.assertEqual(doc['archive']['sha256'],
                         __import__('hashlib').sha256(
                             (self.tmp / 'review/example-review-kicad.zip')
                             .read_bytes()).hexdigest())

    def test_project_3d_models_travel_with_the_package(self):
        # Measured 2026-11-05: models/ was left out and KiCad's 3D view of the
        # opened project showed no components.
        proj = project(self.tmp)
        board = (proj / 'Example.kicad_pcb').read_text(encoding='utf-8')
        board = board.replace('(layers "*.Cu" "*.Mask")))',
                              '(layers "*.Cu" "*.Mask"))\n\t\t(model "${KIPRJMOD}/models/a.step")'
                              '\n\t\t(model "${KIPRJMOD}/models/gone.wrl"))')
        (proj / 'Example.kicad_pcb').write_text(board, encoding='utf-8')
        (proj / 'models').mkdir()
        (proj / 'models/a.step').write_bytes(b'ISO-10303-21;')
        (proj / 'models/unused.step').write_bytes(b'ISO-10303-21;')
        (self.tmp / 'review').mkdir()
        kp.build(self.tmp, proj, out_zip='review/m.zip', doc_path='review/m.json')
        import zipfile, json as j
        with zipfile.ZipFile(self.tmp / 'review/m.zip') as z:
            names = set(z.namelist())
            manifest = j.loads(z.read('Example/project-manifest.json'))
        self.assertIn('Example/models/a.step', names)
        self.assertNotIn('Example/models/unused.step', names)
        self.assertEqual(manifest['missing_models'], ['models/gone.wrl'])

    def test_build_refuses_existing_outputs_and_bad_projects(self):
        proj = project(self.tmp)
        out = self.tmp / 'review'
        out.mkdir()
        kp.build(self.tmp, proj, out_zip='review/a.zip', doc_path='review/a.json')
        with self.assertRaises(ValueError) as caught:
            kp.build(self.tmp, proj, out_zip='review/a.zip', doc_path='review/b.json')
        self.assertIn('must be new', str(caught.exception))
        empty = self.tmp / 'empty'
        empty.mkdir()
        with self.assertRaises(ValueError) as caught:
            kp.build(self.tmp, empty, out_zip='review/c.zip', doc_path='review/c.json')
        self.assertIn('lacks a board', str(caught.exception))


if __name__ == '__main__':
    unittest.main()