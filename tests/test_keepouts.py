"""Keepouts across the Fusion <-> KiCad conversions: nothing lost, nothing multiplied.

Three things are proved here, each on invented data.

*Import.*  Fusion says which copper layers a restrict binds in ``restrictlayers``;
the normalizer turns that into the legacy shapes KiCad's importer reads, and
refuses what those cannot say.  Which layer is a face is read from the stack,
also where a blind-via stack writes via depths around it.

*Export.*  One native restrict per rule area and layer -- a copper keepout gets
no via restrict of its own.  A rule area a restrict cannot state is refused, with
the rule area named; one that is written as several restricts, or not at all, is
reported in the build report.

*Round trip and repair.*  KiCad -> native XML -> KiCad returns the same multiset
of keepouts, twice, for every rule area a restrict states as one shape; what is
written per face or per outline returns split, with the same constraints, and
does not change again.  The duplicate remover takes exact repeats and nothing
else.

Two tiers, like the rest of the suite.  The default tier needs no KiCad: where a
round trip needs the importer it uses ``_importer_model`` below, a few lines that
state the importer's three measured rules (41 is a top copper keepout, 42 a
bottom one, 43 a via keepout on every copper layer).  A model that agrees with
the code under test proves little, so the integration tier repeats the import,
the round trip and the repair with the real engine; it is skipped unless
``KFR_KICAD_ROOT`` is set.
"""

import copy
import os
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, boards
from kicad_fusion.emit import fusion_board
from kicad_fusion.ir import sexpr
from kicad_fusion.ir.eagle_compat import EagleCompatError, normalize_for_kicad
from kicad_fusion.ir.fusion_native import projection
from kicad_fusion.verify import keepouts


# --- import: restrictlayers -------------------------------------------------

def _source(package='', plain='', setup='(1+2*63+64)', mirrored='MR180'):
    """An invented four-layer board in Fusion's spelling.

    The layer table names the bottom copper layer 304 while ``layerSetup`` -- and
    ``restrictlayers`` -- call it 64.  One package, placed once on each face.
    """
    rules = f'<param name="layerSetup" value="{setup}"/>' if setup else ''
    return f'''<?xml version="1.0" encoding="utf-8"?>
<eagle version="9.7.0"><drawing>
<layers>
<layer number="1" name="Top" color="4" fill="1" visible="yes" active="yes"/>
<layer number="2" name="Inner1" color="4" fill="1" visible="yes" active="yes"/>
<layer number="303" name="Inner2" color="4" fill="1" visible="yes" active="yes"/>
<layer number="304" name="Bottom" color="1" fill="1" visible="yes" active="yes"/>
<layer number="20" name="BoardOutline" color="24" fill="1" visible="yes" active="yes"/>
<layer number="21" name="SilkscreenTop" color="7" fill="1" visible="yes" active="yes"/>
<layer number="41" name="RestrictCopper" color="4" fill="10" visible="yes" active="yes"/>
<layer number="42" name="RestrictBottom" color="1" fill="11" visible="yes" active="yes"/>
<layer number="43" name="RestrictVias" color="2" fill="9" visible="yes" active="yes"/>
</layers>
<board>
<plain>
<wire x1="0" y1="0" x2="60" y2="0" width="0" layer="20"/>
<wire x1="60" y1="0" x2="60" y2="40" width="0" layer="20"/>
<wire x1="60" y1="40" x2="0" y2="40" width="0" layer="20"/>
<wire x1="0" y1="40" x2="0" y2="0" width="0" layer="20"/>
{plain}
</plain>
<libraries><library name="L"><packages><package name="P">
<smd name="1" x="0" y="0" dx="1" dy="1" layer="1"/>
{package}
</package></packages></library></libraries>
<designrules name="d">{rules}
<layerstackup>
<layerdef layer="1" type="Signal"/><layerdef layer="2" type="Signal"/>
<layerdef layer="303" type="Signal"/><layerdef layer="304" type="Signal"/>
</layerstackup>
</designrules>
<elements>
<element name="A1" library="L" package="P" value="" x="10" y="10"/>
<element name="B1" library="L" package="P" value="" x="30" y="10" rot="{mirrored}"/>
</elements>
<signals/>
</board></drawing></eagle>'''.encode()


def _circle(layers, layer='41'):
    listed = '' if layers is None else f' restrictlayers="{layers}"'
    return f'<circle x="0" y="0" radius="1.5" width="0" layer="{layer}"{listed}/>'


def _shape(layers, layer='41', at=(50, 30), holes=False):
    """A board-level restrict the way Fusion saves one: a ``<polygonshape>``."""
    x, y = at
    listed = '' if layers is None else f' restrictlayers="{layers}"'
    hole = '<polygonholelist><polygonhole/></polygonholelist>' if holes else ''
    return (f'<polygonshape layer="{layer}"{listed}><polygonoutlineobjects>'
            f'<vertex x="{x - 1}" y="{y - 1}"/><vertex x="{x + 1}" y="{y - 1}"/>'
            f'<vertex x="{x + 1}" y="{y + 1}"/><vertex x="{x - 1}" y="{y + 1}"/>'
            f'</polygonoutlineobjects><polygonoutlinesegments/>{hole}</polygonshape>')


def _restricts(data, where):
    """``[(tag, layer, restrictlayers)]`` of the restrict shapes under ``where``."""
    notes = {}
    root = ET.fromstring(normalize_for_kicad(data, notes)[0])
    path = {'package': 'drawing/board/libraries/library/packages/package',
            'plain': 'drawing/board/plain'}[where]
    found = [(node.tag, node.get('layer'), node.get('restrictlayers'))
             for node in root.find(path) if node.get('layer') in ('41', '42', '43')]
    return found, notes['restricts']


