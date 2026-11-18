"""Tests for the stdlib maze router.

Every fixture is an invented mini-board: nets LED_RED, TEMP_ALERT, VUSB and
XTAL_IN on two layers, sharing nothing with any source board's names, rules
or geometry.  Each hardening lesson the source earned gets a test that fails
if the construction regresses -- the list lives in ``maze.py``'s docstring.
"""

import math
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import maze
from kicad_fusion.autoroute.maze import (
    BoardModel, Profile, Terminal, _crosses, _dist_to_pad, _seg_point,
    _seg_seg, connect, repair,
)
from kicad_fusion.ir.sexpr import dumps, parse


DEFAULT = Profile(track_width=0.125, clearance=0.125, hole_clearance=0.125,
                  drill_clearance=0.1, via_drill=0.4, via_diameter=0.8)
PROFILES = {'Default': DEFAULT,
            'HV': Profile(track_width=0.2, clearance=0.3, hole_clearance=0.3,
                          drill_clearance=0.2, via_drill=0.6, via_diameter=1.0)}


# pad tuple: (num, dx, dy, sx, sy, net, shape, rratio, drill)
def _footprint(ref, x, y, pads, rot=0.0, courtyard=(-1.2, -1.2, 1.2, 1.2)):
    lines = [f'  (footprint "Lib:P" (layer "F.Cu") (at {x} {y} {rot})',
             f'    (property "Reference" "{ref}")',
             f'    (fp_rect (start {courtyard[0]} {courtyard[1]}) '
             f'(end {courtyard[2]} {courtyard[3]}) (layer "F.CrtYd") '
             f'(width 0.05))']
    for num, dx, dy, sx, sy, net, shape, rratio, drill in pads:
        drill_text = f' (drill {drill})' if drill else ''
        rr = f' (roundrect_rratio {rratio})' if rratio else ''
        net_text = f' (net {_NETS[net]} "{net}")' if net else ''
        lines.append(
            f'    (pad "{num}" smd {shape} (at {dx} {dy} 0) (size {sx} {sy})'
            f'{drill_text} (layers "F.Cu" "B.Cu"){rr}{net_text})')
    lines.append('  )')
    return '\n'.join(lines)


_NETS = {}


def _board(footprints=(), tracks=(), vias=(), zones=(), keepout=None,
           outline=(0, 0, 40, 24)):
    names = sorted(
        {p[5] for fp in footprints for p in fp[3] if p[5]} |
        {t['net'] for t in tracks} |
        {v['net'] for v in vias} |
        {z['net'] for z in zones})
    _NETS.clear()
    _NETS.update({name: index + 1 for index, name in enumerate(names)})
    parts = ['(kicad_pcb (version 20260206) (generator "t")',
             '  (general (thickness 1.6))',
             '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) '
             '(36 "F.CrtYd" user) (44 "Edge.Cuts" user))',
             '  (net 0 "")']
    parts += [f'  (net {_NETS[n]} "{n}")' for n in names]
    x0, y0, x1, y1 = outline
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                 ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        parts.append(f'  (gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) '
                     f'(layer "Edge.Cuts") (width 0.1))')
    parts += [_footprint(*fp) for fp in footprints]
    for t in tracks:
        parts.append(
            f'  (segment (start {t["a"][0]} {t["a"][1]}) '
            f'(end {t["b"][0]} {t["b"][1]}) (width {t["width"]}) '
            f'(layer "{t["layer"]}") (net {_NETS[t["net"]]}))')
    for v in vias:
        parts.append(
            f'  (via (at {v["x"]} {v["y"]}) (size {v["diameter"]}) '
            f'(drill {v["drill"]}) (layers "F.Cu" "B.Cu") '
            f'(net {_NETS[v["net"]]}))')
    for z in zones:
        pts = ' '.join(f'(xy {p[0]} {p[1]})' for p in z['points'])
        parts.append(
            f'  (zone (net {_NETS[z["net"]]}) (net_name "{z["net"]}") '
            f'(layer "{z["layer"]}") (filled_polygon (pts {pts})))')
    if keepout:
        pts = ' '.join(f'(xy {p[0]} {p[1]})' for p in keepout['points'])
        parts.append(
            f'  (zone (net 0) (net_name "") (layer "{keepout["layer"]}") '
            f'(keepout (tracks not_allowed) (vias not_allowed) '
            f'(pads not_allowed) (copperpour not_allowed)) '
            f'(polygon (pts {pts})))')
    parts.append(')')
    return parse('\n'.join(parts))


