"""The pour-fill comparison on invented polygons: what it reads, measures and decides.

No KiCad and no Fusion here.  A KiCad board is a few lines of text with saved
``filled_polygon`` rings; a Fusion board is XML written by hand in Fusion's own
frame (y up, another origin) and layer numbers.  The two are written
independently, so a reader that mirrored or shifted one of them would show --
nothing in these tests writes a file with the code that reads it.

What is pinned down: a saved ring with slits becomes a polygon with holes of the
same area, and a ring that cannot be is refused; the stored Fusion fill is read
from ``polygonfilldetails`` and never from the drawn outline; a file without a
stored fill is ``not_verified`` (exit 6) and never an agreement; the measures are
the numbers they say (area, symmetric difference, edge distance); every probe
kind reads a constructed geometry correctly; and each exit code is reachable.

The returned design is held to the exported one before any fill is judged.  The
same board is written twice by hand, once the way the exporter writes it and
once the way a file saved by Fusion reads (defaults left out, a restrict
re-spelled, a library renamed, numbers re-rounded, airwires and the fill
added): that pair must be *unchanged* (the negative control).  Then one thing
is edited at a time -- a part moved, a track deleted, a pour setting changed --
and each must be named first, as a changed design, with only the copper layers
it touches taken out of the fill comparison.
"""

import hashlib
import io
import json
import math
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from kicad_fusion.verify import pour_fill

# The KiCad board is drawn at (100..140, 50..80), y down.  The Fusion board has
# its origin at the lower-left corner, y up: Fusion (x, y) = KiCad (x + 100, 80 - y).
FRAME = (100.0, 80.0)
ZONE = [(101, 51), (139, 51), (139, 79), (101, 79)]
FILL = [(102, 52), (138, 52), (138, 78), (102, 78)]          # the copper, 36 x 26
HOLE = [(110, 60), (110, 64), (114, 64), (114, 60)]          # a 4 x 4 clearance hole


def _pts(ring):
    return ' '.join('(xy %s %s)' % (x, y) for x, y in ring)


def _slit(outer, hole):
    """One ring that walks the outer boundary, goes in to the hole and comes back."""
    return list(outer) + [outer[0], hole[0]] + list(hole[1:]) + [hole[0], outer[0]]


def _kicad(fills=None, scope='(layer "F.Cu")', zone=ZONE, net='(net "GND")', extra='', settings=None):
    """A board with one zone; ``fills`` is a list of rings saved as its islands."""
    settings = dict({'clearance': 0.3, 'min': 0.25, 'gap': 0.254, 'spoke': 0.4, 'priority': 1, 'islands': 0},
                    **(settings or {}))
    saved = ' '.join('(filled_polygon (layer "F.Cu") (pts %s))' % _pts(ring) for ring in (fills or []))
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") '
            '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)) '
            '(zone %s %s (uuid "aaaaaaaa-0000-0000-0000-000000000001") (hatch edge 0.5) (priority %d) '
            '(connect_pads (clearance %s)) (min_thickness %s) (filled_areas_thickness no) '
            '(fill yes (thermal_gap %s) (thermal_bridge_width %s) (island_removal_mode %d)) '
            '(polygon (pts %s)) %s) %s)'
            % (net, scope, settings['priority'], settings['clearance'], settings['min'], settings['gap'],
               settings['spoke'], settings['islands'], _pts(zone), saved, extra))


def _native(ring):
    """KiCad points in the Fusion frame, written here and not by the code under test."""
    return [(x - FRAME[0], FRAME[1] - y) for x, y in ring]


def _vertices(ring, close=False):
    ring = list(ring) + ([ring[0]] if close else [])
    return ''.join('<vertex x="%s" y="%s"/>' % (x, y) for x, y in ring)


def _fusion(shapes=None, layer='1', net='GND', attributes='width="0.25" thermalwidth="0.4" isolate="0.3" rank="5"',
            stack=('1', '304'), zone=ZONE, rules='', more=''):
    """A Fusion board with one pour.  ``shapes`` is ``None`` for no stored fill, else
    ``[(outer ring, [hole rings])]`` in KiCad coordinates."""
    details = ''
    if shapes is not None:
        body = ''
        for outer, holes in shapes:
            body += ('<polygonshape layer="%s"><polygonoutlineobjects>%s</polygonoutlineobjects>'
                     '<polygonoutlinesegments>%s</polygonoutlinesegments><polygonholelist>%s</polygonholelist>'
                     '</polygonshape>' % (layer, _vertices(_native(outer)), _vertices(_native(outer), True),
                                          ''.join('<polygonholesegments>%s</polygonholesegments>'
                                                  % _vertices(_native(hole), True) for hole in holes)))
        details = '<polygonfilldetails>%s</polygonfilldetails>' % body
    layers = ''.join('<layerdef layer="%s" type="Signal"/>' % number for number in stack)
    return ('<?xml version="1.0" encoding="utf-8"?><eagle version="9.7.0"><drawing><board><plain/>'
            '<designrules name="d"><param name="slThermalIsolate" value="10mil"/>'
            '<param name="mdCopperDimension" value="40mil"/>%s<layerstackup>%s</layerstackup></designrules>'
            '<signals><signal name="%s"><polygonpour layer="%s" %s><polygonoutlineobjects>%s</polygonoutlineobjects>'
            '%s</polygonpour>%s</signal></signals></board></drawing></eagle>'
            % (rules, layers, net, layer, attributes, _vertices(_native(zone)), details, more))


class _Files(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)

    def write(self, name, text):
        path = self.work / name
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding='utf-8')
        return path

    def pair(self, kicad, fusion, **options):
        return pour_fill.compare(self.write('board.kicad_pcb', kicad), self.write('fusion.brd', fusion),
                                 frame=FRAME, **options)


class RingTest(unittest.TestCase):

    def test_a_ring_with_a_slit_becomes_a_polygon_with_a_hole_of_the_same_area(self):
        polygon = pour_fill.polygon_from_ring(_slit(FILL, HOLE))
        self.assertTrue(polygon.is_valid)
        self.assertAlmostEqual(polygon.area, 36 * 26 - 16, places=6)
        self.assertEqual(len(polygon.interiors), 1)
        self.assertFalse(polygon.contains(Point(112, 62)))        # inside the hole
        self.assertTrue(polygon.contains(Point(105, 55)))

    def test_two_slits_two_holes(self):
        second = [(120, 60), (120, 64), (124, 64), (124, 60)]
        ring = list(FILL) + [FILL[0], HOLE[0]] + HOLE[1:] + [HOLE[0], second[0]] + second[1:] \
            + [second[0], HOLE[0], FILL[0]]
        polygon = pour_fill.polygon_from_ring(ring)
        self.assertAlmostEqual(polygon.area, 36 * 26 - 32, places=6)
        self.assertEqual(len(polygon.interiors), 2)

    def test_a_plain_ring_is_itself(self):
        self.assertAlmostEqual(pour_fill.polygon_from_ring(FILL + FILL[:1]).area, 36 * 26, places=9)

    def test_a_ring_that_crosses_itself_is_refused_not_guessed(self):
        # A bow-tie: its signed area is zero, no polygon has that area and its shape.
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.polygon_from_ring([(0, 0), (2, 2), (2, 0), (0, 2)])

    def test_too_few_points_is_refused(self):
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.polygon_from_ring([(0, 0), (1, 1)])


