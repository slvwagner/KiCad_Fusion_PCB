"""Signal groups come from connection signatures; bundles are parallel offsets."""

import math
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import unittest
from unittest import mock

from kicad_fusion.autoroute import bundle, groups


class OffsetTests(unittest.TestCase):
    def test_a_straight_line_shifts_left_of_travel(self):
        self.assertEqual(bundle.offset_polyline([(0, 0), (10, 0)], 1.0), [(0, 1.0), (10, 1.0)])

    def test_a_45_degree_corner_keeps_the_pitch_on_both_legs(self):
        line = bundle.offset_polyline([(0, 0), (10, 0), (20, 10)], 0.5)
        (x0, y0), (x1, y1), (x2, y2) = line
        self.assertAlmostEqual(y0, 0.5)
        # the second leg sits 0.5 from the original diagonal
        dist = abs((x2 - 10) - (y2 - 0)) / math.sqrt(2)
        self.assertAlmostEqual(dist, 0.5, places=6)
        self.assertAlmostEqual(abs((x1 - 10) - y1) / math.sqrt(2), 0.5, places=6)

    def test_an_off_angle_leg_becomes_straight_plus_45(self):
        self.assertEqual(bundle.octilinear([(0, 0), (10, 4)]), [(0, 0), (6, 0), (10, 4)])
        blocked_first = lambda a, b: not (a == (0, 0) and b == (6, 0))
        self.assertEqual(bundle.octilinear([(0, 0), (10, 4)], blocked_first), [(0, 0), (4, 4), (10, 4)])

    def test_collinear_and_repeated_points_are_dropped(self):
        self.assertEqual(bundle._clean([(0, 0), (0, 0), (1, 0), (2, 0), (2, 1)]),
                         [(0, 0), (2, 0), (2, 1)])

    def test_the_trunk_end_clears_the_pin_box_toward_the_other_end(self):
        pins = [(0, 0), (0, 2.54), (0, 5.08)]
        x, y = bundle._trunk_end(pins, (100, 2.54), half=1.0, margin=1.0, pad_reach=1.0)
        self.assertAlmostEqual(y, 2.54)
        self.assertAlmostEqual(x, 3.0)

    def test_a_pin_row_is_left_at_right_angles_even_on_a_diagonal_corridor(self):
        row = [(84, -41.5), (88, -41.5), (98, -41.5)]      # far end lies down-left
        x, y = bundle._trunk_end(row, (13, -12), half=0.9, margin=1.0, pad_reach=1.0)
        self.assertAlmostEqual(x, sum(p[0] for p in row) / 3)
        self.assertAlmostEqual(y, -41.5 + 2.9)


class GroupTests(unittest.TestCase):
    PADS = {
        'A0': [('J1', '1', 0, 0), ('U1', '5', 50, 0)],
        'A1': [('J1', '2', 0, 2), ('U1', '6', 50, 2)],
        'A2': [('J1', '3', 0, 4), ('U1', '7', 50, 4)],
        'GND': [('J1', '9', 0, 9), ('U1', '9', 50, 9)],
        'LED': [('U1', '1', 50, 20), ('D1', '1', 60, 20)],
    }

    def test_a_group_is_a_shared_component_set_never_a_name(self):
        with mock.patch.object(groups, 'pads_by_net', return_value=self.PADS), \
                mock.patch.object(groups.stack, 'ground_nets', return_value=['GND']):
            found = groups.find('board', {})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['refs'], ['J1', 'U1'])
        self.assertEqual(found[0]['nets'], ['A0', 'A1', 'A2'])
        self.assertEqual(found[0]['corridor']['length_mm'], 50.0)

    def test_order_follows_the_pins_across_the_corridor(self):
        pads = dict(self.PADS, A1=[('J1', '2', 0, 6), ('U1', '6', 50, 6)])
        with mock.patch.object(groups, 'pads_by_net', return_value=pads), \
                mock.patch.object(groups.stack, 'ground_nets', return_value=['GND']):
            found = groups.find('board', {})
        self.assertEqual(found[0]['order'][1], 'A2')


if __name__ == '__main__':
    unittest.main()


class OutlineArcTests(unittest.TestCase):
    def test_a_rounded_corner_closes_the_outline(self):
        from kicad_fusion.autoroute import maze
        pts = maze._arc_points((74, -14), (74.585786, -15.414214), (76, -16))
        self.assertEqual(pts[0], (74, -14))
        self.assertEqual(pts[-1], (76, -16))
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x - 76, y + 14), 2.0, places=4)

    def test_an_edge_circle_is_a_closed_ring(self):
        from kicad_fusion.autoroute import maze
        from kicad_fusion.ir.sexpr import parse
        node = parse('(gr_circle (center 0 0) (end 2 0) (layer "Edge.Cuts"))')
        segs = maze._edge_segments('gr_circle', node)
        self.assertAlmostEqual(segs[0][0][0], segs[-1][1][0])
        self.assertTrue(maze._inside_poly_outlines((0.5, 0.1), segs))
        self.assertFalse(maze._inside_poly_outlines((3, 0), segs))