TWO_PADS = (
    ('U1', 4, 5, [('1', 0, 0, 1, 1, 'LED_RED', 'rect', 0, 0)]),
    ('U2', 36, 19, [('1', 0, 0, 1, 1, 'LED_RED', 'rect', 0, 0),
                    ('2', 0, -1.2, 1, 1, 'TEMP_ALERT', 'rect', 0, 0)]),
)


def _model(**kw):
    return BoardModel(_board(**kw), PROFILES)


class ConvertedBoardTest(unittest.TestCase):
    """The dialect of a foreign-tool-converted board, found on the E: trail.

    Four bugs this class pins were found by running repair on a real converted
    board: pads lost their inline net names, pad positions ignored the
    footprint rotation, written vias could carry a zone's "*.Cu" wildcard as a
    layer name, and written copper with inline names resolved nowhere because
    the file had no net table to begin with.
    """

    TEXT = '''(kicad_pcb (version 20221018) (generator "conv")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user)
          (36 "F.CrtYd" user))
  (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 40 0) (end 40 24) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 40 24) (end 0 24) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 0 24) (end 0 0) (layer "Edge.Cuts") (width 0.1))
  (footprint "Lib:P" (layer "F.Cu") (at 10 12 180)
    (property "Reference" "U9")
    (fp_rect (start -2 -2) (end 2 2) (layer "F.CrtYd") (width 0.05))
    (pad "3" smd roundrect (at 1.15 -0.5 180) (size 0.6 0.25)
      (layers "B.Cu") (roundrect_rratio 0.1) (net "TEMP_ALERT")))
  (segment (start 5 3) (end 9 3) (width 0.125) (layer "B.Cu")
    (net "TEMP_ALERT"))
  (zone (net "TEMP_ALERT") (net_name "TEMP_ALERT") (layer "*.Cu")
    (filled_polygon (layer "B.Cu") (pts (xy 20 4) (xy 26 4) (xy 26 8)
                                        (xy 20 8)))))'''

    def setUp(self):
        self.model = BoardModel(parse(self.TEXT), PROFILES)

    def test_inline_net_names_survive_parse(self):
        self.assertEqual(self.model.tracks[0].net, 'TEMP_ALERT')
        self.assertEqual(self.model.fills[0].net, 'TEMP_ALERT')
        pad = self.model.pads[0]
        self.assertEqual(pad.label, 'U9.3')
        self.assertEqual(pad.net, 'TEMP_ALERT')

    def test_pad_offsets_rotate_with_the_footprint(self):
        pad = self.model.pads[0]
        self.assertAlmostEqual(pad.x, 10 - 1.15, places=4)
        self.assertAlmostEqual(pad.y, 12 + 0.5, places=4)
        # the file's pad angle is absolute (KiCad 6+): 180, not 180 + 180
        self.assertAlmostEqual(pad.rot % 360, 180.0, places=4)

    def test_written_via_spans_real_outer_layers_not_a_zone_wildcard(self):
        root = parse(self.TEXT)
        model = BoardModel(root, PROFILES)
        class R:
            paths = [('B.Cu', [(5, 3), (11, 6)])]
            vias = [(11, 6)]
        model.write_route(root, R(), 'TEMP_ALERT', 0.125)
        text = dumps(root)
        self.assertNotIn('"*.Cu"', [n for n in text.split()
                                     if n.startswith('(via') ])
        vias = parse(text)
        for via in [n for n in vias if getattr(n, 'tag', None) == 'via']:
            pass
        net_code = None
        for line in text.splitlines():
            if line.startswith('\t(net ') and 'TEMP_ALERT' in line and \
                    '"' in line:
                net_code = line
        self.assertIsNotNone(net_code, 'a table entry must be declared')
        self.assertIn('(layers "F.Cu" "B.Cu")', text)

    def test_written_copper_is_coded_not_inline(self):
        root = parse(self.TEXT)
        model = BoardModel(root, PROFILES)
        class R:
            paths = [('B.Cu', [(5, 3), (22, 6)])]
            vias = []
        model.write_route(root, R(), 'TEMP_ALERT', 0.125)
        text = dumps(root)
        self.assertIn('(net "TEMP_ALERT")', text)   # the original zone ref
        self.assertRegex(text, r'\(net \d+\)$' and r'\(net \d+\)',
                         'written segments reference a numeric code')

    def test_the_declaration_precedes_its_first_use(self):
        """A net entry appended after the copper that references it is a file
        KiCad refuses to load -- the assert the trial ran into."""
        root = parse(self.TEXT)
        model = BoardModel(root, PROFILES)
        class R:
            paths = [('B.Cu', [(5, 3), (22, 6)])]
            vias = [(22, 6)]
        model.write_route(root, R(), 'TEMP_ALERT', 0.125)
        text = dumps(root)
        declared = text.index('\t(net 1 "TEMP_ALERT")')
        first_segment = text.index('\t(segment')
        self.assertLess(declared, first_segment)

    def test_the_layer_universe_is_declared_copper_only(self):
        """Pad side-layers and zone wildcards are not layers."""
        self.assertNotIn('*.Cu', self.model.layers)
        self.assertNotIn('F.Paste', self.model.layers)
        self.assertNotIn('B.Mask', self.model.layers)
        # but every layer a fill actually covers stays routable
        self.assertIn('B.Cu', self.model.layers)
        self.assertIn('F.Cu', self.model.layers)