class KicadReaderTest(_Files):

    def test_fills_are_read_per_layer_and_net_with_their_holes(self):
        board = pour_fill.kicad_board(self.write('b.kicad_pcb', _kicad([_slit(FILL, HOLE)])))
        self.assertEqual(board['copper'], ['F.Cu', 'B.Cu'])
        self.assertEqual(list(board['fills']), [('F.Cu', 'GND')])
        self.assertAlmostEqual(board['fills'][('F.Cu', 'GND')].area, 36 * 26 - 16, places=6)
        self.assertEqual(board['islands'], {('F.Cu', 'GND'): 1})
        zone = board['zones'][0]
        self.assertEqual((zone['clearance'], zone['min_thickness'], zone['thermal_gap'],
                          zone['thermal_bridge_width'], zone['priority'], zone['island_removal_mode']),
                         (0.3, 0.25, 0.254, 0.4, 1, 0))
        self.assertEqual(zone['outlines'], [[tuple(map(float, p)) for p in ZONE]])

    def test_both_layer_spellings_and_both_net_spellings_are_read(self):
        for scope in ('(layer "F.Cu")', '(layers "F.Cu")'):
            for net in ('(net "GND")', '(net 3) (net_name "GND")'):
                with self.subTest(scope=scope, net=net):
                    board = pour_fill.kicad_board(self.write('b.kicad_pcb', _kicad([FILL], scope=scope, net=net)))
                    self.assertEqual(board['zones'][0]['layers'], ['F.Cu'])
                    self.assertEqual(list(board['fills']), [('F.Cu', 'GND')])

    def test_two_islands_are_two_parts_and_a_rule_area_is_not_a_pour(self):
        second = [(120, 60), (124, 60), (124, 64), (120, 64)]
        keepout = ('(zone (layer "F.Cu") (uuid "b") (hatch edge 0.5) (connect_pads (clearance 0)) '
                   '(min_thickness 0.25) (keepout (tracks not_allowed) (vias not_allowed) (pads not_allowed) '
                   '(copperpour not_allowed) (footprints allowed)) (polygon (pts %s)))' % _pts(HOLE))
        board = pour_fill.kicad_board(self.write('b.kicad_pcb', _kicad([HOLE, second], extra=keepout)))
        self.assertEqual(len(board['zones']), 1)
        self.assertEqual(board['islands'], {('F.Cu', 'GND'): 2})
        self.assertEqual(len(pour_fill._parts(board['fills'][('F.Cu', 'GND')])), 2)

    def test_the_project_file_gives_the_edge_clearance(self):
        path = self.write('b.kicad_pcb', _kicad([FILL]))
        self.assertEqual(pour_fill.kicad_board(path)['rules'], {})
        path.with_suffix('.kicad_pro').write_text(json.dumps({
            'board': {'design_settings': {'rules': {'min_copper_edge_clearance': 1.016}}},
            'net_settings': {'classes': [{'name': 'Default', 'clearance': 0.1524}]}}), encoding='utf-8')
        self.assertEqual(pour_fill.kicad_board(path)['rules'],
                         {'edge_clearance': 1.016, 'net_class_clearance': 0.1524})

    def test_what_is_not_a_board_is_bad_input(self):
        for text in ('(kicad_sch (version 1))', 'not a board at all (', '(kicad_pcb (version 1))'):
            with self.subTest(text=text), self.assertRaises(pour_fill.PourFillError):
                pour_fill.kicad_board(self.write('b.kicad_pcb', text))


class FusionReaderTest(_Files):

    def _zip(self, members):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for name, payload in members.items():
                archive.writestr(name, payload)
        return buffer.getvalue()

    def test_the_three_containers_hold_the_same_board(self):
        xml = _fusion([(FILL, [HOLE])]).encode('utf-8')
        board = self._zip({'PCB Document Asset[Active]/electron.BlobParts/ExtFile.1.brd': xml,
                           'Manifest.dat': b'x'})
        archive = self._zip({'a.fbrd': board, 'b.fsch': b'<eagle/>', 'Manifest.json': b'{}'})
        found = {}
        for name, payload in (('x.brd', xml), ('x.fbrd', board), ('x.f3z', archive)):
            root, kind = pour_fill.fusion_document(self.write(name, payload))
            found[kind] = pour_fill.fusion_pours(root)
        self.assertEqual(sorted(found), ['brd', 'f3z', 'fbrd'])
        self.assertEqual(found['brd'], found['fbrd'])
        self.assertEqual(found['brd'], found['f3z'])

    def test_a_container_with_two_boards_or_none_is_bad_input(self):
        xml = _fusion([(FILL, [])]).encode('utf-8')
        two = self._zip({'A/electron.BlobParts/ExtFile.1.brd': xml, 'A/electron.BlobParts/ExtFile.2.brd': xml})
        none = self._zip({'readme.txt': b'x'})
        for name, payload in (('two.fbrd', two), ('none.fbrd', none), ('text.brd', b'not xml'),
                              ('other.brd', b'<svg/>')):
            with self.subTest(name=name), self.assertRaises(pour_fill.PourFillError):
                pour_fill.fusion_document(self.write(name, payload))
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.fusion_document(self.work / 'absent.f3z')

    def test_the_stored_fill_is_the_fill_and_the_direct_ring_is_the_drawing(self):
        root, _ = pour_fill.fusion_document(self.write('x.brd', _fusion([(FILL, [HOLE])])))
        pour = pour_fill.fusion_pours(root)[0]
        self.assertEqual(pour['outline'], _native(ZONE))                 # 4 drawn points, not the fill
        boundary, holes = pour['shapes'][0]
        self.assertEqual(boundary, _native(FILL + FILL[:1]))
        self.assertEqual(holes, [_native(HOLE + HOLE[:1])])
        self.assertEqual(pour['attributes']['isolate'], '0.3')

    def test_no_fill_element_means_no_stored_fill(self):
        root, _ = pour_fill.fusion_document(self.write('x.brd', _fusion(None)))
        self.assertIsNone(pour_fill.fusion_pours(root)[0]['shapes'])
        root, _ = pour_fill.fusion_document(self.write('y.brd', _fusion([])))
        self.assertEqual(pour_fill.fusion_pours(root)[0]['shapes'], [])       # computed, and empty

    def test_layers_map_by_stack_position_and_a_stack_mismatch_is_bad_input(self):
        root, _ = pour_fill.fusion_document(self.write('x.brd', _fusion(None, layer='304')))
        self.assertEqual(pour_fill.layer_names(root, ['F.Cu', 'B.Cu']), {'1': 'F.Cu', '304': 'B.Cu'})
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.layer_names(root, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])
        four, _ = pour_fill.fusion_document(self.write('y.brd', _fusion(None, stack=('1', '2', '303', '304'))))
        self.assertEqual(pour_fill.layer_names(four, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])['303'], 'In2.Cu')

    def test_a_document_without_a_stack_table_is_two_layers_or_bad_input(self):
        bare, _ = pour_fill.fusion_document(self.write('z.brd', _fusion(None, stack=())))
        self.assertEqual(pour_fill.layer_names(bare, ['F.Cu', 'B.Cu']), {'1': 'F.Cu', '16': 'B.Cu', '304': 'B.Cu'})
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.layer_names(bare, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])

    def test_fills_arrive_in_the_kicad_frame(self):
        root, _ = pour_fill.fusion_document(self.write('x.brd', _fusion([(FILL, [HOLE])])))
        fills, stored, islands = pour_fill.fusion_fills(pour_fill.fusion_pours(root), {'1': 'F.Cu'}, FRAME)
        fill = fills[('F.Cu', 'GND')]
        self.assertEqual(tuple(round(v, 6) for v in fill.bounds), (102, 52, 138, 78))
        self.assertAlmostEqual(fill.area, 36 * 26 - 16, places=6)
        self.assertFalse(fill.contains(Point(112, 62)))
        self.assertEqual(stored, {('F.Cu', 'GND'): [True]})
        self.assertEqual(islands, {('F.Cu', 'GND'): 1})

    def test_rule_lengths_are_read_in_millimetres(self):
        self.assertEqual(pour_fill._length('10mil'), 0.254)
        self.assertEqual(pour_fill._length('40mil'), 1.016)
        self.assertEqual(pour_fill._length('0.35mm'), 0.35)
        self.assertEqual(pour_fill._length('0.3'), 0.3)
        self.assertIsNone(pour_fill._length('wide'))
        self.assertIsNone(pour_fill._length(None))


