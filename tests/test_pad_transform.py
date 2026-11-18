"""Pads land where KiCad puts them: y-down rotation, absolute pad angle."""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import maze
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.verify import copper

# A part at -90 degrees, numbers from a real board; KiCad itself placed pad 8
# at (24.375, -57.4) and pad 7 at (22.1, -58.1) (its DRC report).
BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (footprint "Q" (at 23 -59.3 -90) (property "Reference" "U9")
    (pad "7" smd rect (at 1.2 0.9 270) (size 1.8 1.2) (layers "F.Cu") (net "A"))
    (pad "8" smd roundrect (at 1.9 -1.375 90) (size 0.8619 0.2736) (layers "F.Cu") (net "B")))
)'''


class PadTransformTests(unittest.TestCase):
    def test_the_engine_position_of_a_rotated_part(self):
        self.assertEqual(tuple(round(v, 4) for v in maze.pad_position(23, -59.3, -90, 1.9, -1.375)),
                         (24.375, -57.4))
        # 0 and 180 degrees are where the y-up form happened to agree
        self.assertEqual(tuple(round(v, 4) for v in maze.pad_position(10, 10, 180, 1, 2)), (9.0, 8.0))

    def test_maze_model_and_copper_reader_agree_with_the_engine(self):
        p = maze.Profile(0.2, 0.2, 0.25, 0.25, 0.3, 0.6)
        pads = {q.label: q for q in maze.BoardModel(parse(BOARD), {'Default': p}).pads}
        self.assertEqual((round(pads['U9.8'].x, 4), round(pads['U9.8'].y, 4)), (24.375, -57.4))
        self.assertEqual((round(pads['U9.7'].x, 4), round(pads['U9.7'].y, 4)), (22.1, -58.1))
        self.assertEqual(pads['U9.8'].rot, 90.0)          # the file angle is already absolute
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(BOARD, encoding='utf-8')
            read = {o['name']: o for o in copper.read_copper(board) if o['kind'] == 'pad'}
        self.assertEqual((round(read['8']['x'], 4), round(read['8']['y'], 4)), (24.375, -57.4))
        self.assertEqual(read['8']['degrees'], 90.0)


if __name__ == '__main__':
    unittest.main()


class PadShapeTests(unittest.TestCase):
    ROUND = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (footprint "BGA" (at 0 0) (property "Reference" "U3")
    (pad "A1" smd roundrect (at 0 0) (size 0.4 0.4) (layers "F.Cu") (roundrect_rratio 0.5) (net "N"))
    (pad "A2" smd oval (at 2 0) (size 1.0 0.4) (layers "F.Cu") (net "M"))
    (pad "A3" smd rect (at 4 0) (size 0.4 0.4) (layers "F.Cu") (net "K")))
)'''

    def read(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(self.ROUND, encoding='utf-8')
            return {o['name']: o for o in copper.read_copper(board) if o['kind'] == 'pad'}

    def test_the_shape_is_the_pad_lines_third_word(self):
        pads = self.read()
        self.assertEqual((pads['A1']['pad_shape'], pads['A1']['rratio']), ('roundrect', 0.5))
        self.assertEqual(pads['A2']['pad_shape'], 'oval')

    def test_a_ratio_half_roundrect_is_a_circle_and_admits_a_dogbone(self):
        from shapely.geometry import Point
        from kicad_fusion.verify.pad_anchors import pad_polygon
        pads = self.read()
        land = pad_polygon(pads['A1'])
        self.assertAlmostEqual(land.area, 3.14159 * 0.2 ** 2, places=3)
        diagonal = Point(0.4, -0.4)                      # dogbone site at 0.8 mm pitch
        self.assertGreater(land.distance(diagonal), 0.325)   # via r 0.2 + clearance 0.125
        square = pad_polygon(pads['A3'])
        self.assertLess(square.distance(Point(4.4, -0.4)), 0.325)  # a true square would refuse it
        oval = pad_polygon(pads['A2'])
        self.assertAlmostEqual(oval.bounds[2] - oval.bounds[0], 1.0, places=2)
