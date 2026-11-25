"""Reducing a board to two copper layers keeps every outer item and refuses inner content."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.copper_layers import LayerFinding, copper, reduce, set_layers, main
from kicad_fusion.ir.sexpr import parse, dumps, children, child

BOARD = '''(kicad_pcb (version 20241229) (general (thickness 1))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (footprint "X" (layer "F.Cu")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask"))
    (pad "2" thru_hole circle (at 2 0) (size 1 1) (drill 0.5) (layers "*.Cu" "*.Mask"))
    (zone (layers "F.Cu" "B.Cu" "In1.Cu" "In2.Cu") (keepout (tracks not_allowed))))
  (segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net 0))
  (via (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 0)))'''


class CopperLayersTest(unittest.TestCase):
    def test_inner_layers_leave_table_and_lists_only(self):
        tree = parse(BOARD)
        change = reduce(tree, {'F.Cu', 'B.Cu'})
        self.assertEqual(copper(tree), ['F.Cu', 'B.Cu'])
        self.assertEqual(change, {'removed_layers': ['In1.Cu', 'In2.Cu'], 'edited_lists': 1})
        text = dumps(tree)
        self.assertNotIn('In1.Cu', text)
        self.assertIn('"*.Cu"', text)
        self.assertIn('(layers "F.Cu" "B.Cu")', text.replace('\n', ' ').replace('\t', ''))

    def test_content_on_an_inner_layer_is_a_finding(self):
        for extra in ('(segment (start 0 0) (end 1 0) (width 0.2) (layer "In1.Cu") (net 0))',
                      '(via blind (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "In1.Cu") (net 0))',
                      '(zone (layers "In2.Cu") (net 0))'):
            with self.assertRaises(LayerFinding):
                reduce(parse(BOARD[:-1] + extra + ')'), {'F.Cu', 'B.Cu'})

    def test_detailed_stackup_is_refused(self):
        board = BOARD.replace('(general (thickness 1))', '(general (thickness 1)) (setup (stackup (layer "F.Cu")))')
        with self.assertRaisesRegex(ValueError, 'stackup'):
            reduce(parse(board), {'F.Cu', 'B.Cu'})

    def test_set_writes_a_new_board_with_a_record_and_needs_a_person_and_date(self):
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / 'a.kicad_pcb'; src.write_text(BOARD, encoding='utf-8')
            out = Path(temp) / 'b.kicad_pcb'
            self.assertEqual(main(['set', str(src), str(out), '--layers', '2', '--authorized-by', ' ', '--date', '2026-01-02']), 2)
            self.assertEqual(main(['set', str(src), str(out), '--layers', '2', '--authorized-by', 'Owner', '--date', '2026-02-30']), 2)
            self.assertFalse(out.exists())
            record = set_layers(src, out, 2, 'Owner', '2026-01-02', 'example')
            self.assertEqual(record['layers_before'], ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])
            self.assertEqual(record['layers_after'], ['F.Cu', 'B.Cu'])
            self.assertEqual(src.read_text(encoding='utf-8'), BOARD)
            saved = json.loads((Path(temp) / 'b.kicad_pcb.copper-layers.json').read_text())
            self.assertEqual(saved['authorized_by'], 'Owner')
            with self.assertRaises(ValueError):
                set_layers(src, out, 2, 'Owner', '2026-01-02')


if __name__ == '__main__':
    unittest.main()
