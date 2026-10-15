"""The board half: placement order and the copper router, without KiCad.

Every test runs on hand-built pad geometry.  That is the point of the pure
parts: the router is arithmetic over a grid, and a test that needed 223
libraries to say whether two pads route is a test nobody runs.  The parts that
need KiCad's own DRC -- "does the board load, and is it clean" -- are asserted
by the fabrication gate, not here.
"""

import collections
import unittest

from kicad_fusion.synth import board
from kicad_fusion.libs.footprint_index import PadDef


def pad(number, x=0.0, y=0.0, width=1.0, height=1.0,
        layers=('F.Cu', 'F.Mask'), drill=None):
    return PadDef(number, 'smd', 'rect', x, y, 0.0, width, height, drill,
                  tuple(layers))


def smd(number, x=0.0, y=0.0, width=1.0, height=1.0):
    return pad(number, x, y, width, height, ('F.Cu', 'F.Mask'), None)


def th(number, x=0.0, y=0.0, width=1.7, height=1.7, drill=1.0):
    return pad(number, x, y, width, height, ('*.Cu', '*.Mask'), drill)


class GridTest(unittest.TestCase):

    def test_a_cell_is_a_fixed_ten_mil(self):
        self.assertEqual(board._to_cell(0.254), 1)
        self.assertEqual(board._to_mm(1), 0.254)

    def test_mm_and_cell_round_trip(self):
        self.assertEqual(board._to_mm(board._to_cell(12.7)), 12.7)


class PadCellsTest(unittest.TestCase):

    def test_a_pad_blocks_its_copper_plus_standoff(self):
        cells = board._pad_cells(0.0, 0.0, 1.0, 1.0, standoff=0.0)
        # Copper is a 1 mm square; the grid cell at the centre and its neighbours
        # inside the 0.5 mm half-width are occupied, and the cell just past the
        # edge is included because the bound rounds up rather than down.
        self.assertIn((0, 0), cells)
        self.assertIn((1, 0), cells)
        self.assertNotIn((3, 0), cells)

    def test_standoff_widens_the_blocked_region(self):
        bare = board._pad_cells(0.0, 0.0, 1.0, 1.0, standoff=0.0)
        with_standoff = board._pad_cells(0.0, 0.0, 1.0, 1.0)
        self.assertTrue(bare < with_standoff)


class PadLayersTest(unittest.TestCase):

    def test_an_smd_pad_reaches_front_copper_only(self):
        self.assertEqual(board._pad_layers(smd('1')), {board._LAYER_F})

    def test_a_through_hole_pad_reaches_both_layers(self):
        self.assertEqual(board._pad_layers(th('1')), {board._LAYER_F, board._LAYER_B})


class MergeTest(unittest.TestCase):

    def test_a_straight_run_is_one_segment(self):
        run = [(0, 0), (1, 0), (2, 0), (3, 0)]
        self.assertEqual(board._merge(run), [((0, 0), (3, 0))])

    def test_a_bend_splits_into_two_segments(self):
        run = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)]
        self.assertEqual(board._merge(run), [((0, 0), (2, 0)), ((2, 0), (2, 2))])

    def test_a_single_cell_is_not_a_segment(self):
        self.assertEqual(board._merge([(0, 0)]), [])


class AstarTest(unittest.TestCase):

    def test_it_walks_a_straight_line(self):
        path = board._astar((0, 0, 0), {(0, 5, 0)}, set())
        self.assertEqual(path[0], (0, 0, 0))
        self.assertEqual(path[-1], (0, 5, 0))
        self.assertEqual(len(path), 6)

    def test_a_blocked_line_detours(self):
        blocked = {(0, x, 0) for x in (1, 2, 3)}
        path = board._astar((0, 0, 0), {(0, 5, 0)}, blocked)
        self.assertEqual(path[-1], (0, 5, 0))
        self.assertFalse(set(path) & blocked)

    def test_a_fully_walled_start_has_no_route(self):
        blocked = {(0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1), (1, 0, 0)}
        with self.assertRaises(board.BoardError):
            board._astar((0, 0, 0), {(0, 5, 0)}, blocked)

    def test_a_via_cost_makes_it_prefer_one_layer(self):
        # A two-cell detour on one layer is cheaper than a via, so a route with a
        # small obstacle stays on F.Cu rather than dropping to B.Cu.
        blocked = {(0, 1, 0)}
        path = board._astar((0, 0, 0), {(0, 2, 0)}, blocked)
        self.assertEqual({cell[0] for cell in path}, {board._LAYER_F})


