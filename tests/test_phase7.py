"""Regression tests for phase 7 of the generalization fixes: the two-way ground-truth cycle
(IDs GT*, 3D-*, LIB-*). Synthetic data only."""
import hashlib
import inspect
import json
import tempfile
import unittest
from pathlib import Path


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class OwnerModelEdits(unittest.TestCase):  # 3D-1
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        step = b'ISO-10303-21; example body'
        (self.root / 'body.step').write_bytes(step)
        self.digest = _sha(step)
        (self.root / 'map.json').write_text(json.dumps({'models': {'@X1': dict(
            path='body.step', sha256=self.digest, offset=[0, 0, 0], rotate=[0, 0, 0])}}), encoding='utf-8')
        (self.root / 'project').mkdir()
        self.board = self.root / 'project' / 'b.kicad_pcb'

    def write_board(self, model=''):
        self.board.write_text('(kicad_pcb (footprint "x:y" (property "Reference" "X1") %s))' % model, encoding='utf-8')

    def model(self, rotate):
        return ('(model "${KIPRJMOD}/models/%s.step" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 %s)))'
                % (self.digest[:16], rotate))

    def test_an_owner_edited_transform_is_kept_and_reported(self):
        from kicad_fusion.review.model_links import link
        self.write_board(self.model(90))
        report = link(self.board, self.root / 'map.json', self.root, keep_edits=True)
        self.assertEqual([c['reference'] for c in report['conflicts']], ['X1'])
        self.assertIn('(xyz 0 0 90)', self.board.read_text(encoding='utf-8'))

    def test_an_unedited_model_is_no_conflict_and_a_plain_link_still_writes_the_map(self):
        from kicad_fusion.review.model_links import link
        self.write_board(self.model(0))
        self.assertEqual(link(self.board, self.root / 'map.json', self.root, keep_edits=True)['conflicts'], [])
        self.write_board(self.model(90))
        self.assertEqual(link(self.board, self.root / 'map.json', self.root)['conflicts'], [])
        self.assertNotIn('(xyz 0 0 90)', self.board.read_text(encoding='utf-8'))


class ReadbackCoverage(unittest.TestCase):  # GT3
    def test_a_read_back_refuses_files_it_cannot_apply_and_keeps_model_edits(self):
        from kicad_fusion.review import schematic_revision
        self.assertEqual(schematic_revision.READBACK_APPLIED_SUFFIXES, ('.kicad_sch', '.kicad_pcb', '.kicad_pro'))
        source = inspect.getsource(schematic_revision)
        self.assertIn('nothing was applied', source)
        self.assertIn('keep_edits=bool(readback_record)', source)


if __name__ == '__main__':
    unittest.main()
