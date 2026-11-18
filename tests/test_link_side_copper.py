"""The maze closer may tap a side's copper anywhere and keeps ground spoke corridors."""

import unittest

from kicad_fusion.autoroute import links, maze
from kicad_fusion.ir.sexpr import parse

BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (net 0 "") (net 1 "P") (net 2 "GND")
  (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts"))
  (gr_line (start 40 0) (end 40 20) (layer "Edge.Cuts"))
  (gr_line (start 40 20) (end 0 20) (layer "Edge.Cuts"))
  (gr_line (start 0 20) (end 0 0) (layer "Edge.Cuts"))
  (footprint "C" (at 5 10) (property "Reference" "J1")
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1) (layers "*.Cu") (net 1 "P"))
    (pad "2" thru_hole circle (at 0 3) (size 1.7 1.7) (drill 1) (layers "*.Cu") (net 2 "GND")))
  (segment (start 5 10) (end 15 10) (width 0.5) (layer "B.Cu") (net 1))
  (segment (start 15 10) (end 15 4) (width 0.5) (layer "B.Cu") (net 1))
  (segment (start 30 10) (end 35 10) (width 0.5) (layer "B.Cu") (net 1))
)'''


def model():
    p = maze.Profile(track_width=0.25, clearance=0.2, hole_clearance=0.25,
                     drill_clearance=0.25, via_drill=0.3, via_diameter=0.6)
    return maze.BoardModel(parse(BOARD), {'Default': p})


class SideCopperTests(unittest.TestCase):
    def test_the_whole_connected_track_is_offered_not_the_other_side(self):
        end = {'x': 15.0, 'y': 4.0, 'description': 'Track [P] on B.Cu, length 6 mm'}
        points = links._side_copper(model(), 'P', end)
        xs = {round(t.x, 1) for t in points}
        self.assertIn(5.0, xs)            # along the first track, back to the pad
        self.assertIn(15.0, xs)
        self.assertNotIn(35.0, xs)        # the other side's copper is not this side
        self.assertTrue(all(t.layer == 'B.Cu' for t in points))

    def test_a_track_end_offers_the_pad_beside_it(self):
        end = {'x': 6.0, 'y': 10.0, 'description': 'Track [P] on B.Cu, length 10 mm'}
        pads = links._nearby_pads(model(), 'P', end, ['F.Cu', 'B.Cu'])
        self.assertEqual({(t.layer, round(t.x, 1)) for t in pads}, {('F.Cu', 5.0), ('B.Cu', 5.0)})
        pad_end = dict(end, description='PTH pad 1 [P] of J1')
        self.assertEqual(links._nearby_pads(model(), 'P', pad_end, ['F.Cu', 'B.Cu']), [])

    def test_ground_pads_get_a_spoke_corridor_ring(self):
        m = model()
        rings = links.spoke_rings(m, {'GND'}, 0.8)
        self.assertEqual(len(rings), 1)
        m.keepouts.extend(rings)
        self.assertFalse(m.point_clear('P', 'F.Cu', 5.0, 14.4, 0.25))   # inside the ring
        self.assertTrue(m.point_clear('P', 'F.Cu', 5.0, 15.8, 0.25))    # outside it


if __name__ == '__main__':
    unittest.main()


class OctilinearRouteTests(unittest.TestCase):
    def test_a_maze_route_runs_at_0_45_90_degrees(self):
        import math
        m = model()
        a = maze.Terminal(20.0, 15.0, 'F.Cu', None, 0.125)
        b = maze.Terminal(31.0, 18.0, 'F.Cu', None, 0.125)
        route, diag = maze.connect(m, 'P', [a], [b], step=0.25, layers=['F.Cu'])
        self.assertIsNotNone(route, diag)
        for _layer, pts in route.paths:
            for p, q in zip(pts, pts[1:]):
                angle = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])) % 45
                self.assertTrue(angle < 0.01 or angle > 44.99, (p, q))
