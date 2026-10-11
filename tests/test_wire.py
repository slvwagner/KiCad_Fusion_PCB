"""synth/wire.py: the wiring search, and the one distinction it turns on.

Two wires may share a cell and *cross*; they may not share a cell and run the *same
way*.  KiCad joins them in the second case and not the first, so that single
distinction is the difference between a routed sheet and a shorted one -- and it is
the thing every test here is really about.  The rest guard the two ways the search
went wrong while it was being written, both of which produced a sheet that loaded and
a netlist that was missing pins.
"""

import unittest

from kicad_fusion.synth import wire

A = 'A'


def pins(*specs):
    """``pins(('R1.1', (25.4, 25.4), (0, 1)), ...)`` -> the router's pin records."""
    return [{'key': key, 'ref': key.split('.')[0], 'pin': key.split('.')[1],
             'at': at, 'out': out,
             'end': (at[0] + out[0] * wire.LAUNCH * 1.27,
                     at[1] + out[1] * wire.LAUNCH * 1.27)}
            for key, at, out in specs]


WIDE = (0, 0, 200, 200)


class CellTest(unittest.TestCase):

    def test_millimetres_and_cells_round_trip(self):
        self.assertEqual(wire.to_cell(25.4), 20)
        self.assertEqual(wire.to_mm(20), 25.4)
        for cell in (0, 1, 20, 233):
            self.assertEqual(wire.to_cell(wire.to_mm(cell)), cell)

    def test_a_cell_segment_lists_its_cells_and_marks_the_ends(self):
        cells = wire._cells(((20, 20), (20, 22)))
        self.assertEqual(cells, [((20, 20), True), ((20, 21), False),
                                  ((20, 22), True)])

    def test_a_diagonal_is_refused_rather_than_silently_walked(self):
        with self.assertRaises(wire.WireError):
            wire._cells(((20, 20), (21, 21)))


class ShortTest(unittest.TestCase):
    """The rule, on its own, without the search that produces the wires."""

    def test_two_wires_crossing_at_right_angles_are_not_a_short(self):
        # The load-bearing case.  Forbidding this would make most nets unroutable.
        crossing = (('A', ((10, 10), (10, 20))),)
        other = (('B', ((5, 15), (15, 15))),)
        self.assertIsNone(wire.first_short(crossing, other))

    def test_a_wire_ending_on_another_net_is_a_short(self):
        # A T-connection: KiCad turns this into a real junction dot.
        ending = (('A', ((10, 10), (10, 15))),)
        other = (('B', ((5, 15), (15, 15))),)
        self.assertIn('share a point where a wire ends', wire.first_short(ending, other))

    def test_two_wires_running_along_each_other_are_a_short(self):
        # There is no separate rule for this, and there does not need to be: the
        # overlap of two collinear segments always contains an endpoint of one of them,
        # so the endpoint rule catches it.  Asserted anyway, because "the other rule
        # covers it" is the kind of reasoning that is wrong in a way only a test finds.
        overlapping = (('A', ((10, 10), (10, 20))),)
        other = (('B', ((10, 15), (10, 25))),)
        self.assertIn('share a point where a wire ends', wire.first_short(overlapping, other))

    def test_the_same_net_may_do_any_of_it(self):
        ours = (('A', ((10, 10), (10, 20))),)
        theirs = (('A', ((10, 15), (10, 25))), ('A', ((5, 15), (15, 15))))
        self.assertIsNone(wire.first_short(ours, theirs))

    def test_touching_end_to_end_on_one_net_is_not_a_short(self):
        ours = (('A', ((10, 10), (10, 15))),)
        theirs = (('A', ((10, 15), (10, 20))),)
        self.assertIsNone(wire.first_short(ours, theirs))

    def test_wires_that_do_not_meet_are_not_a_short(self):
        ours = (('A', ((10, 10), (10, 20))),)
        theirs = (('B', ((20, 10), (20, 20))),)
        self.assertIsNone(wire.first_short(ours, theirs))


