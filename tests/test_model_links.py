"""Mapped 3D models are written into the board's footprints, hash-checked, never invented."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.ir.sexpr import parse, children, child
from kicad_fusion.review.model_links import link

BOARD = '''(kicad_pcb (version 20241229)
  (footprint "Lib:PKG_A" (layer "F.Cu") (at 1 2) (property "Reference" "U7"))
  (footprint "Lib:PKG_B" (layer "B.Cu") (at 3 4) (property "Reference" "J9")
    (model "old.wrl" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))))'''


class ModelLinksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'models').mkdir()
        self.step = self.root / 'models' / 'a.step'; self.step.write_bytes(b'ISO-10303-21; example')
        (self.root / 'project').mkdir()
        self.board = self.root / 'project' / 'b.kicad_pcb'; self.board.write_text(BOARD, encoding='utf-8')
        self.sha = hashlib.sha256(self.step.read_bytes()).hexdigest()

    def write_map(self, **extra):
        m = {'models': {'@U7': dict(path='models/a.step', sha256=self.sha, footprint='PKG_A',
                                    offset=[0, 0, 0.08], rotate=[0, 0, 90], scale=[1, 1, 1]),
                        '@Q1': dict(path='models/a.step', sha256=self.sha)},
             'missing_models': ['H1']}
        m['models']['@U7'].update(extra)
        p = self.root / 'map.json'; p.write_text(json.dumps(m)); return p

    def test_links_mapped_parts_and_reports_the_rest(self):
        report = link(self.board, self.write_map(), self.root)
        self.assertEqual([r['reference'] for r in report['linked']], ['U7'])
        self.assertEqual(report['board_parts_without_model'], ['J9'])
        self.assertEqual(report['mapped_but_not_on_board'], ['Q1'])
        tree = parse(self.board.read_text(encoding='utf-8'))
        u7 = children(tree, 'footprint')[0]
        model = child(u7, 'model')
        self.assertEqual(str(model[1]), '${KIPRJMOD}/models/' + self.sha[:16] + '.step')
        self.assertEqual([str(v) for v in child(child(model, 'rotate'), 'xyz')[1:]], ['0', '0', '90'])
        self.assertTrue((self.root / 'project' / 'models' / (self.sha[:16] + '.step')).is_file())
        self.assertIsNotNone(child(children(tree, 'footprint')[1], 'model'))  # unmapped part keeps its own

    def test_hash_or_footprint_mismatch_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'does not match'):
            link(self.board, self.write_map(sha256='0' * 64), self.root)
        with self.assertRaisesRegex(ValueError, 'differs'):
            link(self.board, self.write_map(footprint='OTHER'), self.root)


if __name__ == '__main__':
    unittest.main()