class EdgeDistanceTest(unittest.TestCase):

    def test_identical_fills_are_zero_apart(self):
        a = box(0, 0, 10, 10)
        self.assertEqual(pour_fill.edge_distance(a, a)['max'], 0.0)

    def test_a_uniform_shrink_is_that_far_everywhere(self):
        a = box(0, 0, 10, 10)
        found = pour_fill.edge_distance(a, a.buffer(-0.2, join_style='mitre'))
        self.assertAlmostEqual(found['p50'], 0.2, places=3)
        self.assertAlmostEqual(found['max'], 0.2 * math.sqrt(2), places=3)     # the corners

    def test_one_missing_piece_shows_in_the_maximum_only(self):
        big = box(0, 0, 100, 100)
        found = pour_fill.edge_distance(unary_union([big, box(120, 0, 122, 2)]), big)
        self.assertAlmostEqual(found['max'], 22.0, places=2)
        self.assertEqual(found['p50'], 0.0)
        self.assertEqual(found['kicad_to_fusion_max'], found['max'])
        self.assertEqual(found['fusion_to_kicad_max'], 0.0)
        self.assertIsNone(found['beyond_pct'])                           # no tolerance was stated
        self.assertEqual(found['max_at'][0], 122.0)                      # on the far side of the piece

    def test_the_share_of_the_edge_beyond_the_tolerance(self):
        a = box(0, 0, 10, 10)
        moved = box(0, 0, 10, 10.2)                                      # one of four sides is 0.2 away
        share = pour_fill.edge_distance(a, moved, tolerance=0.05)['beyond_pct']
        self.assertAlmostEqual(share, 25.0, delta=1.5)
        self.assertEqual(pour_fill.edge_distance(a, a, tolerance=0.05)['beyond_pct'], 0.0)

    def test_a_hole_only_one_side_has_is_measured_too(self):
        a = box(0, 0, 10, 10)
        b = a.difference(Point(5, 5).buffer(1))
        # the point of the hole's edge farthest from the square's edge lies on a diagonal
        self.assertAlmostEqual(pour_fill.edge_distance(a, b)['max'], 5 - math.sqrt(0.5), places=2)

    def test_nothing_on_one_side_has_no_distance(self):
        self.assertIsNone(pour_fill.edge_distance(box(0, 0, 1, 1), pour_fill.EMPTY))

    def test_difference_pieces_name_the_side_and_the_thickness(self):
        a = unary_union([box(0, 0, 10, 10), box(20, 0, 22, 2)])
        b = box(0, 0, 10, 10.1)
        pieces = pour_fill.difference_pieces(a, b)
        self.assertEqual([(p['only_in'], p['area_mm2']) for p in pieces], [('kicad', 4.0), ('fusion', 1.0)])
        self.assertAlmostEqual(pieces[0]['thickness_mm'], 1.0, places=3)        # a 2 x 2 square
        self.assertAlmostEqual(pieces[1]['thickness_mm'], 0.099, places=3)      # a 10 x 0.1 band


class ProbeTest(unittest.TestCase):
    """Each probe kind on a geometry whose answer is known by construction."""

    def setUp(self):
        self.plane = box(0, 0, 40, 30)

    def fills(self, geometry, layer='F.Cu', net='GND'):
        return {(layer, net): geometry}

    def values(self, fills, spec):
        return {name: value for name, (value, _unit) in pour_fill.measure(fills, spec).items()}

    def relief(self, pad, gap, spokes):
        return {'kind': 'relief', 'layer': 'F.Cu', 'net': 'GND', 'pad': pad, 'gap_mm': gap}

    def test_a_thermal_relief_is_four_spokes_of_the_drawn_width(self):
        pad = box(9.2, 9.4, 10.8, 10.6)
        cross = unary_union([box(8, 9.8, 12, 10.2), box(9.8, 8, 10.2, 12)])       # 0.4 wide, plus-shaped
        copper = self.plane.difference(pad.buffer(0.254)).union(cross)
        found = self.values(self.fills(copper), {'kind': 'relief', 'layer': 'F.Cu', 'net': 'GND',
                                                 'pad': {'rect': [10, 10, 1.6, 1.2]}, 'gap_mm': 0.254})
        self.assertTrue(found['connected'])
        self.assertEqual(found['spokes'], 4)
        self.assertAlmostEqual(found['spoke_width_mm'], 0.4, places=3)
        self.assertAlmostEqual(found['gap_mm'], 0.254, places=3)
        self.assertLess(found['covered'], 0.5)

    def test_a_round_pad_with_two_spokes(self):
        copper = self.plane.difference(Point(10, 10).buffer(0.9 + 0.3, quad_segs=64)).union(box(8, 9.85, 12, 10.15))
        found = self.values(self.fills(copper), {'kind': 'relief', 'layer': 'F.Cu', 'net': 'GND',
                                                 'pad': {'circle': [10, 10, 1.8]}, 'gap_mm': 0.3})
        self.assertEqual(found['spokes'], 2)
        self.assertAlmostEqual(found['spoke_width_mm'], 0.3, places=2)
        self.assertAlmostEqual(found['gap_mm'], 0.3, places=2)

    def test_a_solid_connection_has_no_spoke_and_no_gap(self):
        found = self.values(self.fills(self.plane), {'kind': 'relief', 'layer': 'F.Cu', 'net': 'GND',
                                                     'pad': {'rect': [10, 10, 1.6, 1.2]}, 'gap_mm': 0.254})
        self.assertEqual((found['connected'], found['spokes'], found['spoke_width_mm']), (True, 0, None))
        self.assertAlmostEqual(found['covered'], 1.0, places=3)
        self.assertEqual(found['gap_mm'], 0.0)

    def test_an_unconnected_pad_has_a_gap_and_no_spoke(self):
        copper = self.plane.difference(box(9.2, 9.4, 10.8, 10.6).buffer(0.254))
        found = self.values(self.fills(copper), {'kind': 'relief', 'layer': 'F.Cu', 'net': 'GND',
                                                 'pad': {'rect': [10, 10, 1.6, 1.2]}, 'gap_mm': 0.254})
        self.assertEqual((found['connected'], found['spokes'], found['covered']), (False, 0, 0.0))
        self.assertAlmostEqual(found['gap_mm'], 0.254, places=3)

    def test_clearance_to_a_pad_a_via_and_a_track(self):
        pad = box(19.2, 9.4, 20.8, 10.6)
        track = {'segment': [25, 5, 25, 15, 0.25]}
        copper = self.plane.difference(pad.buffer(0.3)).difference(Point(30, 10).buffer(0.4 + 0.2, quad_segs=64)) \
            .difference(pour_fill.shape_geometry(track).buffer(0.15))
        fills = self.fills(copper)
        probe = lambda shape: self.values(fills, {'kind': 'clearance', 'layer': 'F.Cu', 'net': 'GND',
                                                  'shape': shape})['distance_mm']
        self.assertAlmostEqual(probe({'rect': [20, 10, 1.6, 1.2]}), 0.3, places=3)
        self.assertAlmostEqual(probe({'circle': [30, 10, 0.8]}), 0.2, places=3)
        self.assertAlmostEqual(probe(track), 0.15, places=3)

    def test_clearance_with_an_inset_sees_copper_inside_a_shape_as_negative(self):
        area = {'box': [10, 10, 16, 16]}
        probe = lambda copper: self.values(self.fills(copper), {
            'kind': 'clearance', 'layer': 'F.Cu', 'net': 'GND', 'shape': area, 'inset_mm': 1.0})['distance_mm']
        self.assertAlmostEqual(probe(self.plane.difference(box(10, 10, 16, 16))), 0.0, places=4)
        self.assertAlmostEqual(probe(self.plane.difference(box(9.8, 9.8, 16.2, 16.2))), 0.2, places=4)
        self.assertAlmostEqual(probe(self.plane.difference(box(10.3, 10.3, 15.7, 15.7))), -0.3, places=4)

    def test_no_copper_on_the_layer_has_no_distance(self):
        found = self.values({}, {'kind': 'clearance', 'layer': 'F.Cu', 'net': 'GND', 'shape': {'box': [0, 0, 1, 1]}})
        self.assertIsNone(found['distance_mm'])

    def test_a_section_measures_the_copper_along_a_line(self):
        copper = unary_union([box(0, 0, 40, 10), box(0, 10.3, 40, 30)])          # a 0.3 slot at y 10..10.3
        found = self.values(self.fills(copper), {'kind': 'section', 'layer': 'F.Cu', 'net': 'GND',
                                                 'from': [5, 9], 'to': [5, 12]})
        self.assertAlmostEqual(found['copper_mm'], 2.7, places=4)
        self.assertEqual(found['pieces'], 2)
        empty = self.values(self.fills(copper), {'kind': 'section', 'layer': 'F.Cu', 'net': 'GND',
                                                 'from': [5, 10.05], 'to': [5, 10.25]})
        self.assertEqual((empty['copper_mm'], empty['pieces']), (0.0, 0))

    def test_present_measures_area_and_share(self):
        found = self.values(self.fills(box(0, 0, 12, 30)), {'kind': 'present', 'layer': 'F.Cu', 'net': 'GND',
                                                            'region': {'box': [10, 10, 14, 14]}})
        self.assertEqual((found['copper'], found['area_mm2'], found['covered']), (True, 8.0, 0.5))
        none = self.values(self.fills(box(0, 0, 5, 5)), {'kind': 'present', 'layer': 'F.Cu', 'net': 'GND',
                                                         'region': {'box': [10, 10, 14, 14]}})
        self.assertEqual((none['copper'], none['area_mm2']), (False, 0.0))

    def test_the_gap_between_two_nets(self):
        fills = {('F.Cu', 'GND'): box(0, 0, 20, 30), ('F.Cu', 'VCC'): box(20.3, 0, 40, 30)}
        spec = {'kind': 'net_gap', 'layer': 'F.Cu', 'nets': ['GND', 'VCC']}
        self.assertAlmostEqual(self.values(fills, spec)['distance_mm'], 0.3, places=6)
        self.assertIsNone(self.values({('F.Cu', 'GND'): box(0, 0, 20, 30)}, spec)['distance_mm'])

    def test_connected_means_one_piece_of_copper_holds_both_points(self):
        joined = unary_union([box(0, 0, 10, 10), box(10, 4, 20, 4.3), box(20, 0, 30, 10)])
        apart = unary_union([box(0, 0, 10, 10), box(20, 0, 30, 10)])
        spec = {'kind': 'connected', 'layer': 'F.Cu', 'net': 'GND', 'points': [[5, 5], [25, 5]]}
        self.assertTrue(self.values(self.fills(joined), spec)['connected'])
        self.assertFalse(self.values(self.fills(apart), spec)['connected'])
        outside = {'kind': 'connected', 'layer': 'F.Cu', 'net': 'GND', 'points': [[5, 5], [15, 8]]}
        self.assertFalse(self.values(self.fills(joined), outside)['connected'])

    def test_a_closed_path_is_a_ring_of_track(self):
        ring = pour_fill.shape_geometry({'path': {'points': [[0, 0], [6, 0], [6, 6], [0, 6]], 'width': 0.25,
                                                  'closed': True}})
        self.assertFalse(ring.contains(Point(3, 3)))
        self.assertTrue(ring.contains(Point(0, 3)))
        self.assertEqual(len(ring.interiors), 1)

    def test_an_unknown_probe_or_shape_is_bad_input(self):
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.measure({}, {'kind': 'colour', 'layer': 'F.Cu', 'net': 'GND'})
        with self.assertRaises(pour_fill.PourFillError):
            pour_fill.shape_geometry({'star': [1, 2, 3]})

    def test_a_summary_says_whether_the_intent_is_met(self):
        features = [{'id': 'E', 'title': 'neck', 'measures': [
            {'name': 'across', 'kind': 'section', 'layer': 'F.Cu', 'net': 'GND', 'from': [5, 9], 'to': [5, 12],
             'intended': {'copper_mm': 2.7, 'pieces': 1}}]}]
        copper = unary_union([box(0, 0, 40, 10), box(0, 10.3, 40, 30)])
        rows = pour_fill.summarise(self.fills(copper), features)[0]['values']
        self.assertEqual([(r['value_name'], r['as_intended']) for r in rows],
                         [('copper_mm', True), ('pieces', False)])