class RestrictLayersOnAPackageShapeTest(unittest.TestCase):
    """The form measured in a footprint: a circle on layer 41 with the attribute."""

    def test_the_top_layer_stays_a_top_restrict(self):
        found, notes = _restricts(_source(package=_circle('1')), 'package')
        self.assertEqual(found, [('circle', '41', None)])
        self.assertEqual(notes, {'restrictlayers_top': 1})

    def test_the_bottom_layer_becomes_a_bottom_restrict(self):
        found, notes = _restricts(_source(package=_circle('64')), 'package')
        self.assertEqual(found, [('circle', '42', None)])
        self.assertEqual(notes, {'restrictlayers_bottom': 1})

    def test_both_faces_become_two_shapes_with_the_same_geometry(self):
        data = _source(package=_circle('1,64'))
        found, notes = _restricts(data, 'package')
        self.assertEqual(found, [('circle', '41', None), ('circle', '42', None)])
        self.assertEqual(notes, {'restrictlayers_top_and_bottom': 1})
        root = ET.fromstring(normalize_for_kicad(data)[0])
        circles = root.findall('.//package/circle')
        geometry = [{k: v for k, v in c.attrib.items() if k != 'layer'} for c in circles]
        self.assertEqual(geometry[0], geometry[1])
        self.assertEqual(geometry[0], {'x': '0', 'y': '0', 'radius': '1.5', 'width': '0'})

    def test_an_inner_layer_is_refused_and_named(self):
        for listed in ('2', '1,63', '1,2,64'):
            with self.assertRaisesRegex(EagleCompatError,
                                        r"<circle> on layer 41 of package 'P' "
                                        r'restricts inner copper layer (2|63)'):
                normalize_for_kicad(_source(package=_circle(listed)))

    def test_the_attribute_decides_even_on_the_legacy_bottom_layer(self):
        found, _ = _restricts(_source(package=_circle('1', layer='42')), 'package')
        self.assertEqual(found, [('circle', '41', None)])

    def test_a_shape_without_the_attribute_is_left_exactly_as_it_was(self):
        for layer in ('41', '42', '43'):
            data = _source(package=_circle(None, layer=layer))
            found, notes = _restricts(data, 'package')
            self.assertEqual(found, [('circle', layer, None)])
            self.assertEqual(notes, {})

    def test_the_numbers_are_read_from_the_stack_not_assumed(self):
        # A standard two-layer stack calls its bottom 16; 64 is then no layer at all.
        found, _ = _restricts(_source(package=_circle('1,16'), setup='(1*16)'), 'package')
        self.assertEqual(found, [('circle', '41', None), ('circle', '42', None)])
        with self.assertRaisesRegex(EagleCompatError, 'copper layer 64, which is not in the stack'):
            normalize_for_kicad(_source(package=_circle('1,64'), setup='(1*16)'))
        # ...and the layer *table's* name for the bottom is not the measured numbering.
        with self.assertRaisesRegex(EagleCompatError, 'copper layer 304, which is not in'):
            normalize_for_kicad(_source(package=_circle('304')))

    def test_what_cannot_be_resolved_is_refused_never_dropped(self):
        cases = {
            'names no copper layer': _source(package=_circle('')),
            'names no copper layer.': _source(package=_circle('top')),
            'no layerSetup': _source(package=_circle('1'), setup=None),
            'only understood on a copper restrict': _source(package=_circle('1', layer='43')),
            'no keepout from a <wire>': _source(
                package='<wire x1="0" y1="0" x2="1" y2="1" width="0.5" layer="41" '
                        'restrictlayers="1"/>'),
        }
        for reason, data in cases.items():
            with self.assertRaisesRegex(EagleCompatError, reason.rstrip('.')):
                normalize_for_kicad(data)


class BlindViaStackTest(unittest.TestCase):
    """A blind-via stack writes via depths around the stack: ``[2:1+2*63+64:63]``.

    Read as "first number top, last number bottom" that setup makes layer 2 the
    top and 63 the bottom: an inner-layer restrict became a face keepout without
    a word and the real faces were refused as inner.  The depths are not layers.
    """

    SETUPS = ('[2:1+2*63+64:63]',            # blind from both faces
              '[2:1+(2*63)+64]',             # blind from the top only
              '[1+(2*63)+64:63]')            # from the bottom only

    def _both_forms(self, listed, setup):
        package, _ = _restricts(_source(package=_circle(listed), setup=setup), 'package')
        plain, _ = _restricts(_source(plain=_shape(listed), setup=setup), 'plain')
        return [layer for _, layer, _ in package], [layer for _, layer, _ in plain]

    def test_the_faces_are_the_ends_of_the_stack_not_of_the_text(self):
        for setup in self.SETUPS:
            self.assertEqual(self._both_forms('1', setup), (['41'], ['41']), setup)
            self.assertEqual(self._both_forms('64', setup), (['42'], ['42']), setup)
            self.assertEqual(self._both_forms('1,64', setup),
                             (['41', '42'], ['41', '42']), setup)

    def test_the_layers_a_blind_via_reaches_are_inner_and_refused(self):
        for setup in self.SETUPS:
            for listed, inner in (('2', 2), ('63', 63), ('1,2', 2), ('63,64', 63)):
                for data in (_source(package=_circle(listed), setup=setup),
                             _source(plain=_shape(listed), setup=setup)):
                    with self.assertRaisesRegex(
                            EagleCompatError, f'restricts inner copper layer {inner} ',
                            msg=(setup, listed)):
                        normalize_for_kicad(data)

    def test_a_deeper_stack_with_nested_spans(self):
        setup = '[2:1+((2*3)+(4*5))+6:5]'
        self.assertEqual(self._both_forms('1,6', setup), (['41', '42'], ['41', '42']))
        for listed in ('2', '5'):
            with self.assertRaisesRegex(EagleCompatError, 'restricts inner copper layer'):
                normalize_for_kicad(_source(plain=_shape(listed), setup=setup))

    def test_a_setup_that_is_not_a_stack_is_refused_not_guessed(self):
        # A colon outside the bracket form; a layer written twice.
        for setup in ('(1:2*63+64)', '[2:1+2*63+2:63]'):
            with self.assertRaisesRegex(EagleCompatError, 'layerSetup .* is not a stack'):
                normalize_for_kicad(_source(plain=_shape('1'), setup=setup))
            # Stack normalization also needs this reading: absence of a
            # restrictlayers attribute must not permit unmapped copper.
            with self.assertRaisesRegex(EagleCompatError, 'layerSetup .* is not a stack'):
                _restricts(_source(plain=_shape(None), setup=setup), 'plain')


class RestrictLayersOnABoardLevelShapeTest(unittest.TestCase):
    """The form Fusion saves on the board: a ``<polygonshape>``."""

    def test_the_top_layer(self):
        found, notes = _restricts(_source(plain=_shape('1')), 'plain')
        self.assertEqual(found, [('polygon', '41', None)])
        self.assertEqual(notes, {'polygonshape_to_polygon': 1, 'restrictlayers_top': 1})

    def test_the_bottom_layer(self):
        found, _ = _restricts(_source(plain=_shape('64')), 'plain')
        self.assertEqual(found, [('polygon', '42', None)])

    def test_both_faces_keep_every_vertex_twice(self):
        data = _source(plain=_shape('1,64'))
        found, _ = _restricts(data, 'plain')
        self.assertEqual(found, [('polygon', '41', None), ('polygon', '42', None)])
        root = ET.fromstring(normalize_for_kicad(data)[0])
        rings = [[(v.get('x'), v.get('y')) for v in polygon.findall('vertex')]
                 for polygon in root.findall('drawing/board/plain/polygon')]
        self.assertEqual(rings[0], [('49', '29'), ('51', '29'), ('51', '31'), ('49', '31')])
        self.assertEqual(rings[0], rings[1])
        self.assertIsNone(root.find('.//polygonshape'))

    def test_an_inner_layer_is_refused_and_named(self):
        with self.assertRaisesRegex(EagleCompatError,
                                    '<polygonshape> on layer 41 of the board '
                                    'restricts inner copper layer 63'):
            normalize_for_kicad(_source(plain=_shape('1,63')))

    def test_a_native_shape_without_the_attribute_still_becomes_importable(self):
        # The importer discards <polygonshape> outright; a via restrict saved in
        # that form would vanish without this.
        for layer in ('41', '42', '43'):
            found, notes = _restricts(_source(plain=_shape(None, layer=layer)), 'plain')
            self.assertEqual(found, [('polygon', layer, None)])
            self.assertEqual(notes, {'polygonshape_to_polygon': 1})

    def test_a_native_shape_on_another_layer_is_not_touched(self):
        root = ET.fromstring(normalize_for_kicad(_source(plain=_shape(None, layer='21')))[0])
        self.assertIsNotNone(root.find('drawing/board/plain/polygonshape'))

    def test_a_hole_in_a_restrict_is_refused(self):
        with self.assertRaisesRegex(EagleCompatError, 'has holes'):
            normalize_for_kicad(_source(plain=_shape('1', holes=True)))

    def test_a_rectangle_becomes_its_four_corners(self):
        # The importer keeps a restrict rectangle in a package and drops it on the board.
        rectangle = ('<rectangle x1="10" y1="20" x2="14" y2="22" layer="41" '
                     'restrictlayers="64" rot="R90"/>')
        data = _source(plain=rectangle)
        found, notes = _restricts(data, 'plain')
        self.assertEqual(found, [('polygon', '42', None)])
        self.assertEqual(notes, {'rectangle_to_polygon': 1, 'restrictlayers_bottom': 1})
        root = ET.fromstring(normalize_for_kicad(data)[0])
        ring = {(float(v.get('x')), float(v.get('y')))
                for v in root.findall('drawing/board/plain/polygon/vertex')}
        # 4 x 2 about (12, 21), a quarter turn: 2 x 4 about the same centre.
        self.assertEqual(ring, {(11.0, 19.0), (13.0, 19.0), (13.0, 23.0), (11.0, 23.0)})

    def test_the_stack_remap_still_sees_the_numbering_it_expects(self):
        # restrictlayers is resolved before the stack moves 64 to 16.
        _, _, _, stack = normalize_for_kicad(_source(plain=_shape('1,64')))
        self.assertEqual(stack[64], 16)


