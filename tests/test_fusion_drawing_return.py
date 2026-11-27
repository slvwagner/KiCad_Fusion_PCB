"""Board drawing an owner adds in Fusion returns to the KiCad board; mirrored texts survive both ways."""
import unittest
import xml.etree.ElementTree as ET

from kicad_fusion.emit import fusion_geometry
from kicad_fusion.emit.fusion_drawing_return import changes, field_moves, kicad_layer, transfer
from kicad_fusion.ir import sexpr

OUTLINE = ('<wire x1="0" y1="0" x2="10" y2="0" width="0" layer="20"/><wire x1="10" y1="0" x2="10" y2="5" width="0" layer="20"/>'
           '<wire x1="10" y1="5" x2="0" y2="5" width="0" layer="20"/><wire x1="0" y1="5" x2="0" y2="0" width="0" layer="20"/>')
KICAD = '''(kicad_pcb (version 20241229) (generator "example")
 (gr_line (start 100 100) (end 110 100) (stroke (width 0.05) (type solid)) (layer "Edge.Cuts"))
 (gr_line (start 110 100) (end 110 95) (stroke (width 0.05) (type solid)) (layer "Edge.Cuts"))
 (gr_line (start 110 95) (end 100 95) (stroke (width 0.05) (type solid)) (layer "Edge.Cuts"))
 (gr_line (start 100 95) (end 100 100) (stroke (width 0.05) (type solid)) (layer "Edge.Cuts")))'''


def board(extra='', noise=0.0):
    outline = OUTLINE.replace('x2="10"', 'x2="%s"' % (10 + noise))
    return ET.fromstring('<eagle><drawing><board><plain>%s%s</plain></board></drawing></eagle>' % (outline, extra))