class CompareTest(_Files):

    def test_the_same_fill_on_both_sides_is_within_tolerance(self):
        report = self.pair(_kicad([_slit(FILL, HOLE)]), _fusion([(FILL, [HOLE])]))
        self.assertEqual((report['status'], report['exit_code']), ('within_tolerance', 0))
        row = report['layers'][0]
        self.assertEqual((row['layer'], row['net']), ('F.Cu', 'GND'))
        self.assertEqual(row['kicad_area_mm2'], row['fusion_area_mm2'])
        self.assertEqual(row['kicad_area_mm2'], 36 * 26 - 16)
        self.assertEqual(row['symmetric_difference_mm2'], 0.0)
        self.assertEqual(row['edge_distance_mm']['max'], 0.0)
        self.assertEqual(report['pours'][0]['outline'], 'same')
        self.assertEqual(report['fusion_fill']['pours_with_stored_fill'], 1)

    def test_a_fill_that_is_smaller_all_round_is_beyond_tolerance(self):
        smaller = [(102.1, 52.1), (137.9, 52.1), (137.9, 77.9), (102.1, 77.9)]
        report = self.pair(_kicad([FILL]), _fusion([(smaller, [])]))
        self.assertEqual((report['status'], report['exit_code']), ('differs', 5))
        row = report['layers'][0]
        self.assertAlmostEqual(row['symmetric_difference_mm2'], 36 * 26 - 35.8 * 25.8, places=3)
        self.assertAlmostEqual(row['edge_distance_mm']['p50'], 0.1, places=3)
        self.assertEqual(row['largest_differences'][0]['only_in'], 'kicad')
        self.assertIn('largest edge distance', report['findings'][0])

    def test_the_tolerance_is_the_boundary(self):
        smaller = [(102.04, 52.04), (137.96, 52.04), (137.96, 77.96), (102.04, 77.96)]     # 0.04 in, 0.057 at corners
        loose = self.pair(_kicad([FILL]), _fusion([(smaller, [])]), tolerances={'edge_mm': 0.06})
        tight = self.pair(_kicad([FILL]), _fusion([(smaller, [])]), tolerances={'edge_mm': 0.05})
        self.assertEqual((loose['exit_code'], tight['exit_code']), (0, 5))

    def test_a_hole_only_one_engine_cut_is_found(self):
        report = self.pair(_kicad([FILL]), _fusion([(FILL, [HOLE])]))
        self.assertEqual(report['exit_code'], 5)
        self.assertEqual(report['layers'][0]['only_kicad_mm2'], 16.0)
        self.assertEqual(report['layers'][0]['only_fusion_mm2'], 0.0)

    def test_an_island_only_one_engine_kept_is_found(self):
        island = [(120, 60), (124, 60), (124, 64), (120, 64)]
        outer = [(102, 52), (110, 52), (110, 78), (102, 78)]
        report = self.pair(_kicad([outer]), _fusion([(outer, []), (island, [])]))
        row = report['layers'][0]
        self.assertEqual((row['kicad_islands'], row['fusion_islands']), (1, 2))
        self.assertEqual(report['exit_code'], 5)

    def test_no_stored_fill_is_not_verified_and_never_agreement(self):
        report = self.pair(_kicad([FILL]), _fusion(None))
        self.assertEqual((report['status'], report['exit_code']), ('not_verified', 6))
        self.assertEqual(report['layers'][0]['status'], 'not_verified')
        self.assertIsNone(report['layers'][0]['fusion_area_mm2'])
        self.assertIn('stores no computed fill', report['not_verified'])
        self.assertEqual(report['findings'], [])

    def test_neither_side_filled_is_still_not_verified(self):
        # The first equivalence instrument in this repository agreed on two unfilled
        # boards; this one must not.
        report = self.pair(_kicad(None), _fusion(None))
        self.assertEqual(report['exit_code'], 6)

    def test_a_stored_fill_that_is_empty_is_a_difference_not_a_gap_in_the_evidence(self):
        report = self.pair(_kicad([FILL]), _fusion([]))
        self.assertEqual(report['exit_code'], 5)
        self.assertIn('filled by one engine only', report['findings'][0])

    def test_a_pour_missing_on_one_side_is_a_finding(self):
        other = _fusion([(FILL, [])], net='VCC')
        report = self.pair(_kicad([FILL]), other)
        self.assertEqual(report['exit_code'], 5)
        self.assertEqual(report['pours_only_in_kicad'][0]['net'], 'GND')
        self.assertEqual(report['pours_only_in_fusion'][0]['net'], 'VCC')

    def test_a_changed_setting_is_a_finding_and_is_named(self):
        changed = _fusion([(FILL, [])], attributes='width="0.25" thermalwidth="0.4" isolate="0.5" rank="5"')
        report = self.pair(_kicad([FILL]), changed)
        self.assertEqual(report['exit_code'], 5)
        self.assertTrue(any('clearance of the pour' in finding and '0.5' in finding for finding in report['findings']))
        verdicts = {row['setting']: row['verdict'] for row in report['pours'][0]['settings']}
        self.assertEqual(verdicts['clearance'], 'differs')
        self.assertEqual(verdicts['minimum width'], 'same')
        self.assertEqual(verdicts['thermal gap'], 'same')                       # 10mil is 0.254
        self.assertEqual(verdicts['priority'], 'same')                          # rank 5 is priority 1
        self.assertEqual(verdicts['edge clearance'], 'unknown')                 # no project file here

    def test_orphans_and_rank_are_read_back_into_kicad_terms(self):
        kept = _fusion([(FILL, [])], attributes='width="0.25" thermalwidth="0.4" isolate="0.3" rank="6" orphans="yes"')
        report = self.pair(_kicad([FILL], settings={'priority': 0, 'islands': 1}), kept)
        self.assertEqual(report['exit_code'], 0)
        wrong = self.pair(_kicad([FILL], settings={'priority': 0, 'islands': 0}), kept)
        self.assertTrue(any('islands kept' in finding for finding in wrong['findings']))

    def test_an_attribute_fusion_adds_is_listed_and_is_not_a_finding(self):
        added = _fusion([(FILL, [])], attributes='width="0.25" thermalwidth="0.4" isolate="0.3" rank="5" '
                                                 'hatchspacing="1.27"')
        exported = self.write('exported.brd', _fusion(None))
        report = self.pair(_kicad([FILL]), added, exported=exported)
        self.assertEqual(report['exit_code'], 0)
        returned = report['returned_against_exported']
        self.assertEqual((returned['verdict'], returned['changes']), ('unchanged', []))
        self.assertEqual([(c['attribute'], c['note']) for c in returned['added_by_fusion']],
                         [('hatchspacing', 'added by Fusion')])
        rows = [row for row in report['pours'][0]['settings'] if row['verdict'] == 'no_kicad_counterpart']
        self.assertEqual([row['fusion'] for row in rows], ['1.27'])

    def test_an_attribute_changed_since_the_export_is_a_finding(self):
        exported = self.write('exported.brd', _fusion(None, attributes='width="0.2" thermalwidth="0.4" '
                                                                       'isolate="0.3" rank="5"'))
        report = self.pair(_kicad([FILL]), _fusion([(FILL, [])]), exported=exported)
        self.assertEqual((report['status'], report['exit_code']), ('design_changed', 5))
        self.assertEqual(report['findings'][0],
                         'design changed: pour setting width of the pour of net GND on F.Cu: 0.2 -> 0.25')

    def test_a_rule_changed_since_the_export_is_a_finding(self):
        exported = self.write('exported.brd', _fusion(None, rules='<param name="mdWireWire" value="6mil"/>'))
        returned = _fusion([(FILL, [])], rules='<param name="mdWireWire" value="8mil"/>')
        report = self.pair(_kicad([FILL]), returned, exported=exported)
        self.assertEqual(report['findings'][0], 'design changed: design rule mdWireWire: 6mil -> 8mil')
        self.assertEqual(report['layers'][0]['status'], 'not_comparable')          # a rule bears on every layer
        same = self.pair(_kicad([FILL]), _fusion([(FILL, [])], rules='<param name="mdWireWire" value="0.1524mm"/>'),
                         exported=exported)
        self.assertEqual(same['exit_code'], 0)                                     # 6 mil written in millimetres
        more = self.pair(_kicad([FILL]), _fusion([(FILL, [])], rules='<param name="mdWireWire" value="6mil"/>'
                                                 '<param name="newRule" value="1"/>'), exported=exported)
        self.assertEqual(more['exit_code'], 0)                                     # a rule the export never stated
        self.assertEqual([(c['attribute'], c['note']) for c in more['returned_against_exported']['added_by_fusion']],
                         [('newRule', 'added by Fusion')])
        gone = self.pair(_kicad([FILL]), _fusion([(FILL, [])]), exported=exported)
        self.assertEqual(gone['findings'][0], 'design changed: design rule mdWireWire: 6mil -> None')

    def test_a_wrong_frame_shows_as_a_moved_outline_not_only_as_a_bad_fill(self):
        report = pour_fill.compare(self.write('board.kicad_pcb', _kicad([FILL])),
                                   self.write('fusion.brd', _fusion([(FILL, [])])), frame=(100.0, 81.0))
        self.assertEqual(report['pours'][0]['outline'], 'moved')
        self.assertEqual(report['pours'][0]['outline_distance_mm'], 1.0)
        self.assertTrue(any('away from the KiCad outline' in finding for finding in report['findings']))

    def test_a_stack_mismatch_is_bad_input(self):
        with self.assertRaises(pour_fill.PourFillError):
            self.pair(_kicad([FILL]), _fusion([(FILL, [])], stack=('1', '2', '303', '304')))

    def test_features_are_reported_side_by_side(self):
        features = {'features': [
            {'id': 'C', 'title': 'clearance to a pad', 'measures': [
                {'name': 'pour to the pad', 'kind': 'clearance', 'layer': 'F.Cu', 'net': 'GND',
                 'shape': {'rect': [112, 62, 3.4, 3.4]}}]},
            {'id': 'G', 'title': 'island', 'measures': [
                {'name': 'copper in the corner', 'kind': 'present', 'layer': 'F.Cu', 'net': 'GND',
                 'region': {'box': [103, 53, 105, 55]}}]}]}
        wider = [(109.9, 59.9), (109.9, 64.1), (114.1, 64.1), (114.1, 59.9)]            # 0.1 more clearance
        report = self.pair(_kicad([_slit(FILL, HOLE)]), _fusion([(FILL, [wider])]), features=features)
        found = {feature['id']: feature for feature in report['features']}
        self.assertEqual(found['G']['verdict'], 'same')
        self.assertEqual(found['C']['verdict'], 'differs')
        value = found['C']['values'][0]
        self.assertEqual((value['kicad'], value['fusion'], value['delta']), (0.3, 0.4, 0.1))
        self.assertTrue(any(finding.startswith('feature C') for finding in report['findings']))

    def test_features_of_an_unfilled_pour_are_not_verified(self):
        features = {'features': [{'id': 'G', 'title': 'island', 'measures': [
            {'name': 'copper', 'kind': 'present', 'layer': 'F.Cu', 'net': 'GND',
             'region': {'box': [103, 53, 105, 55]}}]}]}
        report = self.pair(_kicad([FILL]), _fusion(None), features=features)
        self.assertEqual(report['features'][0]['verdict'], 'not_verified')
        self.assertEqual(report['exit_code'], 6)

    def test_the_inputs_are_named_by_their_hashes(self):
        report = self.pair(_kicad([FILL]), _fusion([(FILL, [])]))
        for side in ('kicad', 'fusion'):
            self.assertEqual(len(report['inputs'][side]['sha256']), 64)
        self.assertEqual(report['inputs']['fusion']['container'], 'brd')

    def test_the_page_names_every_part(self):
        report = self.pair(_kicad([FILL]), _fusion([(FILL, [HOLE])]))
        page = pour_fill.markdown(report)
        for wanted in ('Verdict: **differs** (exit 5)', '## Per layer and net', 'F.Cu', 'sym. diff mm2',
                       '## Largest pieces of copper only one engine has', 'polygonpour isolate', '## Findings'):
            self.assertIn(wanted, page)