class ProjectionKeepsTheAttributeTest(unittest.TestCase):
    """The native-return route projects ``<polygonshape>`` before it normalizes."""

    def test_restrictlayers_survives_the_projection(self):
        native = ET.fromstring(_source(plain=_shape('1,64') + _shape(None, layer='43')))
        projected, _ = projection(native)
        polygons = projected.findall('drawing/board/plain/polygon')
        self.assertEqual([(p.get('layer'), p.get('restrictlayers')) for p in polygons],
                         [('41', '1,64'), ('43', None)])

    def test_both_routes_end_in_the_same_restricts(self):
        native = _source(plain=_shape('1,64') + _shape('64', at=(20, 30))
                         + _shape(None, layer='43'))
        projected, _ = projection(ET.fromstring(native))
        direct, _ = _restricts(native, 'plain')
        through, _ = _restricts(ET.tostring(projected), 'plain')
        self.assertEqual(direct, through)
        self.assertEqual(Counter(layer for _, layer, _ in direct),
                         Counter({'41': 1, '42': 2, '43': 1}))


# --- a KiCad board to export -------------------------------------------------

BOTH_FACES = ('F.Cu', 'B.Cu')
FOUR_LAYERS = ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')
COPPER = dict(tracks='not_allowed', vias='not_allowed', pads='not_allowed',
              copperpour='not_allowed', footprints='allowed')
VIA = dict(tracks='allowed', vias='not_allowed', pads='allowed',
           copperpour='allowed', footprints='allowed')


def _square(x, y, half=1.5):
    return [(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)]


def _zone(layers, rules, ring, name=None, key=None, more=()):
    """One rule area; ``more`` is further outlines of the same one."""
    scope = f'(layer "{layers[0]}")' if len(layers) == 1 else \
        '(layers ' + ' '.join(f'"{layer}"' for layer in layers) + ')'
    label = f'(name "{name}")' if name is not None else ''
    ident = key or str(uuid.uuid4())
    outlines = ' '.join('(polygon (pts ' + ' '.join(f'(xy {x} {y})' for x, y in points) + '))'
                        for points in (ring, *more))
    allow = ' '.join(f'({rule} {rules[rule]})' for rule in keepouts.RULES)
    return (f'(zone {scope} {label} (uuid "{ident}") (hatch edge 0.5) '
            f'(connect_pads (clearance 0)) (min_thickness 0.25) (keepout {allow}) '
            f'{outlines})')


def _board(zones=(), footprint_zones=(), copper=BOTH_FACES):
    """An invented board: a 40 x 30 outline, one footprint, the zones asked for."""
    table = ' '.join(f'({index} "{name}" signal)' for index, name in enumerate(copper))
    outline = ' '.join(
        f'(gr_line (start {a} {b}) (end {c} {d}) (stroke (width 0.1) (type solid)) '
        f'(layer "Edge.Cuts") (uuid "{uuid.uuid4()}"))'
        for a, b, c, d in ((100, 50, 140, 50), (140, 50, 140, 80),
                           (140, 80, 100, 80), (100, 80, 100, 50)))
    footprint = (
        '(footprint "L:P" (layer "F.Cu") (uuid "11111111-2222-3333-4444-555555555555") '
        '(at 110 60) '
        '(property "Reference" "H1" (at 0 0) (layer "F.SilkS") (hide yes)) '
        '(property "Value" "" (at 0 0) (layer "F.Fab") (hide yes)) '
        + ' '.join(footprint_zones) + ')')
    return (f'(kicad_pcb (version 20260206) (generator "pcbnew") (layers {table}) '
            f'{outline} {footprint} {" ".join(zones)})')


def _template(copper=BOTH_FACES):
    """The native container the board is compiled into: same outline, same stack."""
    numbers = ['1', '16'] if len(copper) == 2 else ['1', '2', '303', '304']
    stack = ''.join(f'<layerdef layer="{n}" type="Signal"/>' for n in numbers)
    setup = '(1*16)' if len(copper) == 2 else '(1+2*63+64)'
    return ET.fromstring(f'''<eagle version="9.7.0"><drawing><layers/><board>
<plain>
<wire x1="0" y1="0" x2="40" y2="0" width="0.1" layer="20"/>
<wire x1="40" y1="0" x2="40" y2="30" width="0.1" layer="20"/>
<wire x1="40" y1="30" x2="0" y2="30" width="0.1" layer="20"/>
<wire x1="0" y1="30" x2="0" y2="0" width="0.1" layer="20"/>
</plain>
<libraries/>
<designrules name="d"><param name="layerSetup" value="{setup}"/>
<layerstackup>{stack}</layerstackup></designrules>
<elements/><signals/>
</board></drawing></eagle>''')


class _Workspace(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)

    def _write(self, text, name='board.kicad_pcb'):
        path = self.work / name
        path.write_text(text, encoding='utf-8')
        return path

    def _export(self, text, copper=BOTH_FACES, name='board.kicad_pcb'):
        document, _, report = fusion_board.build(
            _template(copper), self._write(text, name), {}, {})
        return document, report

    def _restrict_layers(self, text, copper=BOTH_FACES):
        document, _ = self._export(text, copper)
        return Counter(node.get('layer') for node in document.find('drawing/board/plain')
                       if node.tag == 'polygon')


