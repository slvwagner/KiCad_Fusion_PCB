"""synth/: partition, place, quantize and connect, without KiCad and without a library.

Every test here runs on hand-built symbol definitions.  That is the point: these
stages are arithmetic and bookkeeping, and a test that needed 223 libraries to say
whether an origin lands on the grid would be a test nobody runs.
"""

import collections
import unittest

from kicad_fusion.libs.symbol_index import PinDef, SymbolDef
from kicad_fusion.synth import connect, partition, place, quantize


def pin(number, x=0.0, y=0.0, angle=0.0, unit=1, kind='passive'):
    return PinDef(number=number, name=number, type=kind, unit=unit, hidden=False,
                  alternates=(), at=(x, y, angle), length=2.54, style='line')


def symbol(lib_id, *pins):
    name = lib_id.partition(':')[2]
    return SymbolDef(library=lib_id.partition(':')[0], name=name, lib_id=lib_id,
                     units=(1,), pins=tuple(pins), power=False, properties={},
                     node=None, property_nodes=(), unit_nodes=())


def resolution(components, nets, ok=True):
    """The narrow slice of a resolution report these stages actually read."""
    return {
        'ok': ok,
        'components': {
            ref: {'ref': ref, 'unit': 1, 'rotate': 0, 'mirror': None,
                  'near': spec.get('near'), 'lib_id': spec['lib_id'],
                  'pin_numbers': [p.number for p in spec['pins']]}
            for ref, spec in components.items()},
        'nets': [{'name': name, 'supply': False, 'ok': True, 'terminals': terminals}
                 for name, terminals in nets],
    }


def terminal(ref, number, pin_token=None):
    return {'ref': ref, 'pin': pin_token or number, 'number': number}


def walk(wires, net):
    """``(adjacency, degree)`` for one net's wires, in millimetres as emitted."""
    joined = {}
    degree = collections.Counter()
    for wire in wires:
        if wire['net'] != net:
            continue
        a, b = tuple(wire['start']), tuple(wire['end'])
        joined.setdefault(a, set()).add(b)
        joined.setdefault(b, set()).add(a)
        degree[a] += 1
        degree[b] += 1
    return joined, degree


def component(joined, start):
    """The set of points reachable from ``start`` -- the connected piece it is on."""
    seen, stack = {start}, [start]
    while stack:
        for nxt in joined.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


SPEC = {'project': 'demo', 'components': [{'ref': ref} for ref in ('R1', 'R2')]}


class PartitionTest(unittest.TestCase):

    def setUp(self):
        self.components = {'R1': {'lib_id': 'Device:R', 'pins': (pin('1'), pin('2'))},
                           'R2': {'lib_id': 'Device:R', 'pins': (pin('1'), pin('2'))}}
        self.nets = [('A', [terminal('R1', '1'), terminal('R2', '1')]),
                     ('B', [terminal('R1', '2'), terminal('R2', '2')])]

    def test_one_sheet_holding_every_part_and_net(self):
        found = partition.partition(SPEC, resolution(self.components, self.nets))
        self.assertEqual(len(found['sheets']), 1)
        self.assertEqual(found['sheets'][0]['components'], ['R1', 'R2'])
        self.assertEqual([net['name'] for net in found['sheets'][0]['nets']], ['A', 'B'])

    def test_the_incidence_map_lists_a_parts_nets(self):
        found = partition.partition(SPEC, resolution(self.components, self.nets))
        self.assertEqual(found['incidence'], {'R1': ['A', 'B'], 'R2': ['A', 'B']})

    def test_a_pin_on_two_nets_is_refused(self):
        # That is a short written into the spec, and no later stage could tell it
        # apart from a mistake.
        nets = [('A', [terminal('R1', '1')]), ('B', [terminal('R1', '1')])]
        with self.assertRaises(partition.PartitionError) as caught:
            partition.partition(SPEC, resolution(self.components, nets))
        self.assertIn('on two nets', str(caught.exception))

    def test_a_terminal_with_no_pin_number_is_refused(self):
        nets = [('A', [{'ref': 'R1', 'pin': 'nosuch', 'number': None}])]
        with self.assertRaises(partition.PartitionError) as caught:
            partition.partition(SPEC, resolution(self.components, nets))
        self.assertIn('no pin number', str(caught.exception))

    def test_an_unresolved_spec_is_refused_rather_than_emptily_partitioned(self):
        with self.assertRaises(partition.PartitionError):
            partition.partition(SPEC, resolution(self.components, self.nets, ok=False))