TOP = [(102, 52), (138, 52), (138, 78), (102, 78)]
BOTTOM = [(103, 53), (137, 53), (137, 77), (103, 77)]


def _kicad_design():
    """The KiCad side of the design below: one filled pour on each face."""
    zone = ('(zone (net "GND") (layer "%s") (uuid "aaaaaaaa-0000-0000-0000-00000000000%d") (hatch edge 0.5) '
            '(priority 1) (connect_pads (clearance 0.3)) (min_thickness 0.25) (filled_areas_thickness no) '
            '(fill yes (thermal_gap 0.254) (thermal_bridge_width 0.4) (island_removal_mode 0)) '
            '(polygon (pts %s)) (filled_polygon (layer "%s") (pts %s)))')
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") '
            '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)) %s %s)'
            % (zone % ('F.Cu', 1, _pts(ZONE), 'F.Cu', _pts(TOP)), zone % ('B.Cu', 2, _pts(ZONE), 'B.Cu', _pts(BOTTOM))))


def _design(saved_by_fusion=False, part_at=(10, 10), bottom_track=True, isolate='0.3', via_at=(20, 20),
            outline_width='0.1', keepout_x=30, rule='6mil', filled=None, bottom=BOTTOM, extra_track=''):
    """One small board in Fusion's frame, written by hand in one of two spellings.

    ``saved_by_fusion=False`` is the spelling of the exporter.  ``True`` is the
    same design as a file saved by Fusion reads: defaults left out, the library
    renamed and given a urn, the keep-out as a ``polygonshape`` with
    ``restrictlayers``, a coordinate re-rounded, a line and an outline started
    from the other end, an airwire on layer 19, ``hatchspacing`` and the stored
    fill added.  Every other argument is one edit a person could make.
    """
    filled = saved_by_fusion if filled is None else filled
    native = _native(ZONE)
    keepout = [(keepout_x, 5), (keepout_x + 4, 5), (keepout_x + 4, 9), (keepout_x, 9)]

    def fill(layer, ring):
        if not filled:
            return ''
        return ('<polygonfilldetails><polygonshape layer="%s"><polygonoutlineobjects>%s</polygonoutlineobjects>'
                '<polygonoutlinesegments>%s</polygonoutlinesegments><polygonholelist/></polygonshape>'
                '</polygonfilldetails>' % (layer, _vertices(_native(ring)), _vertices(_native(ring), True)))

    track = '<wire x1="5" y1="25" x2="15" y2="25" width="0.25" layer="304"/>' if bottom_track else ''
    rules = ('<designrules name="d"><param name="layerSetup" value="(1*64)"/>'
             '<param name="slThermalIsolate" value="10mil"/><param name="mdCopperDimension" value="40mil"/>'
             '<param name="mdWireWire" value="%s"/><layerstackup><layerdef layer="1" type="Signal"/>'
             '<layerdef layer="304" type="Signal"/></layerstackup></designrules>' % rule)
    if not saved_by_fusion:
        plain = ''.join('<wire x1="%s" y1="%s" x2="%s" y2="%s" width="%s" layer="20"/>' % (*a, *b, outline_width)
                        for a, b in (((0, 0), (40, 0)), ((40, 0), (40, 30)), ((40, 30), (0, 30)), ((0, 30), (0, 0))))
        plain += '<polygon width="0" layer="41">%s</polygon>' % _vertices(keepout)
        library = ('<library name="CurrentDesign"><packages><package name="U1">'
                   '<smd name="1" x="-1" y="0" rot="R0" stop="no" thermals="yes" dx="1.6" dy="1.2" layer="1" '
                   'roundness="0" cream="no"/>'
                   '<smd name="2" x="1" y="0" rot="R0" stop="no" thermals="yes" dx="1.6" dy="1.2" layer="1" '
                   'roundness="0" cream="no"/></package><package name="J1">'
                   '<pad name="1" x="0" y="0" rot="R0" stop="no" thermals="no" drill="0.9" diameter="1.8" '
                   'shape="round"/></package></packages></library>')
        elements = ('<element name="U1" library="CurrentDesign" package="U1" value="" x="%s" y="%s" rot="R90" '
                    'smashed="yes"/><element name="J1" library="CurrentDesign" package="J1" value="" x="30" y="20" '
                    'rot="R0" smashed="yes"/>' % part_at)
        pours = ''.join('<polygonpour layer="%s" width="0.25" thermalwidth="0.4" isolate="%s" rank="5" orphans="no">'
                        '<polygonoutlineobjects>%s</polygonoutlineobjects>%s</polygonpour>'
                        % (layer, value, _vertices(native), fill(layer, ring))
                        for layer, value, ring in (('1', isolate, TOP), ('304', '0.3', bottom)))
        copper = ('<wire x1="5" y1="15" x2="15" y2="15" width="0.25" layer="1"/>%s%s'
                  '<via x="%s" y="%s" drill="0.4" diameter="0.8" extent="1-64" shape="round"/>'
                  % (track, extra_track, *via_at))
    else:
        plain = ''.join('<wire x1="%s" y1="%s" x2="%s" y2="%s" layer="20" width="%s"/>' % (*b, *a, outline_width)
                        for a, b in (((0, 0), (40, 0)), ((40, 0), (40, 30)), ((40, 30), (0, 30)), ((0, 30), (0, 0))))
        turned = keepout[2:] + keepout[:2]
        plain += ('<polygonshape layer="41" restrictlayers="1"><polygonoutlineobjects>%s</polygonoutlineobjects>'
                  '<polygonoutlinesegments>%s</polygonoutlinesegments><polygonholelist/></polygonshape>'
                  % (_vertices(turned), _vertices(turned, True)))
        library = ('<library name="fusion_library-CurrentDesign" urn="urn:library:1"><packages><package name="U1">'
                   '<smd name="1" x="-1" y="0" dx="1.6" dy="1.2" layer="1" solderMask="off"/>'
                   '<smd name="2" x="1" y="0" dx="1.6" dy="1.2" layer="1" solderMask="off"/></package>'
                   '<package name="J1"><pad name="1" x="0" y="0" drill="0.9" diameter="1.8" thermals="no" '
                   'solderMask="off"/></package></packages></library>')
        elements = ('<element name="U1" library="fusion_library-CurrentDesign" library_urn="urn:library:1" '
                    'package="U1" value="" x="%s" y="%s" smashed="yes" rot="R90"/>'
                    '<element name="J1" library="fusion_library-CurrentDesign" library_urn="urn:library:1" '
                    'package="J1" value="" x="30.0000004" y="20" smashed="yes"/>' % part_at)
        started = native[1:] + native[:1]
        pours = ''.join('<polygonpour layer="%s" thermalwidth="0.4" width="0.25" isolate="%s" hatchspacing="1.27" '
                        'rank="5"><polygonoutlineobjects>%s</polygonoutlineobjects>%s</polygonpour>'
                        % (layer, value, _vertices(started), fill(layer, ring))
                        for layer, value, ring in (('1', isolate, TOP), ('304', '0.3', bottom)))
        track = track.replace('x1="5" y1="25" x2="15" y2="25"', 'x1="15" y1="25" x2="5" y2="25"')
        copper = ('<wire x1="5" y1="15" x2="15" y2="15" layer="1" width="0.25"/>%s%s'
                  '<via x="%s" y="%s" extent="1-64" drill="0.4" diameter="0.8"/>'
                  '<wire x1="9" y1="10" x2="30" y2="20" width="0" layer="19" extent="1-1"/>'
                  % (track, extra_track, *via_at))
    return ('<?xml version="1.0" encoding="utf-8"?><eagle version="9.7.0"><drawing><board><plain>%s</plain>'
            '<libraries>%s</libraries>%s<elements>%s</elements><signals><signal name="GND" class="0">'
            '<contactref element="U1" pad="1"/><contactref element="J1" pad="1"/>%s</signal>'
            '<signal name="SIG" class="0"><contactref element="U1" pad="2"/>%s</signal></signals>'
            '</board></drawing></eagle>' % (plain, library, rules, elements, pours, copper))