class ExportTest(_Workspace):
    """One native restrict per rule area and layer; refused or reported where that is not exact."""

    def test_a_copper_keepout_gets_no_via_restrict_of_its_own(self):
        # The defect: COPPER forbids vias too, and that used to add a 43 shape.
        for layers, expected in ((('F.Cu',), {'41': 1}), (('B.Cu',), {'42': 1}),
                                 (BOTH_FACES, {'41': 1, '42': 1})):
            board = _board(zones=[_zone(layers, COPPER, _square(120, 65))])
            self.assertEqual(self._restrict_layers(board), Counter(expected))

    def test_a_via_keepout_is_the_only_thing_on_the_via_restrict_layer(self):
        board = _board(zones=[_zone(BOTH_FACES, VIA, _square(120, 65))])
        self.assertEqual(self._restrict_layers(board), Counter({'43': 1}))

    def test_a_footprint_rule_area_follows_the_same_law(self):
        board = _board(footprint_zones=[_zone(('F.Cu',), COPPER, _square(110, 60)),
                                        _zone(BOTH_FACES, VIA, _square(110, 60))])
        self.assertEqual(self._restrict_layers(board), Counter({'41': 1, '43': 1}))

    def test_one_shape_per_rule_area_and_face_on_a_whole_board(self):
        board = _board(
            footprint_zones=[_zone(('F.Cu',), COPPER, _square(110, 60)),
                             _zone(('B.Cu',), COPPER, _square(110, 60)),
                             _zone(FOUR_LAYERS, VIA, _square(110, 60))],
            zones=[_zone(('F.Cu',), COPPER, _square(130, 70)),
                   _zone(('*.Cu',), VIA, _square(130, 70)),
                   _zone(('F&B.Cu',), COPPER, _square(120, 55))],
            copper=FOUR_LAYERS)
        self.assertEqual(self._restrict_layers(board, FOUR_LAYERS),
                         Counter({'41': 3, '42': 2, '43': 2}))

    def test_the_outline_lands_in_the_native_frame(self):
        board = _board(zones=[_zone(('F.Cu',), COPPER, _square(120, 65))])
        document, report = self._export(board)
        self.assertEqual(report['frame_mm'], [100, 80])
        polygon = document.find('drawing/board/plain/polygon')
        ring = [(float(v.get('x')), float(v.get('y'))) for v in polygon.findall('vertex')]
        # x - 100, 80 - y: the board's y axis points the other way.
        self.assertEqual(ring, [(18.5, 16.5), (21.5, 16.5), (21.5, 13.5), (18.5, 13.5)])

    def test_every_rule_area_that_would_come_back_different_is_refused(self):
        partial = dict(COPPER, pads='allowed')
        cases = [
            ('partial copper restrictions', ('F.Cu',), partial, BOTH_FACES),
            ('Placement keepout', ('F.Cu',), dict(COPPER, footprints='not_allowed'), BOTH_FACES),
            ('Inner-layer copper restrict', ('In1.Cu',), COPPER, FOUR_LAYERS),
            ('Inner-layer copper restrict', ('*.Cu',), COPPER, FOUR_LAYERS),
            ('allows vias has no native mapping', ('F.Cu',), dict(COPPER, vias='allowed'),
             BOTH_FACES),
            ('via keepout on fewer layers', ('F.Cu',), VIA, BOTH_FACES),
            ('via keepout on fewer layers', ('F&B.Cu',), VIA, FOUR_LAYERS),
        ]
        for reason, layers, rules, copper in cases:
            for where in ('zones', 'footprint_zones'):
                board = _board(copper=copper, **{where: [_zone(layers, rules, _square(120, 65))]})
                with self.assertRaisesRegex(ValueError, reason, msg=(reason, where)):
                    self._export(board, copper)

    def test_a_named_rule_area_is_refused(self):
        # A restrict has no name; a rule that addresses the area by name would
        # stop matching after the trip, and nothing would say so.
        for where in ('zones', 'footprint_zones'):
            board = _board(**{where: [_zone(('F.Cu',), COPPER, _square(120, 65),
                                            name='antenna')]})
            with self.assertRaisesRegex(ValueError, 'named rule area has no native mapping'):
                self._export(board)
        # An empty name is no name.
        board = _board(zones=[_zone(('F.Cu',), COPPER, _square(120, 65), name='')])
        self.assertEqual(self._restrict_layers(board), Counter({'41': 1}))

    def test_an_outline_with_an_arc_is_refused_not_straightened(self):
        # Only the straight vertices would be written: a different outline.
        zone = _zone(('F.Cu',), COPPER, _square(120, 65))
        arc = '(arc (start 121.5 63.5) (mid 122.5 65) (end 121.5 66.5))'
        curved = zone.replace('(xy 121.5 63.5) (xy 121.5 66.5)', arc)
        self.assertNotEqual(curved, zone)
        for where in ('zones', 'footprint_zones'):
            with self.assertRaisesRegex(ValueError, 'outline with an arc'):
                self._export(_board(**{where: [curved]}))

    def test_a_refusal_names_the_rule_area_and_where_it_is(self):
        board = _board(zones=[
            _zone(('F.Cu',), COPPER, _square(130, 70)),
            _zone(('F.Cu',), dict(COPPER, pads='allowed'), _square(120, 65), key='the-partial-one')])
        with self.assertRaisesRegex(
                ValueError, r'partial copper restrictions \(rule area the-partial-one, '
                            r'box_mm \[118\.5, 63\.5, 121\.5, 66\.5\]\)'):
            self._export(board)

    def test_a_keepout_on_both_faces_is_written_per_face_and_reported(self):
        board = _board(zones=[_zone(BOTH_FACES, COPPER, _square(120, 65), key='both'),
                              _zone(('F.Cu',), COPPER, _square(130, 70), key='one')])
        document, report = self._export(board)
        self.assertEqual(self._restrict_layers(board), Counter({'41': 2, '42': 1}))
        notes = [note for note in report['limitations'] if note['kind'].startswith('rule_area')]
        self.assertEqual([(note['kind'], note['zone_uuid'], note['restricts'], note['status'])
                          for note in notes],
                         [('rule_area_written_as_several_restricts', 'both', 2, 'not_verified')])

    def test_several_outlines_are_written_one_restrict_each_and_reported(self):
        zone = _zone(BOTH_FACES, VIA, _square(120, 65), key='two', more=[_square(130, 70)])
        document, report = self._export(_board(zones=[zone]))
        rings = [[(float(v.get('x')), float(v.get('y'))) for v in polygon.findall('vertex')]
                 for polygon in document.findall('drawing/board/plain/polygon')]
        self.assertEqual([ring[0] for ring in rings], [(18.5, 16.5), (28.5, 11.5)])
        self.assertEqual([(note['zone_uuid'], note['restricts']) for note in report['limitations']],
                         [('two', 2)])

    def test_a_rule_area_that_forbids_nothing_is_not_written_and_is_reported(self):
        nothing = dict.fromkeys(keepouts.RULES, 'allowed')
        for where in ('zones', 'footprint_zones'):
            board = _board(**{where: [_zone(('F.Cu',), nothing, _square(120, 65), key='idle')]})
            document, report = self._export(board)
            self.assertEqual(document.findall('drawing/board/plain/polygon'), [])
            self.assertEqual([(note['kind'], note['zone_uuid'], note['status'])
                              for note in report['limitations']],
                             [('rule_area_not_emitted', 'idle', 'not_verified')])

    def test_a_rule_area_of_the_first_class_leaves_no_note(self):
        board = _board(zones=[_zone(('F.Cu',), COPPER, _square(120, 65)),
                              _zone(BOTH_FACES, VIA, _square(120, 65))],
                       footprint_zones=[_zone(('B.Cu',), COPPER, _square(110, 60))])
        _, report = self._export(board)
        self.assertEqual(report['limitations'], [])


# --- the round trip, with the importer's three rules as a model -----------------