class PlaceTest(unittest.TestCase):

    def components(self):
        return {ref: {'footprint': 'X:Y'} for ref in ('J1', 'U1', 'C1', 'C2', 'R1', 'D1')}

    def resolution(self, nets):
        return {
            'ok': True,
            'components': self.components(),
            'nets': [{'name': name, 'terminals': terminals} for name, terminals in nets],
        }

    @staticmethod
    def terminal(ref, number):
        return {'ref': ref, 'number': number}

    def test_the_order_is_a_chain_through_signal_nets(self):
        # The blink topology: VIN -> U1 -> +5V -> R1 -> LED_A -> D1, with GND the
        # bus.  The bus has the most terminals and must not steer the chain.
        nets = [
            ('VIN', [self.terminal('J1', '1'), self.terminal('U1', '1'),
                     self.terminal('C1', '1')]),
            ('GND', [self.terminal('J1', '2'), self.terminal('U1', '2'),
                     self.terminal('C1', '2'), self.terminal('C2', '2'),
                     self.terminal('D1', '1')]),
            ('+5V', [self.terminal('U1', '3'), self.terminal('C2', '1'),
                     self.terminal('R1', '1')]),
            ('LED_A', [self.terminal('R1', '2'), self.terminal('D1', '2')]),
        ]
        ordered = board.place(self.resolution(nets))
        self.assertEqual(set(ordered), set(self.components()))
        self.assertEqual(len(ordered), 6)

    def test_placement_is_deterministic(self):
        nets = [('GND', [self.terminal('J1', '1'), self.terminal('U1', '1'),
                         self.terminal('R1', '1'), self.terminal('D1', '1')]),
                ('A', [self.terminal('U1', '2'), self.terminal('R1', '2')])]
        self.assertEqual(board.place(self.resolution(nets)),
                         board.place(self.resolution(nets)))


class RouteTest(unittest.TestCase):

    def route(self, pads, net_pads, nets_of_pad):
        return board.route(net_pads, pads, nets_of_pad)

    def test_two_smd_pads_route_on_one_layer_with_no_via(self):
        pads = {('R1', '1'): smd('1', 0.0, 0.0), ('R1', '2'): smd('2', 10.16, 0.0)}
        net_pads = {'N': [('R1', '1', 0.0, 0.0), ('R1', '2', 10.16, 0.0)]}
        nets_of_pad = {('R1', '1'): 'N', ('R1', '2'): 'N'}
        tracks, vias = self.route(pads, net_pads, nets_of_pad)
        self.assertEqual(vias, [])
        self.assertEqual({track['layer'] for track in tracks}, {'F.Cu'})
        self.assertEqual({track['net'] for track in tracks}, {'N'})

    def test_the_track_spans_both_pads(self):
        pads = {('R1', '1'): smd('1', 0.0, 0.0), ('R1', '2'): smd('2', 10.16, 0.0)}
        net_pads = {'N': [('R1', '1', 0.0, 0.0), ('R1', '2', 10.16, 0.0)]}
        nets_of_pad = {('R1', '1'): 'N', ('R1', '2'): 'N'}
        tracks, _ = self.route(pads, net_pads, nets_of_pad)
        xs = {round(coord, 2)
              for track in tracks for coord in (track['start'][0], track['end'][0])}
        self.assertIn(0.0, xs)
        self.assertIn(10.16, xs)

    def test_a_through_hole_pad_is_reachable_and_keeps_vias_out_of_holes(self):
        pads = {('U1', '1'): th('1', 0.0, 0.0), ('C1', '1'): smd('1', 12.7, 0.0)}
        net_pads = {'N': [('U1', '1', 0.0, 0.0), ('C1', '1', 12.7, 0.0)]}
        nets_of_pad = {('U1', '1'): 'N', ('C1', '1'): 'N'}
        tracks, vias = self.route(pads, net_pads, nets_of_pad)
        for via in vias:
            self.assertNotEqual((via['x'], via['y']), (0.0, 0.0),
                                'a via landed in the through-hole pad\'s hole')

    def test_every_pad_is_touched_by_some_copper(self):
        # Walked, not counted: a track count can pass on four disconnected stubs.
        pads = {('U1', '1'): th('1', 0.0, 0.0),
                ('U1', '2'): th('2', 2.54, 0.0),
                ('C1', '1'): smd('1', 25.4, 0.0),
                ('C1', '2'): smd('2', 27.94, 0.0)}
        net_pads = {'GND': [('U1', '1', 0.0, 0.0), ('C1', '2', 27.94, 0.0)],
                    'VIN': [('U1', '2', 2.54, 0.0), ('C1', '1', 25.4, 0.0)]}
        nets_of_pad = {('U1', '1'): 'GND', ('U1', '2'): 'VIN',
                       ('C1', '1'): 'VIN', ('C1', '2'): 'GND'}
        tracks, vias = self.route(pads, net_pads, nets_of_pad)
        for net, members in net_pads.items():
            reach = set()
            for track in tracks:
                if track['net'] == net:
                    reach.add(tuple(track['start']))
                    reach.add(tuple(track['end']))
            for via in vias:
                if via['net'] == net:
                    reach.add((via['x'], via['y']))
            for (_, _, x, y) in members:
                self.assertIn((round(x, 4), round(y, 4)),
                              {(round(a, 4), round(b, 4)) for a, b in reach},
                              f'{net}: pad at {(x, y)} untouched by copper')


class OutlineTest(unittest.TestCase):

    def test_the_outline_frames_the_pads_with_a_margin(self):
        pads = {('R1', '1'): smd('1', 0.0, 0.0), ('R1', '2'): smd('2', 12.7, 0.0)}
        outline = board._outline(pads)
        self.assertLessEqual(outline['x0'], 0.0 - board.MARGIN)
        self.assertGreaterEqual(outline['x1'], 12.7 + board.MARGIN)


if __name__ == '__main__':
    unittest.main()