class PlaceTest(unittest.TestCase):

    def setUp(self):
        self.components = {ref: {'lib_id': 'Device:R', 'pins': (pin('1'),)}
                           for ref in ('R1', 'R2', 'U1', 'C1')}
        self.nets = [('A', [terminal('R1', '1')])]

    def test_placement_is_deterministic(self):
        found = resolution(self.components, self.nets)
        self.assertEqual(place.place(partition.partition(SPEC, found), found),
                         place.place(partition.partition(SPEC, found), found))

    def test_every_origin_lands_on_the_connection_grid(self):
        found = resolution(self.components, self.nets)
        placed = place.place(partition.partition(SPEC, found), found)
        for ref, spot in placed.items():
            self.assertTrue(quantize.on_grid(spot['x']), f'{ref} x off-grid')
            self.assertTrue(quantize.on_grid(spot['y']), f'{ref} y off-grid')

    def test_a_part_asking_to_sit_near_another_is_placed_beside_it(self):
        # "Beside", not "in the same column": the layout runs across the page and
        # wraps, so adjacency is the property that keeps a decoupling capacitor with
        # its IC.
        components = dict(self.components)
        components['C1'] = {'lib_id': 'Device:C', 'pins': (pin('1'),), 'near': 'U1'}
        found = resolution(components, self.nets)
        placed = place.place(partition.partition(SPEC, found), found)
        self.assertEqual(self.cell_of(placed, 'C1'), self.cell_of(placed, 'U1') + 1)

    @staticmethod
    def cell_of(placed, ref):
        """A part's index in the left-to-right, top-to-bottom reading order."""
        columns = place.capacity('A4')[0]
        column = round((placed[ref]['x'] - place.MARGIN) / place.CELL_WIDTH)
        row = round((placed[ref]['y'] - place.MARGIN) / place.CELL_HEIGHT)
        return row * columns + column

    def test_annotation_symbols_are_laid_out_last(self):
        # #FLG is a virtual symbol with no land.  Given the first cells -- which
        # sorting by name does, because '#' is below every letter -- the flags take
        # the prime space and push the circuit out along the edge.
        components = dict(self.components)
        components['#FLG1'] = {'lib_id': 'power:PWR_FLAG', 'pins': (pin('1'),)}
        found = resolution(components, self.nets)
        placed = place.place(partition.partition(SPEC, found), found)
        self.assertGreater(self.cell_of(placed, '#FLG1'),
                           max(self.cell_of(placed, ref) for ref in ('R1', 'R2', 'U1')))

    def test_the_layout_uses_the_width_of_the_page_rather_than_one_tall_column(self):
        components = {f'R{n}': {'lib_id': 'Device:R', 'pins': (pin('1'),)}
                      for n in range(8)}
        found = resolution(components, self.nets)
        placed = place.place(partition.partition(SPEC, found), found)
        self.assertGreater(len({spot['x'] for spot in placed.values()}), 1)
        self.assertLess(len({spot['y'] for spot in placed.values()}), 8)

    def test_more_parts_than_the_page_holds_is_refused_rather_than_written_off_the_edge(self):
        components = {f'R{n}': {'lib_id': 'Device:R', 'pins': (pin('1'),)}
                      for n in range(40)}
        found = resolution(components, self.nets)
        with self.assertRaises(place.PlaceError) as caught:
            place.place(partition.partition(SPEC, found), found, paper='A4')
        self.assertIn('do not fit on A4', str(caught.exception))

    def test_the_capacity_of_a_page_is_reported_so_the_refusal_can_be_argued_with(self):
        self.assertEqual(place.capacity('A4'), (5, 5, 25))
        self.assertGreater(place.capacity('A3')[2], place.capacity('A4')[2])

    def test_an_unknown_paper_is_refused(self):
        found = resolution(self.components, self.nets)
        with self.assertRaises(place.PlaceError):
            place.place(partition.partition(SPEC, found), found, paper='A0')