def _importer_model(document, board_text, copper):
    """What KiCad's importer makes of the restricts in ``document``.

    Measured on KiCad 10.0.6 and repeated by the integration tier: a polygon on 41
    is a top copper keepout, on 42 a bottom one, on 43 a via keepout on every
    copper layer; all of them board-level, in the frame the exporter reported.
    The document is normalized first, as every real import is.
    """
    root = ET.fromstring(normalize_for_kicad(ET.tostring(document))[0])
    tree = sexpr.parse(board_text)
    starts = [(float(line[1][1]), float(line[1][2])) for line in sexpr.children(tree, 'gr_line')]
    native = root.findall('drawing/board/plain/wire[@layer="20"]')
    dx = min(x for x, _ in starts) - min(float(w.get('x1')) for w in native)
    dy = min(y for _, y in starts) + max(float(w.get('y1')) for w in native)
    zones = []
    for polygon in root.findall('drawing/board/plain/polygon'):
        layers, rules = {'41': (('F.Cu',), COPPER), '42': (('B.Cu',), COPPER),
                         '43': (copper, VIA)}[polygon.get('layer')]
        ring = [(float(v.get('x')) + dx, dy - float(v.get('y'))) for v in polygon.findall('vertex')]
        zones.append(_zone(layers, rules, ring))
    return _board(zones=zones, copper=copper)


class RoundTripTest(_Workspace):
    """KiCad -> native XML -> KiCad: the same multiset of keepouts, and again."""

    def _start(self):
        return _board(
            footprint_zones=[_zone(('F.Cu',), COPPER, _square(110, 60)),
                             _zone(('B.Cu',), COPPER, _square(110, 60)),
                             _zone(FOUR_LAYERS, VIA, _square(110, 60))],
            zones=[_zone(('F.Cu',), COPPER, _square(130, 70)),
                   _zone(('B.Cu',), COPPER, _square(130, 70)),
                   _zone(('*.Cu',), VIA, _square(130, 70)),
                   _zone(('F.Cu',), COPPER, [(120.125, 52.5), (123.0625, 52.5), (121.5, 55.75)]),
                   # the same place twice, by design -- a multiset has to keep both
                   _zone(FOUR_LAYERS, VIA, _square(105, 75, half=1)),
                   _zone(FOUR_LAYERS, VIA, _square(105, 75, half=1))],
            copper=FOUR_LAYERS)

    def _trip(self, text, name):
        document, _ = self._export(text, FOUR_LAYERS, name)
        return document, _importer_model(document, text, FOUR_LAYERS)

    def test_the_first_trip_returns_the_same_multiset(self):
        start = self._start()
        document, back = self._trip(start, 'start.kicad_pcb')
        before, after = keepouts.read(start), keepouts.read(back)
        self.assertEqual(len(before), 9)
        self.assertEqual(keepouts.compare(before, after),
                         dict(keepouts.compare(before, before), equal=True))
        self.assertEqual(keepouts.multiset(before), keepouts.multiset(after))
        # ...and not merely as many shapes: one per rule area and layer.
        written = Counter(n.get('layer') for n in document.find('drawing/board/plain')
                          if n.tag == 'polygon')
        self.assertEqual(written, Counter({'41': 3, '42': 2, '43': 4}))

    def test_a_second_trip_changes_nothing(self):
        _, first = self._trip(self._start(), 'start.kicad_pcb')
        _, second = self._trip(first, 'first.kicad_pcb')
        _, third = self._trip(second, 'second.kicad_pcb')
        self.assertEqual(keepouts.multiset(keepouts.read(first)),
                         keepouts.multiset(keepouts.read(second)))
        self.assertEqual(keepouts.multiset(keepouts.read(second)),
                         keepouts.multiset(keepouts.read(third)))

    def test_what_returns_split_keeps_its_constraints_and_is_stable_from_there(self):
        # The second class of the export's guarantee: not the same multiset on
        # the first trip, the same constraints, and no change after it.
        start = _board(zones=[
            _zone(('F&B.Cu',), COPPER, _square(130, 70)),
            _zone(FOUR_LAYERS, VIA, _square(110, 60), more=[_square(120, 55, half=1)])],
            copper=FOUR_LAYERS)
        _, first = self._trip(start, 'start.kicad_pcb')
        before, after = keepouts.read(start), keepouts.read(first)
        self.assertEqual((len(before), len(after)), (2, 4))
        self.assertFalse(keepouts.compare(before, after)['equal'])

        def constraints(rows):
            """What is forbidden where: one entry per layer and outline."""
            return Counter((layer, tuple(row['rules'].items()), ring)
                           for row in rows for layer in row['layers']
                           for ring in keepouts.key(row)[3])

        self.assertEqual(constraints(before), constraints(after))
        _, second = self._trip(first, 'first.kicad_pcb')
        _, third = self._trip(second, 'second.kicad_pcb')
        for later in (second, third):
            self.assertTrue(keepouts.compare(after, keepouts.read(later))['equal'])

    def test_the_former_export_would_have_failed_this_test(self):
        # The instrument has to be able to see the defect: write the extra via
        # restrict the old exporter wrote, and the multiset must differ.
        start = self._start()
        document, _ = self._export(start, FOUR_LAYERS)
        plain = document.find('drawing/board/plain')
        for polygon in [p for p in plain if p.tag == 'polygon' and p.get('layer') in ('41', '42')]:
            extra = copy.deepcopy(polygon)
            extra.set('layer', '43')
            plain.append(extra)
        back = _importer_model(document, start, FOUR_LAYERS)
        verdict = keepouts.compare(keepouts.read(start), keepouts.read(back))
        self.assertFalse(verdict['equal'])
        self.assertEqual(verdict['missing'], [])
        self.assertEqual(Counter(row['kind'] for row in verdict['extra']), Counter({'via': 5}))

    def test_a_native_return_brings_back_what_it_names(self):
        # Fusion's own spelling of the exported restricts: one shape on 41 naming
        # both faces where a top and a bottom restrict coincided.
        native = ET.fromstring(_source(plain=_shape('1,64', at=(30, 20)) + _shape('1', at=(10, 10))
                                       + _shape(None, layer='43', at=(30, 20))))
        outline = _board(copper=FOUR_LAYERS)
        back = keepouts.read(_importer_model(native, outline, FOUR_LAYERS))
        self.assertEqual(Counter((keepouts.kind(row), row['layers']) for row in back),
                         Counter({('copper', ('F.Cu',)): 2, ('copper', ('B.Cu',)): 1,
                                  ('via', tuple(sorted(FOUR_LAYERS))): 1}))


# --- the instrument, and the repair ------------------------------------------------