class DesignTest(_Files):
    """The returned design against the exported one, before any fill is judged."""

    def returned(self, features=None, exported=None, **edit):
        exported = self.write('exported.brd', _design(**(exported or {})))
        return pour_fill.compare(self.write('board.kicad_pcb', _kicad_design()),
                                 self.write('returned.brd', _design(saved_by_fusion=True, **edit)),
                                 frame=FRAME, exported=exported, features=features)

    def statuses(self, report):
        return {row['layer']: row['status'] for row in report['layers']}

    def test_the_design_as_fusion_saves_it_is_unchanged(self):
        # The negative control: every re-spelling a saved file was read to carry, and no edit.
        report = self.returned()
        design = report['returned_against_exported']
        self.assertEqual(design['changes'], [])
        self.assertEqual((design['verdict'], design['affected_layers']), ('unchanged', []))
        self.assertEqual((report['status'], report['exit_code'], report['findings']), ('within_tolerance', 0, []))
        self.assertEqual({kind: (row['exported'], row['returned'], row['unchanged'])
                          for kind, row in design['counts'].items()},
                         {'pad': (3, 3, 3), 'track': (2, 2, 2), 'via': (1, 1, 1), 'outline': (4, 4, 4),
                          'keep-out': (1, 1, 1), 'pour outline': (2, 2, 2)})
        self.assertEqual(sorted({(c['attribute'], c['note']) for c in design['added_by_fusion']}),
                         [('hatchspacing', 'added by Fusion'), ('orphans', 'the default, left out by Fusion')])
        self.assertEqual(self.statuses(report), {'F.Cu': 'within_tolerance', 'B.Cu': 'within_tolerance'})
        self.assertIn('Unchanged: every pad, track, via', pour_fill.markdown(report))

    def test_a_moved_part_is_named_first_and_only_its_layer_is_not_comparable(self):
        report = self.returned(part_at=(10.5, 10))
        self.assertEqual((report['status'], report['exit_code']), ('design_changed', 5))
        design = report['returned_against_exported']
        self.assertEqual([(c['kind'], c['what'], c['change'], c['moved_mm']) for c in design['changes']],
                         [('pad', 'U1.1', 'moved', 0.5), ('pad', 'U1.2', 'moved', 0.5)])
        self.assertEqual(design['changes'][0]['at_fusion_mm'], [10.0, 9.0])       # R90 puts pad 1 below the origin
        self.assertEqual(design['changes'][0]['at_kicad_mm'], [110.0, 71.0])
        self.assertEqual(design['affected_layers'], ['F.Cu'])
        self.assertTrue(report['findings'][0].startswith('design changed: pad U1.1 moved: surface pad 1.6 x 1.2 at '
                                                         '(10, 9), top, net GND'))
        self.assertEqual(self.statuses(report), {'F.Cu': 'not_comparable', 'B.Cu': 'within_tolerance'})
        top = next(row for row in report['layers'] if row['layer'] == 'F.Cu')
        self.assertEqual(top['reason'], 'not comparable: design changed on F.Cu')
        self.assertEqual((top['measured_status'], top['symmetric_difference_mm2']), ('within_tolerance', 0.0))
        page = pour_fill.markdown(report)
        self.assertIn('Verdict: **design changed** (exit 5)', page)
        self.assertLess(page.index('## Returned design against the exported design'), page.index('## Per layer and net'))
        self.assertIn('not comparable', page)

    def test_a_deleted_track_is_gone_and_a_drawn_one_is_new(self):
        report = self.returned(bottom_track=False)
        design = report['returned_against_exported']
        self.assertEqual([(c['kind'], c['change']) for c in design['changes']], [('track', 'gone')])
        self.assertEqual(report['findings'], ['design changed: track gone: track of net SIG on B.Cu, line (5, 25) to '
                                              '(15, 25), width 0.25'])
        self.assertEqual(self.statuses(report), {'F.Cu': 'within_tolerance', 'B.Cu': 'not_comparable'})
        drawn = self.returned(extra_track='<wire x1="2" y1="2" x2="3" y2="2" width="0.25" layer="1"/>')
        self.assertEqual([(c['kind'], c['change'], c['layers']) for c in drawn['returned_against_exported']['changes']],
                         [('track', 'new', ['F.Cu'])])
        self.assertEqual(drawn['exit_code'], 5)

    def test_a_changed_pour_setting_is_a_changed_design_not_a_fill_difference(self):
        report = self.returned(isolate='0.5')
        self.assertEqual((report['status'], report['exit_code']), ('design_changed', 5))
        self.assertEqual(report['findings'][0],
                         'design changed: pour setting isolate of the pour of net GND on F.Cu: 0.3 -> 0.5')
        self.assertEqual(report['returned_against_exported']['affected_layers'], ['F.Cu'])
        self.assertEqual(self.statuses(report), {'F.Cu': 'not_comparable', 'B.Cu': 'within_tolerance'})

    def test_a_default_stated_by_one_side_only_is_no_change_and_another_value_is(self):
        zero = self.returned(exported={'isolate': '0'}, isolate='0')          # read: saved without the attribute
        self.assertEqual(zero['returned_against_exported']['verdict'], 'unchanged')
        text = _design(saved_by_fusion=True).replace(' isolate="0.3"', '', 1)
        report = pour_fill.compare(self.write('board.kicad_pcb', _kicad_design()), self.write('returned.brd', text),
                                   frame=FRAME, exported=self.write('exported.brd', _design()))
        self.assertEqual(report['findings'][0],
                         'design changed: pour setting isolate of the pour of net GND on F.Cu: 0.3 -> 0')

    def test_a_via_the_outline_and_a_drill_bear_on_every_layer(self):
        for edit, kind in (({'via_at': (20, 21)}, 'via'), ({'outline_width': '0.2'}, 'outline')):
            with self.subTest(kind=kind):
                report = self.returned(**edit)
                design = report['returned_against_exported']
                self.assertEqual({c['kind'] for c in design['changes']}, {kind})
                self.assertEqual(design['affected_layers'], ['B.Cu', 'F.Cu'])
                self.assertEqual(set(self.statuses(report).values()), {'not_comparable'})

    def test_a_moved_keep_out_is_found_on_its_face(self):
        report = self.returned(keepout_x=31)
        design = report['returned_against_exported']
        self.assertEqual([(c['kind'], c['change'], c['layers']) for c in design['changes']],
                         [('keep-out', 'gone', ['F.Cu']), ('keep-out', 'new', ['F.Cu'])])
        self.assertIn('top copper area of 4 corners', design['changes'][0]['exported'])

    def test_a_fill_difference_on_an_untouched_layer_is_still_reported_after_the_change(self):
        smaller = [(103.2, 53.2), (136.8, 53.2), (136.8, 76.8), (103.2, 76.8)]
        report = self.returned(part_at=(10.5, 10), bottom=smaller)
        self.assertEqual(report['status'], 'design_changed')
        self.assertTrue(report['findings'][0].startswith('design changed: pad U1.1'))
        self.assertTrue(report['findings'][-1].startswith('fill on B.Cu / GND: '))
        self.assertEqual(self.statuses(report), {'F.Cu': 'not_comparable', 'B.Cu': 'differs'})

    def test_a_feature_on_a_changed_layer_is_not_comparable_and_the_other_is_judged(self):
        features = {'features': [
            {'id': 'T', 'title': 'top', 'measures': [{'name': 'copper', 'kind': 'present', 'layer': 'F.Cu',
                                                       'net': 'GND', 'region': {'box': [103, 53, 105, 55]}}]},
            {'id': 'B', 'title': 'bottom', 'measures': [{'name': 'copper', 'kind': 'present', 'layer': 'B.Cu',
                                                          'net': 'GND', 'region': {'box': [104, 54, 106, 56]}}]}]}
        report = self.returned(features=features, isolate='0.5')
        found = {feature['id']: feature for feature in report['features']}
        self.assertEqual((found['T']['verdict'], found['T']['measured_verdict']), ('not_comparable', 'same'))
        self.assertEqual(found['T']['reason'], 'not comparable: design changed on F.Cu')
        self.assertEqual(found['B']['verdict'], 'same')
        self.assertFalse(any(finding.startswith('feature') for finding in report['findings']))

    def test_an_unfilled_return_is_not_verified_and_a_changed_one_is_still_a_change(self):
        unfilled = self.returned(filled=False)
        self.assertEqual((unfilled['status'], unfilled['exit_code']), ('not_verified', 6))
        self.assertEqual(unfilled['returned_against_exported']['verdict'], 'unchanged')
        changed = self.returned(filled=False, part_at=(11, 10))
        self.assertEqual((changed['status'], changed['exit_code']), ('design_changed', 5))
        self.assertEqual(set(self.statuses(changed).values()), {'not_verified'})

    def test_without_the_exported_file_the_design_is_not_checked_and_the_page_says_so(self):
        report = pour_fill.compare(self.write('board.kicad_pcb', _kicad_design()),
                                   self.write('returned.brd', _design(saved_by_fusion=True, part_at=(11, 10))),
                                   frame=FRAME)
        self.assertIsNone(report['returned_against_exported'])
        self.assertEqual(report['exit_code'], 0)
        self.assertIn('Not checked: no exported file was given', pour_fill.markdown(report))

    def test_a_line_is_the_same_from_either_end_and_an_outline_from_any_corner(self):
        a = {'kind': 'k', 'key': (), 'numbers': (0.25,), 'ends': ((0.0, 0.0), (4.0, 3.0), 90.0), 'ring': None}
        b = dict(a, ends=((4.0, 3.0), (0.0, 0.0), -90.0))
        c = dict(a, ends=((4.0, 3.0), (0.0, 0.0), 90.0))                      # the arc bulges the other way
        self.assertTrue(pour_fill._same_item(a, b))
        self.assertFalse(pour_fill._same_item(a, c))
        ring = [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 3.0, 0.0), (0.0, 3.0, 0.0)]
        self.assertTrue(pour_fill._same_ring(ring, ring[2:] + ring[:2]))
        self.assertTrue(pour_fill._same_ring(ring, ring[::-1]))
        self.assertTrue(pour_fill._same_ring(ring, [(x + 5e-5, y, c) for x, y, c in ring]))
        self.assertFalse(pour_fill._same_ring(ring, [(x + 5e-4, y, c) for x, y, c in ring]))
        self.assertFalse(pour_fill._same_ring(ring, ring[:3]))