class QuantizeTest(unittest.TestCase):

    def setUp(self):
        # The pin angles are the resistor's own.  They matter: a pin's angle points
        # from its connection point toward the body, so it is what decides which way
        # a wire has to leave.
        self.components = {'R1': {'lib_id': 'Device:R',
                                  'pins': (pin('1', 0.0, 3.81, 270),
                                           pin('2', 0.0, -3.81, 90))}}
        self.nets = [('A', [terminal('R1', '1')])]
        self.found = resolution(self.components, self.nets)
        self.sheets = partition.partition(SPEC, self.found)
        self.pins = {'R1': list(self.components['R1']['pins'])}

    def place_at(self, x, y, angle=0, mirror=None):
        return {'R1': {'x': x, 'y': y, 'angle': angle, 'mirror': mirror, 'unit': 1}}

    def test_the_landing_is_the_pin_at_with_sheet_y_inverted(self):
        # The transform the fixture settled: (X + px, Y - py) at the pin's own `at`.
        found = quantize.quantize(self.sheets, self.found, self.place_at(25.4, 25.4),
                                  self.pins)
        self.assertEqual(found['landings']['R1']['1'], (25.4, 21.59))
        self.assertEqual(found['landings']['R1']['2'], (25.4, 29.21))

    def test_a_quarter_turn_moves_the_landing_by_the_rotation(self):
        found = quantize.quantize(self.sheets, self.found, self.place_at(25.4, 25.4, 90),
                                  self.pins)
        # (0, 3.81) turns to (-3.81, 0); inverting y then leaves it where it is.
        self.assertEqual(found['landings']['R1']['1'], (21.59, 25.4))

    def test_an_off_grid_origin_is_reported_not_nudged(self):
        found = quantize.quantize(self.sheets, self.found, self.place_at(25.0, 25.4),
                                  self.pins)
        self.assertFalse(found['ok'])
        self.assertIn('off the 1.27 mm grid', found['unresolvable'][0]['reason'])
        self.assertNotIn('1', found['landings'].get('R1', {}))

    def test_a_pin_whose_library_offset_does_not_fit_the_grid_is_reported(self):
        self.pins['R1'] = [pin('1', 0.0, 0.635, 270)]
        found = quantize.quantize(self.sheets, self.found, self.place_at(25.4, 25.4),
                                  self.pins)
        self.assertFalse(found['ok'])
        self.assertIn('does not fit the grid', found['unresolvable'][0]['reason'])

    def test_a_rotation_that_is_not_a_right_angle_is_reported(self):
        found = quantize.quantize(self.sheets, self.found, self.place_at(25.4, 25.4, 45),
                                  self.pins)
        self.assertFalse(found['ok'])
        self.assertIn('multiple of 90 degrees', found['unresolvable'][0]['reason'])

    def test_mirror_is_refused_rather_than_guessed(self):
        # Which axis KiCad flips is not settled, and a wrong answer would move every
        # pin of the part while still producing a sheet that loads.  Quantize reports
        # it as unresolvable rather than nudging; design.build_model turns a
        # non-empty unresolvable list into a refusal, so nothing is emitted.
        found = quantize.quantize(self.sheets, self.found,
                                  self.place_at(25.4, 25.4, 0, 'x'), self.pins)
        self.assertFalse(found['ok'])
        self.assertTrue(all('mirror' in item['reason'] for item in found['unresolvable']))

    def test_the_direction_transform_flips_y_and_not_x(self):
        self.assertEqual(quantize.direction_transform(0, None, 1, 0), (1, 0))
        self.assertEqual(quantize.direction_transform(0, None, 0, 1), (0, -1))


