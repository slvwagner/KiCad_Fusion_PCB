"""DXF contours become the board outline: bulge arcs keep their side, open contours are found."""
import math
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.emit.dxf_outline import apply, read_dxf, segments
from kicad_fusion.ir.sexpr import parse, children, child

BOARD = '''(kicad_pcb (version 20241229)
  (gr_line (start 0 0) (end 10 0) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "a"))
  (gr_line (start 0 0) (end 5 5) (stroke (width 0.1) (type default)) (layer "F.SilkS") (uuid "b")))'''


def dxf(entities):
    head = '0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n'
    return head + entities + '0\nENDSEC\n0\nEOF\n'


# a closed half-disc: line from (1,0) to (-1,0), then a counter-clockwise semicircle back (bulge 1)
HALF = '0\nLWPOLYLINE\n90\n2\n70\n1\n10\n-1\n20\n0\n42\n1\n10\n1\n20\n0\n42\n0\n'


class DxfOutlineTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'd.dxf'; p.write_text(text)
            return read_dxf(p)

    def test_bulge_arc_lies_on_the_correct_side(self):
        units, ents = self.load(dxf(HALF))
        segs = list(segments(ents[0]))
        arc = [s for s in segs if s[0] == 'arc'][0]
        # from (-1,0) to (1,0) counter-clockwise passes below the x axis, through (0,-1)
        self.assertAlmostEqual(arc[2][0], 0.0); self.assertAlmostEqual(arc[2][1], -1.0)

    def test_outline_replaced_flipped_and_reported(self):
        units, ents = self.load(dxf(HALF))
        text, report = apply(BOARD, units, ents, offset=(10, 20))
        tree = parse(text)
        edge = [n for t in ('gr_line', 'gr_arc') for n in children(tree, t) if str(child(n, 'layer')[1]) == 'Edge.Cuts']
        self.assertEqual(report['removed_edge_graphics'], 1)
        self.assertEqual(report['written'], {'arc': 1, 'line': 1})
        self.assertEqual((report['closed_contours'], report['open_contours']), (1, 0))
        arc = [n for n in edge if n[0] == 'gr_arc'][0]
        self.assertEqual([float(v) for v in child(arc, 'mid')[1:]], [10.0, 21.0])   # y flipped, then offset
        self.assertEqual(len([n for n in children(tree, 'gr_line') if str(child(n, 'layer')[1]) == 'F.SilkS']), 1)

    def test_open_contour_and_wrong_units_are_findings(self):
        units, ents = self.load(dxf('0\nLINE\n10\n0\n20\n0\n11\n5\n21\n0\n'))
        self.assertEqual(apply(BOARD, units, ents)[1]['open_contours'], 1)
        with self.assertRaisesRegex(ValueError, 'not millimetres'):
            apply(BOARD, 1, ents)


    def test_fusion_outline_rewrites_cache_and_drops_sketch_link(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.fusion_outline import contour_elements, replace_outline
        board = ('<eagle><drawing><board><plain><wire x1="0" y1="0" x2="9" y2="0" width="0" layer="20"/></plain>'
                 '<sketches><sketch type="outline" name="Outline" refkey="1" constrained="yes"/></sketches>'
                 '<boardshape><polygonoutlinesegments><vertex x="0" y="0"/></polygonoutlinesegments></boardshape>'
                 '</board></drawing></eagle>')
        units, ents = self.load(dxf(HALF))
        out, removed, cache = replace_outline(board, contour_elements(ents)[0])
        root = ET.fromstring(out)
        self.assertEqual((removed, cache['sketch_link']), (1, 'dropped'))
        self.assertIsNone(root.find('drawing/board/sketches'))
        pts = [(float(v.get('x')), float(v.get('y'))) for v in root.iter('vertex')][:-1]
        area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])) / 2
        self.assertAlmostEqual(area, math.pi / 2, places=2)   # half-disc, counter-clockwise


if __name__ == '__main__':
    unittest.main()