class KeepoutMultisetTest(unittest.TestCase):

    def test_the_layer_scope_is_expanded_against_the_boards_own_stack(self):
        board = _board(zones=[_zone(('*.Cu',), VIA, _square(120, 65)),
                              _zone(('F&B.Cu',), VIA, _square(120, 65)),
                              _zone(FOUR_LAYERS, VIA, _square(120, 65))], copper=FOUR_LAYERS)
        layers = [row['layers'] for row in keepouts.read(board)]
        self.assertEqual(layers, [('B.Cu', 'F.Cu', 'In1.Cu', 'In2.Cu'), ('B.Cu', 'F.Cu'),
                                  ('B.Cu', 'F.Cu', 'In1.Cu', 'In2.Cu')])

    def test_footprint_rule_areas_are_read_and_copper_pours_are_not(self):
        pour = ('(zone (net "GND") (layer "F.Cu") (uuid "p") '
                '(polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))')
        board = _board(zones=[pour, _zone(('F.Cu',), COPPER, _square(120, 65))],
                       footprint_zones=[_zone(('B.Cu',), COPPER, _square(110, 60))])
        rows = keepouts.read(board)
        self.assertEqual([(row['owner'].split(':')[:2], row['layers']) for row in rows],
                         [(['footprint', 'H1'], ('B.Cu',)), ([''], ('F.Cu',))])

    def test_the_same_polygon_from_another_vertex_or_the_other_way_round(self):
        ring = _square(120, 65)
        variants = [ring, ring[2:] + ring[:2], ring[::-1], ring + ring[:1]]
        keys = {keepouts.key(keepouts.read(_board(zones=[_zone(('F.Cu',), COPPER, r)]))[0])
                for r in variants}
        self.assertEqual(len(keys), 1)

    def test_every_part_of_a_keepout_is_part_of_its_identity(self):
        base = dict(layers=('F.Cu',), rules=COPPER, ring=_square(120, 65))
        different = [
            dict(base, layers=('B.Cu',)),
            dict(base, layers=BOTH_FACES),
            dict(base, rules=dict(COPPER, vias='allowed')),
            dict(base, rules=dict(COPPER, footprints='not_allowed')),
            dict(base, ring=_square(120.000001, 65)),          # one nanometre
            dict(base, ring=_square(120, 65, half=1.6)),
            dict(base, name='reserved'),
        ]
        reference = keepouts.read(_board(zones=[_zone(**base)]))
        for other in different:
            rows = keepouts.read(_board(zones=[_zone(**other)]))
            self.assertFalse(keepouts.compare(reference, rows)['equal'], other)
        self.assertTrue(keepouts.compare(reference, keepouts.read(_board(zones=[_zone(**base)])))
                        ['equal'])

    def test_a_coarser_resolution_is_stated_not_assumed(self):
        a = keepouts.read(_board(zones=[_zone(('F.Cu',), COPPER, _square(120, 65))]))
        b = keepouts.read(_board(zones=[_zone(('F.Cu',), COPPER, _square(120.0000004, 65))]))
        self.assertTrue(keepouts.compare(a, b, resolution_nm=1000)['equal'])
        c = keepouts.read(_board(zones=[_zone(('F.Cu',), COPPER, _square(120.01, 65))]))
        self.assertFalse(keepouts.compare(a, c, resolution_nm=1000)['equal'])

    def test_counts_alone_would_have_passed(self):
        # Seven and seven: a bottom keepout lost and a via keepout gained.
        before = keepouts.read(_board(zones=[_zone(('B.Cu',), COPPER, _square(120, 65))]))
        after = keepouts.read(_board(zones=[_zone(BOTH_FACES, VIA, _square(120, 65))]))
        self.assertEqual(len(before), len(after))
        verdict = keepouts.compare(before, after)
        self.assertFalse(verdict['equal'])
        self.assertEqual([row['kind'] for row in verdict['missing']], ['copper'])
        self.assertEqual([row['kind'] for row in verdict['extra']], ['via'])

    def test_a_board_that_came_back_elsewhere_on_the_page_needs_its_shift_stated(self):
        # Measured: a round trip moved every keepout by one constant vector and the
        # comparison read "all missing, all extra" for an identical multiset.
        dx, dy = 182.254, 93.035382
        zones = [(('F.Cu',), COPPER, _square(120, 65)), (BOTH_FACES, VIA, _square(120, 65)),
                 (('B.Cu',), COPPER, [(101.25, 51.5), (104.125, 51.5), (102.5, 54.000001)])]
        here = keepouts.read(_board(zones=[_zone(*zone) for zone in zones]))
        there = keepouts.read(_board(zones=[
            _zone(layers, rules, [(x - dx, y - dy) for x, y in ring])
            for layers, rules, ring in zones]))
        unstated = keepouts.compare(here, there)
        self.assertFalse(unstated['equal'])
        self.assertEqual((len(unstated['missing']), len(unstated['extra'])), (3, 3))
        stated = keepouts.compare(here, there, offset_mm=(dx, dy))
        self.assertTrue(stated['equal'], stated)
        self.assertEqual(stated['offset_mm'], [dx, dy])
        # The shift is applied, not fitted: the wrong one still differs, and so
        # does a real difference under the right one.
        self.assertFalse(keepouts.compare(here, there, offset_mm=(dx, dy + 0.000001))['equal'])
        lost = keepouts.compare(here, there[:2], offset_mm=(dx, dy))
        self.assertEqual([row['layers'] for row in lost['missing']], [['B.Cu']])
        self.assertEqual(lost['extra'], [])
        # ...and the rows handed in are not moved.
        untouched = copy.deepcopy(there)
        keepouts.compare(here, there, offset_mm=(dx, dy))
        self.assertEqual(there, untouched)

    def test_an_arc_vertex_moves_with_the_outline(self):
        row = {'rings': [[('xy', 1.0, 2.0), ('arc', 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)]]}
        moved = keepouts.shifted([row], 10, 100)
        self.assertEqual(moved[0]['rings'],
                         [[('xy', 11.0, 102.0), ('arc', 11.0, 102.0, 13.0, 104.0, 15.0, 106.0)]])
        self.assertEqual(row['rings'][0][0], ('xy', 1.0, 2.0))

    def test_a_board_that_cannot_be_read_completely_is_refused_not_read_as_clean(self):
        zone = _zone(('F.Cu',), COPPER, _square(120, 65), key='z')
        with self.assertRaisesRegex(ValueError, 'no copper layer'):
            keepouts.read('(kicad_pcb (version 20260206) ' + zone + ')')
        with self.assertRaisesRegex(ValueError, 'no copper layer'):
            keepouts.read('(kicad_pcb (layers (36 "F.SilkS" user)) ' + zone + ')')
        short = zone.replace('(pads not_allowed) ', '').replace('(footprints allowed)', '')
        self.assertNotEqual(short, zone)
        with self.assertRaisesRegex(ValueError, 'rule area z does not state pads, footprints'):
            keepouts.read(_board(zones=[short]))
        # In a footprint too; and a copper pour states no rules and is no rule area.
        with self.assertRaisesRegex(ValueError, 'does not state'):
            keepouts.read(_board(footprint_zones=[short]))

    def test_the_command_reports_findings_as_exit_5_and_bad_input_as_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean = Path(tmp) / 'clean.kicad_pcb'
            clean.write_text(_board(zones=[_zone(('F.Cu',), COPPER, _square(120, 65))]),
                             encoding='utf-8')
            doubled = Path(tmp) / 'doubled.kicad_pcb'
            zone = _zone(BOTH_FACES, VIA, _square(120, 65))
            doubled.write_text(_board(zones=[zone, zone.replace('(uuid "', '(uuid "x')]),
                               encoding='utf-8')
            with mock.patch('sys.stdout'), mock.patch('sys.stderr'):
                self.assertEqual(keepouts.main([str(clean)]), 0)
                self.assertEqual(keepouts.main([str(doubled)]), 5)
                self.assertEqual(keepouts.main([str(clean), '--against', str(clean)]), 0)
                self.assertEqual(keepouts.main([str(clean), '--against', str(doubled)]), 5)
                # two boards are judged on the comparison, not on repeats inside them
                self.assertEqual(keepouts.main([str(doubled), '--against', str(doubled)]), 0)
                self.assertEqual(keepouts.main([str(Path(tmp) / 'absent.kicad_pcb')]), 2)
                # the same board elsewhere on the page: a difference until the shift is stated
                moved = Path(tmp) / 'moved.kicad_pcb'
                moved.write_text(_board(zones=[_zone(('F.Cu',), COPPER, _square(100, 60))]),
                                 encoding='utf-8')
                self.assertEqual(keepouts.main([str(clean), '--against', str(moved)]), 5)
                self.assertEqual(keepouts.main([str(clean), '--against', str(moved),
                                                '--offset-mm', '20', '5']), 0)
                self.assertEqual(keepouts.main([str(clean), '--against', str(moved),
                                                '--offset-mm', '20', '5.000001']), 5)
                # a board without a layer table is unreadable, not clean
                bare = Path(tmp) / 'bare.kicad_pcb'
                bare.write_text('(kicad_pcb ' + _zone(('F.Cu',), COPPER, _square(120, 65)) + ')',
                                encoding='utf-8')
                self.assertEqual(keepouts.main([str(bare)]), 2)
                self.assertEqual(keepouts.main([str(clean), '--against', str(bare)]), 2)
                # a shift with nothing to shift is a usage error
                with self.assertRaises(SystemExit) as stopped:
                    keepouts.main([str(clean), '--offset-mm', '1', '1'])
                self.assertEqual(stopped.exception.code, 2)