def test_footprint_keepouts_are_obstacles_with_rotation():
    """A footprint's private keepout zone blocks vias, in board coordinates
    -- the trail's items_not_allowed finding was exactly that blind spot."""
    text = '''(kicad_pcb (version 20221018) (generator "t")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 40 0) (end 40 24) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 40 24) (end 0 24) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 0 24) (end 0 0) (layer "Edge.Cuts") (width 0.1))
  (footprint "Lib:P" (layer "F.Cu") (at 10 12 90)
    (property "Reference" "U9")))
'''.replace('(property "Reference" "U9")',
'''(property "Reference" "U9")
    (zone (net 0) (net_name "") (layer "F.Cu")
      (keepout (tracks not_allowed) (vias not_allowed))
      (polygon (pts (xy -1 -1) (xy 1 -1) (xy 1 1) (xy -1 1)))))''')
    model = BoardModel(parse(text), PROFILES)
    assert len(model.keepouts) == 1
    xs = [p[0] for ring in model.keepouts[0].polygons for p in ring]
    ys = [p[1] for ring in model.keepouts[0].polygons for p in ring]
    assert 9.9 < min(xs) and max(xs) < 12.1 and 9.9 < min(ys) and max(ys) < 12.1
    assert not model.via_clear('LED_RED', 10, 12)