class DrawingReturn(unittest.TestCase):
    def test_reserialized_defaults_are_not_changes(self):
        ref = board('<text x="1" y="2" size="1" layer="51" rot="R0" font="vector">A</text>')
        ret = board('<text x="1.0000001" y="2" size="1" layer="51">A</text>')
        self.assertEqual(changes(ret, ref), ([], []))

    def test_added_mirrored_text_lands_on_bottom_silkscreen(self):
        ref = board()
        ret = board('<text x="2" y="3" size="0.5" layer="22" rot="MR270" align="center">note</text>', noise=1e-6)
        text, report = transfer(ret, ref, KICAD)
        self.assertEqual(report['written'], {'gr_text': 1})
        self.assertEqual(report['findings'], [])
        node = [n for n in sexpr.parse(text)[1:] if isinstance(n, list) and n[0] == 'gr_text'][0]
        self.assertEqual(sexpr.value(node, 'layer'), 'B.SilkS')
        at = sexpr.child(node, 'at')
        self.assertEqual([float(v) for v in at[1:4]], [102.0, 97.0, 270.0])
        self.assertIn('mirror', sexpr.child(sexpr.child(node, 'effects'), 'justify'))

    def test_removed_item_is_a_finding_not_a_deletion(self):
        ref = board('<wire x1="1" y1="1" x2="2" y2="1" width="0.1" layer="21"/>')
        text, report = transfer(board(), ref, KICAD)
        self.assertEqual([f['kind'] for f in report['findings']], ['removed_in_fusion'])
        self.assertEqual(report['written'], {})

    def test_moved_text_moves_the_kicad_text(self):
        kicad = KICAD[:-1] + ' (gr_text "note" (at 101 99 0) (layer "User.4") (effects (font (size 1 1)) (justify left bottom))))'
        ref = board('<text x="1" y="1" size="1" layer="104" align="center">note</text>')
        ret = board('<text x="4" y="2" size="1" layer="104" align="center">note</text>')
        text, report = transfer(ret, ref, kicad)
        self.assertEqual(report['written'], {'gr_text moved': 1})
        self.assertEqual(report['findings'], [])
        nodes = [n for n in sexpr.parse(text)[1:] if isinstance(n, list) and n[0] == 'gr_text']
        self.assertEqual(len(nodes), 1)
        self.assertEqual([float(v) for v in sexpr.child(nodes[0], 'at')[1:3]], [104.0, 98.0])
        self.assertIsNone(sexpr.child(sexpr.child(nodes[0], 'effects'), 'justify'))

    def test_moved_part_label_moves_the_symbol_field(self):
        sch = lambda y: ET.fromstring('<eagle><drawing><schematic><sheets><sheet><instances>'
                                      '<instance part="P1" gate="G" x="10" y="-20"><attribute name="NAME" x="12" y="%s"/></instance>'
                                      '</instances></sheet></sheets></schematic></drawing></eagle>' % y)
        kicad = ('(kicad_sch (version 20250114) (symbol (lib_id "x:y") (at 10 20 0)'
                 ' (property "Reference" "P1" (at 12 20 0)) (property "Value" "v" (at 12 22 0))))')
        text, report = field_moves(sch(-17.46), sch(-20), kicad)
        self.assertEqual(report['moved'], [dict(part='P1', field='Reference', to=[12.0, 17.46])])
        symbol = sexpr.child(sexpr.parse(text), 'symbol')
        prop = [p for p in symbol[1:] if isinstance(p, list) and p[:2] == ['property', 'Reference']][0]
        self.assertEqual([float(v) for v in sexpr.child(prop, 'at')[1:3]], [12.0, 17.46])

    def test_different_outline_is_refused(self):
        with self.assertRaises(ValueError):
            transfer(board(noise=0.5), board(), KICAD)

    def test_user_and_unknown_layers(self):
        self.assertEqual(kicad_layer('104'), 'User.4')
        self.assertEqual(kicad_layer('22'), 'B.SilkS')
        self.assertIsNone(kicad_layer('250'))

    def test_user_layers_map_back_by_name_whatever_number_they_got(self):
        names = {'101': 'Patch_Top', '102': 'User_1', '104': 'User_4'}
        self.assertIsNone(kicad_layer('101', names))          # 100 + 1, but another layer
        self.assertEqual(kicad_layer('102', names), 'User.1')  # User_1 moved to a free number
        self.assertEqual(kicad_layer('104', names), 'User.4')
        self.assertIsNone(kicad_layer('150', names))           # not in the table

    def test_an_ambiguous_move_writes_nothing_and_is_a_finding(self):
        kicad = KICAD[:-1] + (' (gr_text "N" (at 101 99 0) (layer "F.SilkS") (effects (font (size 1 1))))'
                                     ' (gr_text "N" (at 108 99 0) (layer "F.SilkS") (effects (font (size 1 1)))))')
        ref = board('<text x="1" y="1" size="1" layer="21">N</text><text x="8" y="1" size="1" layer="21">N</text>')
        ret = board('<text x="3" y="2" size="1" layer="21">N</text><text x="8" y="1" size="1" layer="21">N</text>')
        text, report = transfer(ret, ref, kicad)
        self.assertEqual(text.count('(gr_text "N"'), 2)
        self.assertEqual([f['kind'] for f in report['findings']], ['ambiguous_move'])
        self.assertEqual(report['written'], {})

    def test_a_rotated_label_carries_its_rotation_back(self):
        sch = lambda rot: ET.fromstring('<eagle><drawing><schematic><sheets><sheet><instances>'
                                        '<instance part="P1" gate="G" x="10" y="-20"><attribute name="VALUE" x="12" y="-22" rot="%s"/>'
                                        '</instance></instances></sheet></sheets></schematic></drawing></eagle>' % rot)
        kicad = ('(kicad_sch (version 20250114) (symbol (lib_id "x:y") (at 10 20 90)'
                 ' (property "Reference" "P1" (at 12 20 0)) (property "Value" "v" (at 12 22 0))))')
        text, report = field_moves(sch('R0'), sch('R90'), kicad)
        self.assertEqual(report['moved'][0]['angle'], 90.0)    # Fusion 0 = field + symbol 90 (mod 180)
        prop = [p for p in sexpr.child(sexpr.parse(text), 'symbol')[1:] if isinstance(p, list) and p[:2] == ['property', 'Value']][0]
        self.assertEqual(float(sexpr.child(prop, 'at')[3]), 90.0)

    def test_board_text_mirror_is_written_forward(self):
        node = sexpr.parse('(gr_text "x" (at 1 2 90) (layer "B.SilkS") (effects (font (size 1 1)) (justify mirror)))')
        parent = ET.Element('plain')
        fusion_geometry.graphic(parent, node, lambda p: (p[0], -p[1]), '22')
        self.assertTrue(parent.find('text').get('rot').startswith('MR'))


if __name__ == '__main__':
    unittest.main()