class WrittenNetTests(unittest.TestCase):
    BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (gr_line (start 0 0) (end 20 0) (layer "Edge.Cuts"))
  (gr_line (start 20 0) (end 20 20) (layer "Edge.Cuts"))
  (gr_line (start 20 20) (end 0 20) (layer "Edge.Cuts"))
  (gr_line (start 0 20) (end 0 0) (layer "Edge.Cuts"))
  (footprint "R" (at 5 10) (property "Reference" "R1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "SIG")))
)'''

    def test_a_written_track_stays_its_own_net_after_reparsing(self):
        from kicad_fusion.autoroute import maze
        from kicad_fusion.ir.sexpr import dumps, parse
        p = maze.Profile(track_width=0.2, clearance=0.2, hole_clearance=0.2,
                         drill_clearance=0.2, via_drill=0.3, via_diameter=0.6)
        tree = parse(self.BOARD)
        model = maze.BoardModel(tree, {'Default': p})
        model.write_route(tree, maze.Route(paths=[('F.Cu', [(5, 10), (15, 10)])], vias=[]), 'SIG', 0.2)
        again = maze.BoardModel(parse(dumps(tree)), {'Default': p})
        self.assertEqual({t.net for t in again.tracks}, {'SIG'})
        self.assertTrue(again.point_clear('SIG', 'F.Cu', 15, 10, 0.2))
        self.assertFalse(again.point_clear('OTHER', 'F.Cu', 15, 10, 0.2))


class StaircaseTests(unittest.TestCase):
    ROW = {'p84': (84, -41.5), 'p90': (90, -41.5), 'p98': (98, -41.5)}

    def test_a_row_beside_the_bundle_is_a_staircase(self):
        centre = [(99, -37), (40, -37)]            # bundle below the row, heading -x
        self.assertEqual(bundle.exit_kind(centre, self.ROW), 'staircase')
        offsets = bundle.assign(centre, self.ROW, 0.3)
        # furthest along (-x) is p84: nearest the row
        row_side = 1                               # the row is left of travel
        ranked = sorted(offsets, key=lambda k: -offsets[k] * row_side)
        self.assertEqual(ranked, ['p84', 'p90', 'p98'])

    def test_a_row_across_the_bundle_is_a_square_exit(self):
        centre = [(91, -35), (91, -20)]            # bundle leaves straight down
        self.assertEqual(bundle.exit_kind(centre, self.ROW), 'square')
        offsets = bundle.assign(centre, self.ROW, 0.3)
        self.assertEqual(sorted(offsets, key=offsets.get), ['p98', 'p90', 'p84'])

    def test_a_staircase_line_starts_under_its_pin(self):
        line = [(99, -37), (40, -37), (20, -17)]
        self.assertEqual(bundle.trim_to_pin(line, (90, -41.5), at_start=True)[0], (90, -37))
        self.assertEqual(bundle.trim_to_pin(line, (101, -41.5), at_start=True)[0], (101, -37))
        # an extension that is not clear is not made; shortening needs no check
        self.assertEqual(bundle.trim_to_pin(line, (101, -41.5), True, clear=lambda a, b: False)[0],
                         (99, -37))
        self.assertEqual(bundle.trim_to_pin(line, (90, -41.5), True, clear=lambda a, b: False)[0],
                         (90, -37))


class SeriesTests(unittest.TestCase):
    PADS = {
        'D0_A': [('U1', '1', 0, 0), ('R1', '1', 10, 0)],
        'D0_B': [('R1', '2', 12, 0), ('J1', '1', 40, 0)],
        'D1_A': [('U1', '2', 0, 2), ('R2', '1', 10, 2)],
        'D1_B': [('R2', '2', 12, 2), ('J1', '2', 40, 2)],
        'RAIL': [(r, '9', 0, 9) for r in ('U1', 'U2', 'U3', 'U4', 'U5', 'U6', 'U7')],
    }

    def test_series_parts_are_seen_through_and_rails_are_not_signals(self):
        with mock.patch.object(groups.stack, 'ground_nets', return_value=[]):
            plain = groups.find('b', {}, nets=self.PADS)
            joined = groups.find('b', {}, nets=self.PADS, through_series=True)
        self.assertEqual(plain, [])            # each net has its own resistor: no group
        self.assertNotIn('RAIL', [n for g in plain for n in g['nets']])
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0]['refs'], ['J1', 'U1'])
        self.assertEqual(joined[0]['series'], ['R1', 'R2'])
        self.assertEqual(joined[0]['signals'], [['D0_A', 'D0_B'], ['D1_A', 'D1_B']])

    def test_a_two_pin_connector_to_one_device_is_not_a_series_part(self):
        pads = {'COM': [('J8', '1', 0, 0), ('U18', '3', 9, 0)],
                'NO': [('J8', '2', 0, 2), ('U18', '4', 9, 2)]}
        with mock.patch.object(groups.stack, 'ground_nets', return_value=[]):
            joined = groups.find('b', {}, nets=pads, through_series=True)
        self.assertEqual(joined[0]['nets'], ['COM', 'NO'])
        self.assertNotIn('series', joined[0])


class GeneralizationTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from test_routing_stack import BOARD
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.board = Path(tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def test_plane_layers_are_never_bundle_layers(self):
        from kicad_fusion.autoroute import stack
        self.assertEqual(stack.plane_layers(self.board), ['In2.Cu'])
        self.assertNotIn('In2.Cu', bundle.bundle_layers(self.board, {}))
        self.assertEqual(bundle.bundle_layers(self.board, {'layer_order': ['bottom']})[0], 'B.Cu')

    def test_budgets_are_profile_preferences(self):
        self.assertEqual(bundle.options({})['min_size'], 3)
        self.assertEqual(bundle.options({'bundle': True}), bundle.OPTIONS)
        self.assertEqual(bundle.options({'bundle': {'wide_fanout_seconds': 5}})['wide_fanout_seconds'], 5)
        with self.assertRaises(Exception):
            bundle.options({'bundle': {'clearance': 0.1}})       # rules are not options


class RuleDefaultTests(unittest.TestCase):
    def test_an_omitted_rule_takes_kicads_own_default_and_says_so(self):
        import json, tempfile
        from kicad_fusion.autoroute import campaign
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text('(kicad_pcb)', encoding='utf-8')
            board.with_suffix('.kicad_pro').write_text(json.dumps({
                'board': {'design_settings': {'rules': {'min_clearance': 0.125,
                                                        'min_copper_edge_clearance': 1.016,
                                                        'min_hole_to_hole': 0.1524}}},
                'net_settings': {'classes': [{'name': 'Default', 'track_width': 0.2,
                                              'clearance': 0.2, 'via_diameter': 0.6,
                                              'via_drill': 0.3}]}}), encoding='utf-8')
            rules = campaign.project_rules(board)
        self.assertEqual(rules['hole_clearance'], 0.25)          # KiCad's DEFAULT_HOLECLEARANCE
        self.assertEqual(rules['hole_to_hole'], 0.1524)          # stated wins
        self.assertEqual(rules['defaulted'], ['min_hole_clearance'])


class ChamferTests(unittest.TestCase):
    def test_a_right_angle_becomes_two_45_degree_bends(self):
        pts = bundle.chamfer([(0, 0), (10, 0), (10, 10)], 2.0)
        self.assertEqual(pts, [(0, 0), (8.0, 0.0), (10.0, 2.0), (10, 10)])

    def test_a_45_degree_bend_is_left_alone(self):
        self.assertEqual(bundle.chamfer([(0, 0), (10, 0), (20, 10)], 2.0), [(0, 0), (10, 0), (20, 10)])

    def test_a_blocked_chamfer_keeps_the_corner(self):
        self.assertEqual(bundle.chamfer([(0, 0), (10, 0), (10, 10)], 2.0, lambda a, b: False),
                         [(0, 0), (10, 0), (10, 10)])


class EscapeViaTests(unittest.TestCase):
    def test_an_escaped_pin_reaches_every_layer_through_its_via(self):
        from kicad_fusion.autoroute import maze
        pad = maze.Pad(net='N', layers=frozenset({'F.Cu'}), x=0, y=0, size_x=0.4, size_y=0.4,
                       rot=0, shape='roundrect', rratio=0.5, drill_r=0, label='U3.G11')
        model = mock.Mock(pads=[pad], vias=[maze.Via(net='N', x=0.4, y=-0.4, radius=0.2, drill_r=0.1),
                                            maze.Via(net='X', x=0.4, y=0.4, radius=0.2, drill_r=0.1)])
        self.assertEqual(len(bundle.escape_vias(model, pad)), 1)
        group = {'order': ['N'], 'refs': ['U3']}
        self.assertEqual(bundle._pin_layers_first(model, group, ['F.Cu', 'In1.Cu', 'B.Cu']),
                         ['F.Cu', 'In1.Cu', 'B.Cu'])
        model.vias = []
        self.assertEqual(bundle._pin_layers_first(model, group, ['B.Cu', 'F.Cu']), ['F.Cu', 'B.Cu'])