class ReturnFormTest(_Files):
    """Which saved form holds the fill, and what a file without one is told."""

    def container(self, name, text):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as inner:
            inner.writestr('PCB Document Asset[Active]/electron.BlobParts/ExtFile.1.brd', text)
            inner.writestr('Manifest.dat', b'm')
        return self.write(name, buffer.getvalue())

    def test_a_plain_board_without_a_fill_is_told_to_come_back_as_a_board_file(self):
        report = self.pair(_kicad([FILL]), _fusion(None))
        self.assertEqual(report['exit_code'], 6)
        self.assertEqual(report['inputs']['fusion']['form'], pour_fill.FILL_FORMS['brd'])
        self.assertIn('plain .brd, a form not proven to hold the fill', report['what_to_do'])
        self.assertIn('export the board as a Fusion board file (.fbrd) instead', report['what_to_do'])
        self.assertIn('What to do: ', pour_fill.markdown(report))

    def test_a_board_file_without_a_fill_was_not_filled_or_not_saved(self):
        report = pour_fill.compare(self.write('board.kicad_pcb', _kicad([FILL])),
                                   self.container('returned.fbrd', _fusion(None)), frame=FRAME)
        self.assertEqual((report['exit_code'], report['inputs']['fusion']['container']), (6, 'fbrd'))
        self.assertIn('the pours were not filled, or the board was not saved after filling', report['what_to_do'])
        self.assertIn('(.fbrd) again', report['what_to_do'])

    def test_a_filled_file_is_told_nothing(self):
        report = self.pair(_kicad([FILL]), _fusion([(FILL, [])]))
        self.assertIsNone(report['what_to_do'])
        self.assertEqual(pour_fill.RETURN_FORM, 'fbrd')
        self.assertTrue(pour_fill.FILL_FORMS[pour_fill.RETURN_FORM].startswith('proven'))
        self.assertTrue(pour_fill.FILL_FORMS['brd'].startswith('not proven'))

    def test_the_survey_counts_stored_fills_per_form_and_names_what_holds_no_board(self):
        filled = _fusion([(FILL, [])])
        files = [self.container('saved.fbrd', filled), self.write('plain.brd', _fusion(None)),
                 self.write('schematic.fsch', b'not a board'), self.work / 'absent.fbrd']
        survey = pour_fill.stored_fill_survey(files)
        rows = {row['file']: row for row in survey['files']}
        self.assertEqual((rows['saved.fbrd']['form'], rows['saved.fbrd']['pours'],
                          rows['saved.fbrd']['pours_with_stored_fill']), ('fbrd', 1, 1))
        self.assertEqual(rows['saved.fbrd']['board_sha256'], hashlib.sha256(filled.encode('utf-8')).hexdigest())
        self.assertEqual(rows['plain.brd']['pours_with_stored_fill'], 0)
        self.assertIsNone(rows['schematic.fsch']['form'])
        self.assertIn('unreadable', rows['absent.fbrd'])
        self.assertEqual(survey['forms']['fbrd']['verdict'], 'every pour holds a stored fill')
        self.assertEqual(survey['forms']['brd']['verdict'], '0 of 1 pours hold a stored fill')
        self.assertEqual(survey['forms']['f3z']['verdict'], 'no file of this form was read')
        twice = pour_fill.stored_fill_survey([files[0], self.container('the same again.fbrd', filled)])
        self.assertEqual(twice['files'][1]['copy_of'], str(files[0]))                 # the same bytes: one file
        self.assertEqual((twice['forms']['fbrd']['files'], twice['forms']['fbrd']['pours']), (1, 1))