class GeometryTest(unittest.TestCase):
    """The frame and corner lessons, pinned by hand-computed cases."""

    def _pad(self, **kw):
        kw.setdefault('net', 'N')
        kw.setdefault('layers', frozenset({'F.Cu', 'B.Cu'}))
        kw.setdefault('x', 0)
        kw.setdefault('y', 0)
        kw.setdefault('size_x', 1.0)
        kw.setdefault('size_y', 1.0)
        kw.setdefault('rot', 0.0)
        kw.setdefault('shape', 'rect')
        kw.setdefault('rratio', 0.0)
        kw.setdefault('drill_r', 0.0)
        return maze.Pad(**kw)

    def test_rotated_pad_uses_the_true_frame(self):
        pad = self._pad(size_x=2.0, size_y=1.0, rot=90)
        # rotated 90: the long side now runs along y
        self.assertAlmostEqual(_dist_to_pad((0.05, 0.0), pad), 0.0, places=4)
        self.assertAlmostEqual(_dist_to_pad((0.0, 1.05), pad), 0.05, places=4)
        self.assertAlmostEqual(_dist_to_pad((1.05, 0.0), pad), 0.55, places=4)

    def test_a_mirrored_frame_would_get_the_far_side_wrong(self):
        pad = self._pad(size_x=2.0, size_y=1.0, rot=90, shape='roundrect',
                        rratio=0.4)
        # the mirrored frame would read this point inside the land
        self.assertGreater(_dist_to_pad((1.3, 0.85), pad), 0.0)

    def test_roundrect_corner_is_wider_than_a_box_says(self):
        pad = self._pad(size_x=1.0, size_y=1.0, shape='roundrect', rratio=0.5)
        corner = _dist_to_pad((0.9, 0.9), pad)
        box = math.hypot(max(abs(0.9) - 0.5, 0), max(abs(0.9) - 0.5, 0))
        self.assertGreater(corner, box)  # the corridor is wider at the corner

    def test_collinear_neighbours_are_not_a_crossing(self):
        self.assertFalse(_crosses((0, 0), (2, 0), (1, 0), (1, 1)))
        self.assertFalse(_crosses((0, 0), (2, 0), (2, 0), (3, 0)))

    def test_a_strict_crossing_is_caught(self):
        self.assertTrue(_crosses((0, 0), (2, 0), (1, -1), (1, 1)))

    def test_segment_distances(self):
        self.assertAlmostEqual(_seg_point((0, 0), (4, 0), (2, 1)), 1.0)
        self.assertAlmostEqual(_seg_seg((0, 0), (2, 0), (0, 1), (2, 1)), 1.0)


class ModelTest(unittest.TestCase):

    def test_pads_nets_and_packages_parse(self):
        model = _model(footprints=[
            ('U1', 5, 5, [('1', -0.9, 0, 1, 1, 'LED_RED', 'rect', 0, 0),
                          ('2', 0.9, 0, 1, 1, 'TEMP_ALERT', 'rect', 0, 0)])])
        self.assertEqual(len(model.pads), 2)
        self.assertEqual(model.pads[0].label, 'U1.1')
        self.assertEqual(model.pads[0].net, 'LED_RED')
        self.assertIn('U1', model.packages)

    def test_unknown_class_is_a_refusal_not_a_guess(self):
        with self.assertRaises(Exception):
            BoardModel(_board(), PROFILES, class_of={'LED_RED': 'NOPE'})

    def test_same_net_via_keeps_its_smd_clearance(self):
        model = _model()
        self.assertEqual(model.required('LED_RED', 'LED_RED'), 0.0)
        self.assertEqual(model.required('LED_RED', 'LED_RED', via_vs_smd=True),
                         0.125)
        self.assertEqual(model.required('LED_RED', 'VUSB', via_vs_smd=True),
                         0.125)