class ConnectTest(unittest.TestCase):
    """Two resistors, two nets.  Two pins each, so every net is routable and the
    fallback path is not what is being exercised here -- see RouterTest for that."""

    def setUp(self):
        self.components = {'R1': {'lib_id': 'Device:R',
                                  'pins': (pin('1', 0.0, 3.81, 270),
                                           pin('2', 0.0, -3.81, 90))},
                           'R2': {'lib_id': 'Device:R',
                                  'pins': (pin('1', 0.0, 3.81, 270),
                                           pin('2', 0.0, -3.81, 90))}}
        self.nets = [('A', [terminal('R1', '1'), terminal('R2', '1')]),
                     ('B', [terminal('R1', '2'), terminal('R2', '2')])]
        self.found = resolution(self.components, self.nets)
        self.sheets = partition.partition(SPEC, self.found)
        self.pins = {ref: list(spec['pins']) for ref, spec in self.components.items()}
        self.definitions = {ref: symbol(spec['lib_id'], *spec['pins'])
                             for ref, spec in self.components.items()}

    def build(self, placements):
        quantized = quantize.quantize(self.sheets, self.found, placements, self.pins)
        return connect.connect(self.sheets, self.found, quantized, self.pins,
                               placements, self.definitions)

    @staticmethod
    def at(x, y, angle=0, mirror=None):
        return {'x': x, 'y': y, 'angle': angle, 'mirror': mirror, 'unit': 1}

    def placements(self):
        return {'R1': self.at(25.4, 25.4), 'R2': self.at(76.2, 25.4)}

    def test_every_terminal_keeps_a_stub_row_for_the_cross_stage_check(self):
        wiring = self.build(self.placements())
        self.assertEqual(len(wiring['stubs']), 4)
        self.assertEqual(wiring['unrouted'], [])
        self.assertEqual(sorted(wiring['routed']), ['A', 'B'])

    def test_the_wires_join_the_two_landings_of_each_net(self):
        # Walked rather than counted.  Counting wires would pass just as happily on
        # four disconnected stubs, which is the failure this whole stage exists to
        # avoid -- and which it did produce, twice, for reasons no count would show.
        wiring = self.build(self.placements())
        for net, landings in (('A', [(25.4, 21.59), (76.2, 21.59)]),
                              ('B', [(25.4, 29.21), (76.2, 29.21)])):
            with self.subTest(net=net):
                joined, degree = walk(wiring['wires'], net)
                self.assertEqual(component(joined, landings[0]),
                                 component(joined, landings[1]),
                                 f'{net}: the two pins are not on one piece of wire')
                dangling = sorted(p for p, count in degree.items()
                                  if count == 1 and p not in landings)
                self.assertEqual(dangling, [],
                                 f'{net}: wire ends that touch nothing: {dangling}')

    def test_a_routed_net_carries_one_name_and_it_sits_on_its_own_wire(self):
        wiring = self.build(self.placements())
        self.assertEqual(len(wiring['labels']), 2)
        reach = set()
        for wire in wiring['wires']:
            reach.update((wire['start'], wire['end']))
        for label in wiring['labels']:
            self.assertIn(tuple(label['at']), reach,
                          f'{label["net"]} is named at a point no wire reaches')

    def test_a_pin_with_no_landing_is_reported_rather_than_skipped_quietly(self):
        wiring = self.build({'R1': self.at(25.0, 25.4), 'R2': self.at(76.2, 25.4)})
        reported = {(entry['ref'], entry['pin']) for entry in wiring['unrouted']
                    if 'no landing' in entry['reason']}
        self.assertEqual(reported, {('R1', '1'), ('R1', '2')},
                         'both of the off-grid part\'s terminals should be named')
        # With a part adrift, neither net can be wired, so both fall back to being
        # named -- and a named net is a connected net, which is the whole point of the
        # fallback existing.
        self.assertEqual(wiring['routed'], [])
        self.assertEqual(sorted(label['net'] for label in wiring['labels']), ['A', 'B'])

    def test_two_nets_that_would_occupy_one_wire_cell_are_refused(self):
        # Two pins facing each other with their launches meeting head-on: the two wires
        # would lie along the same cells, which is one wire on another, which is a short.
        components = {'R1': {'lib_id': 'Device:R', 'pins': (pin('1', 0.0, 0.0, 270),)},
                      'R2': {'lib_id': 'Device:R', 'pins': (pin('1', 0.0, 0.0, 90),)}}
        nets = [('A', [terminal('R1', '1')]), ('B', [terminal('R2', '1')])]
        found = resolution(components, nets)
        sheets = partition.partition(SPEC, found)
        pins = {ref: list(spec['pins']) for ref, spec in components.items()}
        definitions = {ref: symbol(spec['lib_id'], *spec['pins'])
                        for ref, spec in components.items()}
        placements = {'R1': self.at(25.4, 25.4), 'R2': self.at(25.4, 20.32)}
        quantized = quantize.quantize(sheets, found, placements, pins)
        with self.assertRaises(connect.ConnectError) as caught:
            connect.connect(sheets, found, quantized, pins, placements, definitions)
        self.assertIn('share a cell lengthwise', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