class CommandTest(_Files):

    def run_main(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = pour_fill.main([str(a) for a in arguments])
        return code, out.getvalue(), err.getvalue()

    def test_each_exit_code_is_reachable(self):
        kicad = self.write('board.kicad_pcb', _kicad([FILL]))
        smaller = [(102.2, 52.2), (137.8, 52.2), (137.8, 77.8), (102.2, 77.8)]
        same = self.write('same.brd', _fusion([(FILL, [])]))
        other = self.write('other.brd', _fusion([(smaller, [])]))
        unfilled = self.write('unfilled.brd', _fusion(None))
        frame = ('--frame-mm', FRAME[0], FRAME[1])
        self.assertEqual(self.run_main(kicad, same, *frame)[0], 0)
        self.assertEqual(self.run_main(kicad, other, *frame)[0], 5)
        self.assertEqual(self.run_main(kicad, unfilled, *frame)[0], 6)
        code, out, err = self.run_main(kicad, self.work / 'absent.f3z', *frame)
        self.assertEqual((code, out), (2, ''))
        self.assertIn('error', err)
        self.assertEqual(self.run_main(self.write('not.kicad_pcb', 'x'), same, *frame)[0], 2)
        self.assertEqual(self.run_main(kicad)[0], 2)                               # a missing argument

    def test_the_frame_comes_from_the_export_report_and_is_never_fitted(self):
        kicad = self.write('board.kicad_pcb', _kicad([FILL]))
        same = self.write('same.brd', _fusion([(FILL, [])]))
        report = self.write('export-report.json', json.dumps({'frame_mm': list(FRAME)}))
        self.assertEqual(self.run_main(kicad, same, '--export-report', report)[0], 0)
        self.assertEqual(self.run_main(kicad, same)[0], 5)                         # frame 0 0: outlines moved
        self.assertEqual(self.run_main(kicad, same, '--export-report', report, '--frame-mm', 1, 2)[0], 2)
        self.assertEqual(self.run_main(kicad, same, '--export-report', self.write('empty.json', '{}'))[0], 2)

    def test_reports_are_written_where_asked_and_the_inputs_are_not_touched(self):
        kicad = self.write('board.kicad_pcb', _kicad([FILL]))
        fusion = self.write('same.brd', _fusion([(FILL, [])]))
        before = (kicad.read_bytes(), fusion.read_bytes())
        code, out, _ = self.run_main(kicad, fusion, '--frame-mm', *FRAME, '--json', self.work / 'out/r.json',
                                     '--markdown', self.work / 'out/r.md')
        self.assertEqual(code, 0)
        self.assertEqual((kicad.read_bytes(), fusion.read_bytes()), before)
        saved = json.loads((self.work / 'out/r.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['exit_code'], 0)
        self.assertEqual((self.work / 'out/r.md').read_text(encoding='utf-8'), out)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ['board.kicad_pcb', 'out', 'same.brd'])

    def test_tolerances_can_be_stated_and_a_negative_one_is_bad_input(self):
        kicad = self.write('board.kicad_pcb', _kicad([FILL]))
        smaller = [(102.1, 52.1), (137.9, 52.1), (137.9, 77.9), (102.1, 77.9)]
        other = self.write('other.brd', _fusion([(smaller, [])]))
        frame = ('--frame-mm', FRAME[0], FRAME[1])
        self.assertEqual(self.run_main(kicad, other, *frame)[0], 5)
        self.assertEqual(self.run_main(kicad, other, *frame, '--tol-edge-mm', 0.2)[0], 0)
        self.assertEqual(self.run_main(kicad, other, *frame, '--tol-edge-mm', 0.2, '--tol-area-pct', 0.5)[0], 5)
        self.assertEqual(self.run_main(kicad, other, *frame, '--tol-edge-mm', -1)[0], 2)

    def test_the_exported_file_must_be_the_one_the_export_report_names(self):
        kicad = self.write('board.kicad_pcb', _kicad_design())
        exported = self.write('exported.brd', _design())
        returned = self.write('returned.brd', _design(saved_by_fusion=True))
        good = self.write('good.json', json.dumps({
            'frame_mm': list(FRAME), 'outputs': {'exported.brd': hashlib.sha256(exported.read_bytes()).hexdigest()}}))
        stale = self.write('stale.json', json.dumps({'frame_mm': list(FRAME), 'outputs': {'exported.brd': '0' * 64}}))
        code, out, _ = self.run_main(kicad, returned, '--export-report', good, '--exported', exported)
        self.assertEqual(code, 0)
        self.assertIn('Unchanged: every pad', out)
        code, out, err = self.run_main(kicad, returned, '--export-report', stale, '--exported', exported)
        self.assertEqual((code, out), (2, ''))
        self.assertIn('not the file the export report names', err)
        moved = self.write('moved.brd', _design(saved_by_fusion=True, part_at=(12, 10)))
        code, out, _ = self.run_main(kicad, moved, '--export-report', good, '--exported', exported)
        self.assertEqual(code, 5)
        self.assertIn('Verdict: **design changed** (exit 5)', out)


if __name__ == '__main__':
    unittest.main()