class RouteTest(unittest.TestCase):

    def test_two_pins_on_one_row_are_joined_and_nothing_dangles(self):
        found = wire.route([{'name': A, 'pins': pins(
            ('R1.1', (25.4, 25.4), (0, -1)), ('R2.1', (76.2, 25.4), (0, -1)))}],
            set(), WIDE)
        self.assertEqual(found['routed'], [A])
        self.assertEqual(found['unrouted'], [])
        joined = {}
        degree = {}
        for _, (a, b) in found['wires']:
            joined.setdefault(a, set()).add(b)
            joined.setdefault(b, set()).add(a)
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        self.assertIn((20, 20), degree, 'the wire must start on the pin landing')
        self.assertIn((60, 20), degree, 'the wire must reach the other pin')
        ends = sorted(p for p, count in degree.items() if count == 1)
        self.assertEqual(ends, [(20, 20), (60, 20)],
                         'the only wire ends should be the two pins')

    def test_a_junction_is_only_where_three_wires_meet(self):
        # Three pins: the tree has to branch somewhere.  A corner is a bend, nota
        # junction, and reporting one puts a dot on every bend of every net.
        found = wire.route([{'name': A, 'pins': pins(
            ('R1.1', (25.4, 25.4), (0, -1)),
            ('R2.1', (76.2, 25.4), (0, -1)),
            ('R3.1', (50.8, 50.8), (0, -1)))}], set(), WIDE)
        self.assertEqual(found['routed'], [A])
        self.assertEqual(len(found['junctions']), 1)
        degree = {}
        for _, (a, b) in found['wires']:
            for point in (a, b):
                degree[point] = degree.get(point, 0) + 1
        for point in found['junctions']:
            self.assertGreater(degree.get(point, 0), 2,
                               'a junction must be where three or more wires meet')

    def test_a_net_walled_off_by_a_blocked_region_is_reported_not_half_drawn(self):
        # A solid wall between the two pins, and no way round inside the bounds.
        wall = {(x, y) for x in range(30, 32) for y in range(0, 200)}
        found = wire.route([{'name': A, 'pins': pins(
            ('R1.1', (25.4, 25.4), (0, -1)), ('R2.1', (76.2, 25.4), (0, -1)))}],
            wall, (0, 0, 100, 100))
        self.assertEqual(found['routed'], [])
        self.assertEqual([entry['net'] for entry in found['unrouted']], [A])
        self.assertEqual(found['wires'], [], 'a refused net contributes no wires')

    def test_a_one_pin_net_is_named_rather_than_skipped(self):
        # Nothing to route to -- but a pin with neither a wire nor a name is simply
        # unconnected, so it has to fall back rather than be passed over.
        found = wire.route([{'name': A, 'pins': pins(('R1.1', (25.4, 25.4), (0, -1)))}],
                           set(), WIDE)
        self.assertEqual([entry['net'] for entry in found['unrouted']], [A])

    def test_the_same_input_routes_the_same_way(self):
        nets = [{'name': A, 'pins': pins(('R1.1', (25.4, 25.4), (0, -1)),
                                         ('R2.1', (76.2, 25.4), (0, -1)))},
                {'name': 'B', 'pins': pins(('R1.2', (25.4, 30.48), (0, 1)),
                                           ('R2.2', (76.2, 30.48), (0, 1)))}]
        self.assertEqual(wire.route(nets, set(), WIDE), wire.route(nets, set(), WIDE))

    def test_two_nets_are_not_laid_along_the_same_cells(self):
        # The two nets run in parallel, close enough that a lazy router would put the
        # second on top of the first.
        found = wire.route(
            [{'name': A, 'pins': pins(('R1.1', (25.4, 25.4), (0, -1)),
                                      ('R2.1', (76.2, 25.4), (0, -1)))},
             {'name': 'B', 'pins': pins(('R1.2', (25.4, 26.67), (0, 1)),
                                        ('R2.2', (76.2, 26.67), (0, 1)))}],
            set(), WIDE)
        self.assertEqual(sorted(found['routed']), [A, 'B'])
        clash = wire.first_short([(name, segment) for name, segment in found['wires']
                                  if name == A],
                                 [(name, segment) for name, segment in found['wires']
                                  if name == 'B'])
        self.assertIsNone(clash, clash)


if __name__ == '__main__':
    unittest.main()