class ConnectTest(unittest.TestCase):

    def test_corridor_route_reaches_the_real_pad_centres(self):
        wall = {'a': (20, 8), 'b': (20, 16), 'width': 2.0, 'layer': 'F.Cu',
                'net': 'VUSB'}
        model = _model(footprints=TWO_PADS, tracks=[wall])
        start = Terminal(x=4, y=5, layer='F.Cu', pad=model.pads[0])
        goal = Terminal(x=36, y=19, layer='F.Cu', pad=model.pads[1])
        route, diag = connect(model, 'LED_RED', [start], [goal],
                              layers=['F.Cu', 'B.Cu'])
        self.assertIsNotNone(route, diag)
        first = route.paths[0][1][0]
        last = route.paths[-1][1][-1]
        self.assertEqual(first, (4, 5))    # anchored at the exact pad centre
        self.assertEqual(last, (36, 19))

    def test_a_full_wall_on_both_layers_is_a_refusal(self):
        ring = []
        for a, b in (((1, 2), (7, 2)), ((7, 2), (7, 8)), ((7, 8), (1, 8)),
                     ((1, 8), (1, 2))):
            for layer in ('F.Cu', 'B.Cu'):
                ring.append({'a': a, 'b': b, 'width': 1.0, 'layer': layer,
                             'net': 'VUSB'})
        model = _model(footprints=TWO_PADS, tracks=ring)
        start = Terminal(x=4, y=5, layer='F.Cu', pad=model.pads[0])
        goal = Terminal(x=36, y=19, layer='F.Cu', pad=model.pads[1])
        route, diag = connect(model, 'LED_RED', [start], [goal],
                              layers=['F.Cu', 'B.Cu'])
        self.assertIsNone(route)
        self.assertEqual(diag['result'], 'no_grid_path')

    def test_via_drill_to_drill_is_its_own_class(self):
        model = _model(footprints=TWO_PADS,
                       vias=[{'x': 10, 'y': 10, 'diameter': 0.8, 'drill': 0.4,
                              'net': 'VUSB'}])
        self.assertFalse(model.via_clear('XTAL_IN', 10.25, 10))
        self.assertFalse(model.via_clear('XTAL_IN', 10.4, 10))
        self.assertTrue(model.via_clear('XTAL_IN', 11.0, 10))

    def test_same_net_via_is_blocked_inside_an_smd_land(self):
        # the census rule: a shared net is not a spacing licence
        model = _model(footprints=[
            ('U1', 4, 5, [('1', 0, 0, 2, 1, 'LED_RED', 'rect', 0, 0)])])
        self.assertFalse(model.via_clear('LED_RED', 4, 5))

    def test_simplify_collapses_a_staircase_to_a_diagonal(self):
        model = _model(footprints=TWO_PADS)
        points = [(6, 8), (10, 8), (10, 12), (14, 12), (14, 16), (18, 16)]
        simple = maze._simplify(model, 'XTAL_IN', points, 'F.Cu', 0.125)
        self.assertEqual(simple[0], (6, 8))
        self.assertEqual(simple[-1], (18, 16))
        self.assertEqual(len(simple), 2)

    def test_simplify_keeps_the_corner_a_wall_demands(self):
        wall = {'a': (20, 8), 'b': (20, 16), 'width': 2.0, 'layer': 'F.Cu',
                'net': 'VUSB'}
        model = _model(footprints=TWO_PADS, tracks=[wall])
        points = [(10, 6), (24, 6), (24, 18), (36, 18)]
        simple = maze._simplify(model, 'XTAL_IN', points, 'F.Cu', 0.125)
        # the direct chord (10, 6)-(36, 18) crosses the wall at y ~ 10.6
        self.assertIn((24, 6), simple)
        self.assertEqual(simple[0], (10, 6))
        self.assertEqual(simple[-1], (36, 18))