class DuplicateRuleAreasTest(_Workspace):
    """Exact repeats go; anything that differs in anything stays."""

    def _damaged(self):
        """A board as the multiplying export left one: every via keepout twice."""
        ring = _square(120, 65)
        return _board(zones=[
            _zone(('F.Cu',), COPPER, ring, key='copper-top'),
            _zone(('B.Cu',), COPPER, ring, key='copper-bottom'),
            _zone(FOUR_LAYERS, VIA, ring, key='via-first'),
            _zone(('*.Cu',), VIA, ring[1:] + ring[:1], key='via-again'),
            _zone(FOUR_LAYERS, VIA, _square(130, 70), key='via-elsewhere'),
        ], copper=FOUR_LAYERS)

    def test_positive_control_a_real_duplicate_is_found(self):
        found = keepouts.duplicates(keepouts.read(self._damaged()))
        self.assertEqual([(row['uuid'], row['duplicate_of']) for row in found],
                         [('via-again', 'via-first')])
        self.assertEqual(found[0]['kind'], 'via')
        self.assertEqual(found[0]['box_mm'], [118.5, 63.5, 121.5, 66.5])

    def test_negative_control_two_keepouts_that_differ_only_in_layers_both_stay(self):
        ring = _square(120, 65)
        board = _board(zones=[_zone(('F.Cu',), COPPER, ring), _zone(('B.Cu',), COPPER, ring)])
        self.assertEqual(keepouts.duplicates(keepouts.read(board)), [])

    def test_negative_controls_one_rule_one_vertex_one_name_one_owner(self):
        ring = _square(120, 65)
        pairs = [
            [_zone(('F.Cu',), COPPER, ring), _zone(('F.Cu',), dict(COPPER, vias='allowed'), ring)],
            [_zone(('F.Cu',), COPPER, ring), _zone(('F.Cu',), COPPER, _square(120.000001, 65))],
            [_zone(('F.Cu',), COPPER, ring), _zone(('F.Cu',), COPPER, ring, name='reserved')],
        ]
        for pair in pairs:
            self.assertEqual(keepouts.duplicates(keepouts.read(_board(zones=pair))), [])
        # The same rule area in a footprint and on the board: two owners, both kept.
        split = _board(zones=[_zone(('F.Cu',), COPPER, ring)],
                       footprint_zones=[_zone(('F.Cu',), COPPER, ring)])
        self.assertEqual(keepouts.duplicates(keepouts.read(split)), [])

    def test_a_triple_keeps_the_first_and_names_the_other_two(self):
        ring = _square(120, 65)
        board = _board(zones=[_zone(BOTH_FACES, VIA, ring, key=k) for k in ('a', 'b', 'c')])
        found = keepouts.duplicates(keepouts.read(board))
        self.assertEqual([(row['uuid'], row['duplicate_of']) for row in found],
                         [('b', 'a'), ('c', 'a')])

    def _without(self, board_path, out, uuids_path):
        """Stand in for the engine: drop the named zones, exactly as told."""
        import json
        doomed = set(json.loads(Path(uuids_path).read_text(encoding='utf-8')))
        tree = sexpr.parse(Path(board_path).read_text(encoding='utf-8'))
        for zone in [z for z in sexpr.children(tree, 'zone')
                     if str(sexpr.value(z, 'uuid')) in doomed]:
            tree.remove(zone)
        Path(out).write_text(sexpr.dumps(tree), encoding='utf-8')
        return {'removed': sorted(doomed), 'out': str(out)}

    def test_the_operation_removes_the_duplicate_and_reports_it(self):
        source = self._write(self._damaged())
        before = source.read_bytes()
        out = self.work / 'clean.kicad_pcb'
        with mock.patch.object(boards, '_run_worker',
                               side_effect=lambda op, *a, **k: self._without(*a)) as worker:
            report = boards.dedupe_rule_areas(source, out)
        self.assertEqual(worker.call_args[0][0], 'delete-rule-areas')
        self.assertEqual((report['rule_areas_before'], report['rule_areas_after']), (5, 4))
        self.assertEqual([row['uuid'] for row in report['removed']], ['via-again'])
        self.assertEqual(source.read_bytes(), before)
        kept = [row['uuid'] for row in keepouts.read(out)]
        self.assertEqual(kept, ['copper-top', 'copper-bottom', 'via-first', 'via-elsewhere'])

    def test_a_board_without_duplicates_comes_through_unchanged(self):
        ring = _square(120, 65)
        source = self._write(_board(zones=[_zone(('F.Cu',), COPPER, ring),
                                           _zone(('B.Cu',), COPPER, ring)]))
        out = self.work / 'same.kicad_pcb'
        with mock.patch.object(boards, '_run_worker') as worker:
            report = boards.dedupe_rule_areas(source, out)
        worker.assert_not_called()
        self.assertEqual(report['removed'], [])
        self.assertEqual(out.read_bytes(), source.read_bytes())

    def test_it_refuses_to_overwrite_its_input(self):
        source = self._write(self._damaged())
        before = source.read_bytes()
        with self.assertRaisesRegex(AutorouteError, 'refuses to overwrite'):
            boards.dedupe_rule_areas(source, source)
        self.assertEqual(source.read_bytes(), before)

    def test_a_result_that_lost_a_distinct_rule_area_is_refused(self):
        # An engine step that deleted more than it was told to must not pass.
        source = self._write(self._damaged())

        def overreach(op, board_path, out, uuids_path):
            self._without(board_path, out, uuids_path)
            tree = sexpr.parse(Path(out).read_text(encoding='utf-8'))
            tree.remove(sexpr.children(tree, 'zone')[0])
            Path(out).write_text(sexpr.dumps(tree), encoding='utf-8')
            return {}

        with mock.patch.object(boards, '_run_worker', side_effect=overreach):
            with self.assertRaisesRegex(AutorouteError, 'not the distinct rule areas'):
                boards.dedupe_rule_areas(source, self.work / 'bad.kicad_pcb')

    def test_the_command_exits_5_when_it_removed_something_and_0_when_not(self):
        import io
        import json
        damaged = self._write(self._damaged(), 'damaged.kicad_pcb')
        ring = _square(120, 65)
        clean = self._write(_board(zones=[_zone(('F.Cu',), COPPER, ring),
                                          _zone(('B.Cu',), COPPER, ring)]), 'clean.kicad_pcb')
        bare = self._write('(kicad_pcb ' + _zone(('F.Cu',), COPPER, ring) + ')', 'bare.kicad_pcb')

        def run(*argv):
            printed, errors = io.StringIO(), io.StringIO()
            with mock.patch('sys.stdout', printed), mock.patch('sys.stderr', errors), \
                    mock.patch.object(boards, '_run_worker',
                                      side_effect=lambda op, *a, **k: self._without(*a)):
                code = boards.main(list(map(str, argv)))
            return code, printed.getvalue(), errors.getvalue()

        code, printed, _ = run('dedupe-rule-areas', damaged, self.work / 'repaired.kicad_pcb')
        self.assertEqual(code, 5)
        report = json.loads(printed)
        self.assertEqual([(row['uuid'], row['duplicate_of']) for row in report['removed']],
                         [('via-again', 'via-first')])
        self.assertEqual((report['rule_areas_before'], report['rule_areas_after']), (5, 4))

        code, printed, _ = run('dedupe-rule-areas', clean, self.work / 'copy.kicad_pcb')
        self.assertEqual((code, json.loads(printed)['removed']), (0, []))

        # Nothing usable written: exit 2, with the reason on stderr.
        for argv, reason in (
                (('dedupe-rule-areas', damaged, damaged), 'refuses to overwrite'),
                (('dedupe-rule-areas', bare, self.work / 'x.kicad_pcb'), 'no copper layer'),
                (('dedupe-rule-areas', self.work / 'absent.kicad_pcb', self.work / 'y.kicad_pcb'),
                 'absent.kicad_pcb'),
                (('dedupe-rule-areas', damaged), 'usage:'),
                (('strip-everything', damaged, self.work / 'z.kicad_pcb'), 'usage:')):
            code, printed, errors = run(*argv)
            self.assertEqual((code, printed), (2, ''), argv)
            self.assertIn(reason, errors)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()),
                         ['bare.kicad_pcb', 'clean.kicad_pcb', 'copy.kicad_pcb',
                          'damaged.kicad_pcb', 'repaired.kicad_pcb'])


# --- the same claims against the engine ------------------------------------------

def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        from kicad_fusion import env
        env.kicad_root()
    except Exception:
        return False
    return True


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to convert through the engine')
class EngineKeepoutTest(unittest.TestCase):
    """Import, round trip and repair with KiCad's own importer and board engine."""

    @classmethod
    def setUpClass(cls):
        from kicad_fusion.emit.kicad_pcb import import_board
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.work = Path(cls._tmp.name)
        cls.import_board = staticmethod(import_board)
        # A hole-like package: copper keepout on both faces, one via keepout.
        # Placed on the top (A1) and mirrored to the bottom (B1).
        package = _circle('1,64') + _circle(None, layer='43')
        plain = (_shape('1,64', at=(50, 30)) + _shape('64', at=(40, 30))
                 + _shape('1', at=(30, 30)) + _shape(None, layer='43', at=(50, 30))
                 + '<rectangle x1="18" y1="28" x2="22" y2="32" layer="41" restrictlayers="64"/>'
                 + '<circle x="10" y="30" radius="1" width="0" layer="42"/>')
        cls.source = cls.work / 'source.brd'
        cls.source.write_bytes(_source(package=package, plain=plain))
        cls.board = cls.work / 'import' / 'board.kicad_pcb'
        cls.report = import_board(cls.source, cls.board)

    def _kinds(self, rows):
        return Counter((bool(row['owner']), keepouts.kind(row), row['layers']) for row in rows)

    def test_the_import_puts_each_restrict_on_the_layers_it_names(self):
        every = tuple(sorted(FOUR_LAYERS))
        self.assertEqual(self._kinds(keepouts.read(self.board)), Counter({
            # two footprints, each: both faces and one via keepout
            (True, 'copper', ('F.Cu',)): 2, (True, 'copper', ('B.Cu',)): 2,
            (True, 'via', every): 2,
            # board: "1,64" + "1" on the top; "1,64" + "64" + rectangle "64" + legacy 42
            (False, 'copper', ('F.Cu',)): 2, (False, 'copper', ('B.Cu',)): 4,
            (False, 'via', every): 1}))
        self.assertEqual(self.report['restricts_rewritten'], {
            'restrictlayers_top_and_bottom': 2, 'restrictlayers_bottom': 2,
            'restrictlayers_top': 1, 'polygonshape_to_polygon': 4, 'rectangle_to_polygon': 1})

    def test_a_mirrored_part_carries_its_one_sided_keepout_to_the_other_face(self):
        source = self.work / 'onesided.brd'
        source.write_bytes(_source(package=_circle('1')))
        board = self.work / 'onesided' / 'board.kicad_pcb'
        self.import_board(source, board)
        faces = {row['owner'].split(':')[1]: row['layers'] for row in keepouts.read(board)}
        self.assertEqual(faces, {'A1': ('F.Cu',), 'B1': ('B.Cu',)})

    def test_two_round_trips_return_the_same_multiset(self):
        template = ET.fromstring(self.source.read_bytes())
        previous = self.board
        for trip in (1, 2):
            document, _, _ = fusion_board.build(template, previous, {}, {})
            written = Counter(node.get('layer') for node in document.find('drawing/board/plain')
                              if node.tag == 'polygon')
            self.assertEqual(written, Counter({'41': 4, '42': 6, '43': 3}), trip)
            native = self.work / f'trip{trip}.brd'
            native.write_bytes(ET.tostring(document, encoding='utf-8', xml_declaration=True))
            board = self.work / f'trip{trip}' / 'board.kicad_pcb'
            self.import_board(native, board)
            verdict = keepouts.compare(keepouts.read(previous), keepouts.read(board))
            self.assertTrue(verdict['equal'], (trip, verdict))
            self.assertEqual(verdict['after'], 13)
            previous = board

    def test_the_engine_removes_exact_duplicates_and_nothing_else(self):
        tree = sexpr.parse(self.board.read_text(encoding='utf-8-sig'))
        board_zone = sexpr.children(tree, 'zone')[0]
        footprint = sexpr.children(tree, 'footprint')[0]
        footprint_zone = sexpr.children(footprint, 'zone')[0]
        added = []
        for owner, zone in ((tree, board_zone), (footprint, footprint_zone)):
            twin = copy.deepcopy(zone)
            sexpr.child(twin, 'uuid')[1] = sexpr.Q(str(uuid.uuid4()))
            added.append(str(sexpr.child(twin, 'uuid')[1]))
            owner.append(twin)
        damaged = self.work / 'damaged' / 'board.kicad_pcb'
        damaged.parent.mkdir()
        damaged.write_text(sexpr.dumps(tree) + '\n', encoding='utf-8')
        before = damaged.read_bytes()
        self.assertEqual(len(keepouts.read(damaged)), 15)

        out = self.work / 'damaged' / 'clean.kicad_pcb'
        report = boards.dedupe_rule_areas(damaged, out)
        self.assertEqual(sorted(row['uuid'] for row in report['removed']), sorted(added))
        self.assertEqual((report['rule_areas_before'], report['rule_areas_after']), (15, 13))
        self.assertEqual(damaged.read_bytes(), before)
        # The engine's own save of the repaired board holds what the import held:
        # the "1,64" pair that differs only in its layer is still two keepouts.
        self.assertTrue(keepouts.compare(keepouts.read(self.board), keepouts.read(out))['equal'])


if __name__ == '__main__':
    unittest.main()