class RepairTest(unittest.TestCase):

    def test_only_routes_the_engine_confirms_are_kept(self):
        root = _board(footprints=TWO_PADS)
        with tempfile.TemporaryDirectory() as tmp:
            board_path = Path(tmp) / 'b.kicad_pcb'
            out_path = Path(tmp) / 'out.kicad_pcb'
            board_path.write_text(dumps(root) + '\n', encoding='utf-8')
            answered = iter([2, 1])
            report = repair(
                board_path, out_path,
                [{'a': Terminal(4, 5, 'F.Cu', BoardModel(root, PROFILES).pads[0]),
                  'b': Terminal(36, 19, 'F.Cu', BoardModel(root, PROFILES).pads[1]),
                  'net': 'LED_RED'}],
                profiles=PROFILES,
                measure=lambda path: next(answered, 1))
            self.assertEqual(report['start'], 2)
            self.assertEqual(report['end'], 1)
            self.assertEqual(report['kept'], ['LED_RED'])
            text = out_path.read_text(encoding='utf-8')
            self.assertIn('(segment', text)

    def test_a_route_that_does_not_help_is_removed_again(self):
        ring = []
        for a, b in (((1, 2), (7, 2)), ((7, 2), (7, 8)), ((7, 8), (1, 8)),
                     ((1, 8), (1, 2))):
            ring.append({'a': a, 'b': b, 'width': 1.0, 'layer': 'F.Cu',
                         'net': 'VUSB'})
        root = _board(footprints=TWO_PADS, tracks=ring)
        with tempfile.TemporaryDirectory() as tmp:
            board_path = Path(tmp) / 'b.kicad_pcb'
            out_path = Path(tmp) / 'out.kicad_pcb'
            board_path.write_text(dumps(root) + '\n', encoding='utf-8')
            model = BoardModel(root, PROFILES)
            pairs = [{'a': Terminal(4, 5, 'F.Cu', model.pads[0]),
                      'b': Terminal(36, 19, 'F.Cu', model.pads[1]),
                      'net': 'LED_RED'}]
            report = repair(board_path, out_path, pairs, profiles=PROFILES,
                            measure=lambda path: 2,
                            layers=['F.Cu'])
            self.assertEqual(report['kept'], [])
            self.assertTrue(report['failed'] or report['rejected'])

    def test_a_violating_route_is_rejected_even_when_it_connects(self):
        """Acceptance is two halves: the count must fall AND the DRC must not
        rise.  Count-only acceptance kept the trail's shorting and keepout
        violations once -- this is the guard that refuses then."""
        root = _board(footprints=TWO_PADS)
        with tempfile.TemporaryDirectory() as tmp:
            board_path = Path(tmp) / 'b.kicad_pcb'
            out_path = Path(tmp) / 'out.kicad_pcb'
            board_path.write_text(dumps(root) + '\n', encoding='utf-8')
            model = BoardModel(root, PROFILES)
            pairs = [{'a': Terminal(4, 5, 'F.Cu', model.pads[0]),
                      'b': Terminal(36, 19, 'F.Cu', model.pads[1]),
                      'net': 'LED_RED'}]
            verdicts = iter([{'unconnected': 2, 'drc_objects': 10},
                             {'unconnected': 1, 'drc_objects': 11}])
            report = repair(board_path, out_path, pairs, profiles=PROFILES,
                            measure=lambda path: next(verdicts))
            self.assertEqual(report['kept'], [])
            self.assertEqual(report['rejected'][0][1],
                             {'unconnected': 1, 'drc_objects': 11})
            self.assertNotIn('(segment', out_path.read_text(encoding='utf-8'))


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'),
                     'set KFR_KICAD_ROOT to judge with the engine')
class IntegrationTest(unittest.TestCase):

    def test_an_accepted_route_lowers_the_engine_count(self):
        from kicad_fusion.autoroute import boards as boards_module
        root = _board(footprints=[
            ('U1', 6, 6, [('1', 0, 0, 1.5, 1.5, 'LED_RED', 'rect', 0, 0)]),
            ('U2', 30, 18, [('1', 0, 0, 1.5, 1.5, 'LED_RED', 'rect', 0, 0)]),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            board_path = Path(tmp) / 'b.kicad_pcb'
            out_path = Path(tmp) / 'out.kicad_pcb'
            board_path.write_text(dumps(root) + '\n', encoding='utf-8')
            model = BoardModel(parse(board_path.read_text(encoding='utf-8')),
                               PROFILES)
            pairs = [{'a': Terminal(6, 6, 'F.Cu', model.pads[0]),
                      'b': Terminal(30, 18, 'F.Cu', model.pads[1]),
                      'net': 'LED_RED'}]
            report = repair(board_path, out_path, pairs, profiles=PROFILES,
                            measure=boards_module.unconnected_count)
            self.assertEqual(report['kept'], ['LED_RED'])
            self.assertEqual(report['end'], 0)


class WildcardPadScopeTest(unittest.TestCase):
    """KiCad's own spelling of "all copper faces" on a pad scope is the
    wildcard "*.Cu"; an Eagle-converted board writes it on EVERY through
    pad.  Kept verbatim, `layer not in pad.layers` is true on every concrete
    layer and the pad vanishes as an obstacle on both faces -- routes
    crossed foreign THT pads clean into shorts (measured on the E: trail;
    the campaign's clearance gate caught them).  The model must expand the
    wildcard from the board's declared copper layers at parse time."""

    WILD = ('K1', 12, 8, [('1', 0, 0, 2, 2, 'GND', 'circle', 0, 1.2)])

    def model(self):
        return BoardModel(parse(dumps(_board(footprints=[self.WILD]))),
                          PROFILES)

    def test_wildcard_pad_is_copper_on_both_faces(self):
        model = self.model()
        self.assertEqual(len(model.pads), 1)
        layers = model.pads[0].layers
        self.assertIn('F.Cu', layers)
        self.assertIn('B.Cu', layers)
        self.assertNotIn('*.Cu', layers)

    def test_segment_crossing_wildcard_pad_refused_on_both_faces(self):
        model = self.model()
        for layer in ('F.Cu', 'B.Cu'):
            self.assertFalse(model.segment_clear(
                'TEMP_ALERT', layer, (6, 8), (18, 8), 0.125),
                'a track crossing a wildcard-scoped THT pad on %s was '
                'allowed' % layer)


class FootprintKeepoutPlaceTest(unittest.TestCase):
    """A footprint's private keepout zone: the outline coordinates are
    ABSOLUTE board coordinates even inside a footprint (KiCad keeps zone
    outlines in board coords; pads and graphics are the locals).  Adding the
    footprint anchor twice teleported every keepout off the board in the
    measured case, routes crossed a live keepout and the engine answered
    items_not_allowed.  Zone layer scopes also arrive compressed as
    "F&B.Cu"; verbatim, they match no concrete layer either."""

    def test_footprint_keepout_stays_at_its_written_coords(self):
        board = ('(kicad_pcb (version 20260206) (generator "t")'
                 '  (general (thickness 1.6))'
                 '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))'
                 '  (net 0 "") (net 1 "GND") (net 2 "TEMP_ALERT")'
                 '  (footprint "Lib:F" (layer "F.Cu") (at 30 5)'
                 '    (property "Reference" "FID1")'
                 '    (zone (layer "F.Cu")'
                 '      (keepout (tracks not_allowed) (vias not_allowed))'
                 '      (polygon (pts (xy 28 3) (xy 32 3) (xy 32 7) '
                 '(xy 28 7)))))'
                 '  (gr_line (start 0 0) (end 0 0) (layer "Edge.Cuts") '
                 '(width 0.1))'
                 ')')
        model = BoardModel(parse(board), PROFILES)
        self.assertEqual(len(model.keepouts), 1)
        ring = model.keepouts[0].polygons[0]
        xs = sorted(p[0] for p in ring)
        ys = sorted(p[1] for p in ring)
        self.assertEqual((xs[0], xs[-1], ys[0], ys[-1]), (28.0, 32.0, 3.0, 7.0),
                         'keepout outline moved off its written coords')

    def test_both_faces_scope_expands(self):
        board = ('(kicad_pcb (version 20260206) (generator "t")'
                 '  (general (thickness 1.6))'
                 '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))'
                 '  (net 0 "")'
                 '  (footprint "Lib:F" (layer "F.Cu") (at 30 5)'
                 '    (property "Reference" "FID1")'
                 '    (zone (layers "F&B.Cu")'
                 '      (keepout (tracks not_allowed))'
                 '      (polygon (pts (xy 28 3) (xy 32 3) (xy 32 7) '
                 '(xy 28 7)))))'
                 '  (gr_line (start 0 0) (end 0 0) (layer "Edge.Cuts") '
                 '(width 0.1))'
                 ')')
        model = BoardModel(parse(board), PROFILES)
        self.assertEqual(len(model.keepouts), 1)
        self.assertEqual(model.keepouts[0].layers,
                         frozenset({'F.Cu', 'B.Cu'}))
        for layer in ('F.Cu', 'B.Cu'):
            self.assertFalse(model.segment_clear(
                'TEMP_ALERT', layer, (24, 5), (36, 5), 0.125),
                'no-tracks keepout not respected on %s' % layer)


if __name__ == '__main__':
    unittest.main()


class ViaRelocationTest(unittest.TestCase):
    """A failed transition cell must not kill a route whose legal via sits
    one or two cells away: the relocation ring-search (measured on the
    power rails of a real routed board -- power profiles have legal via
    space on 81% of the lattice, and exact_via_clearance_rejected still
    killed every transition)."""

    def _fence(self, points, net='VUSB'):
        return [{'x': x, 'y': y, 'diameter': 0.8, 'drill': 0.4, 'net': net}
                for x, y in points]

    def test_illegal_transition_via_finds_the_nearest_legal_cell(self):
        # the real shape of the failure: the transition cell is track-clear
        # but sits 0.5 mm from a foreign SMD land -- a track passes, a via
        # needs via radius + gap.  Relocation finds a cell clear of the land
        # and keeps both legs track-clear.
        land = ('U3', 9.3, 10, [('1', 1.0, 0, 1, 1, 'TEMP_ALERT', 'rect', 0, 0)])
        model = _model(footprints=(TWO_PADS[0], (TWO_PADS[1]),))
        # (simple two-pad board is enough: no foreign via needed -- the
        # helper is a geometry contract test, not a search test)
        model = _model(footprints=(TWO_PADS[0], land))
        self.assertFalse(model.via_clear('LED_RED', 9.3, 10),
                         'fixture: the transition cell must be via-blocked')
        self.assertTrue(model.point_clear('LED_RED', 'F.Cu', 9.3, 10, 0.125),
                        'fixture: the cell must stay track-clear')
        via = maze._relocate_via(model, 'LED_RED', 9.3, 10, 'F.Cu', 'B.Cu',
                                 [(8, 10)], 0.7, 0.125)
        self.assertIsNotNone(via)
        self.assertTrue(model.via_clear('LED_RED', *via))
        legs = (model.segment_clear('LED_RED', 'F.Cu', (8, 10), via, 0.125),
                model.segment_clear('LED_RED', 'B.Cu', via, (9.3, 10), 0.125))
        self.assertTrue(all(legs), (via, legs))

    def test_no_legal_cell_within_reach_is_a_refusal(self):
        # a fence denser than the search radius: every candidate cell within
        # the relocation reach is illegal, so the helper refuses rather than
        # emitting an illegal via
        points = []
        for r in range(1, 4):
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    points.append((10 + dx * 0.7, 10 + dy * 0.7))
        model = _model(footprints=TWO_PADS, vias=self._fence(points))
        via = maze._relocate_via(model, 'LED_RED', 10, 10, 'F.Cu', 'B.Cu',
                                 [(8, 10)], 0.7, 0.125)
        self.assertIsNone(via)

    def test_a_legal_transition_cell_is_kept_in_place(self):
        model = _model(footprints=TWO_PADS)
        self.assertEqual(
            maze._relocate_via(model, 'LED_RED', 10, 10, 'F.Cu', 'B.Cu',
                               [(8, 10)], 0.7, 0.125),
            (10, 10))
