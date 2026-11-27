"""The pour-fill test board: generated from its description, exported, and proved comparable.

Two tiers, like the rest of the suite.

The default tier needs no KiCad.  It checks that the description in ``boards/``
renders to the same bytes every time, that every feature is labelled and probed,
that the necks are drawn at the widths the description states, that a native
document for a new board is derived without keeping anything of the template's
board, that the exporter writes each pour setting where the mapping table says
it does (and says so when a retained rule differs), that the file to upload is
the board alone and carries no name of the template design, and that the dry
run reaches each of its verdicts on a fill written by hand -- agreement, a
different fill, an edited design, nothing filled.

The engine tier (``KFR_KICAD_ROOT``) lets KiCad fill the generated board and
holds every feature to what the description intends -- four spokes of the
stated width, the neck above the minimum width present and the one below it
gone, the island removed, the keep-out empty -- and builds the whole package.
"""

import io
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from shapely.geometry import Polygon, box

from kicad_fusion.emit import fusion_board
from kicad_fusion.ir import sexpr
from kicad_fusion.verify import pour_fill
from kicad_fusion.verify import pour_fill_fixture as fixture

DESCRIPTION = Path(__file__).resolve().parents[1] / 'boards' / 'pour-fill-test.json'
ENGINE = bool(os.environ.get('KFR_KICAD_ROOT'))


def _template_board(thermal='10mil', edge='40mil', stack=('1', '304')):
    """An invented native board of another design: its own outline, part, pour and caches."""
    layers = ''.join('<layerdef layer="%s" type="Signal"/>' % number for number in stack)
    # a saved design always states its stack; the 304-numbered dialect writes it as (1*64)
    setup = '(1*64)' if '304' in stack else '(%s*%s)' % (stack[0], stack[-1])
    return ('<?xml version="1.0" encoding="utf-8"?><eagle version="9.7.0"><drawing>'
            '<settings><setting extendedlayers="yes"/></settings><layers/><board>'
            '<plain><wire x1="0" y1="0" x2="90" y2="0" width="0.15" layer="20"/>'
            '<wire x1="90" y1="0" x2="90" y2="60" width="0.15" layer="20"/>'
            '<wire x1="90" y1="60" x2="0" y2="60" width="0.15" layer="20"/>'
            '<wire x1="0" y1="60" x2="0" y2="0" width="0.15" layer="20"/>'
            '<text x="5" y="5" size="1" layer="21">other board</text></plain>'
            '<libraries><library name="L"><packages><package name="HOLE">'
            '<circle x="0" y="0" radius="1" width="0.1" layer="20"/></package></packages></library></libraries>'
            '<classes><class number="0" name="default" width="0" drill="0"/></classes>'
            '<designrules name="rules"><param name="layerSetup" value="%s"/>' % setup +
            '<param name="mdWireWire" value="6mil"/>'
            '<param name="mdWirePad" value="6mil"/><param name="mdWireVia" value="6mil"/>'
            '<param name="mdPadPad" value="6mil"/><param name="mdPadVia" value="6mil"/>'
            '<param name="mdViaVia" value="6mil"/><param name="mdCopperDimension" value="%s"/>'
            '<param name="slThermalIsolate" value="%s"/><param name="slThermalsForVias" value="0"/>'
            '<layerstackup>%s</layerstackup></designrules>'
            '<elements><element name="H1" library="L" package="HOLE" x="10" y="10"/></elements>'
            '<signals><signal name="OLD"><polygonpour layer="1" width="0.2"><polygonoutlineobjects>'
            '<vertex x="0" y="0"/><vertex x="9" y="0"/><vertex x="9" y="9"/></polygonoutlineobjects>'
            '</polygonpour></signal></signals>'
            '<mfgpreviewcolors/><sketches><sketch type="outline" name="Outline" refkey="1"/></sketches>'
            '<boardshape><polygonoutlinesegments><vertex x="0" y="0"/><vertex x="90" y="0"/>'
            '<vertex x="90" y="60"/><vertex x="0" y="60"/><vertex x="0" y="0"/></polygonoutlinesegments>'
            '<polygonholelist/></boardshape><errors><approved hash="1"/></errors>'
            '</board></drawing></eagle>' % (edge, thermal, layers))


def _template_archive(path, **rules):
    """The archive shape the reader insists on: one nested board, one nested schematic, the rest."""
    def nested(name, payload):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as inner:
            inner.writestr('Doc[Active]/electron.BlobParts/ExtFile.1' + name, payload)
            inner.writestr('Manifest.dat', b'manifest')
        return buffer.getvalue()
    with zipfile.ZipFile(path, 'w') as outer:
        outer.writestr('b.fbrd', nested('.brd', _template_board(**rules).encode('utf-8')))
        outer.writestr('s.fsch', nested('.sch', b'<eagle version="9.7.0"><drawing><schematic/></drawing></eagle>'))
        outer.writestr('m.f3d', b'three-d document of the other board')
        outer.writestr('Manifest.json', b'{"k": 1}')
        outer.writestr('DesignDescription.json', json.dumps({'designDescription': {'designGraphs': [{'designObjects': [
            {'friendlyName': 'Other Design', 'displayName': 'Other Design', 'rootFileName': 'Other Design.fbrd'},
            {'friendlyName': 'Other Design', 'metadata': {'rootFileName': 'Other Design 3D.f3d'}}]}]}}))
    return path


def _with_fills(text):
    """The rendered board with each pour filled by hand: its outline cut to the board."""
    tree = sexpr.parse(text)
    xs, ys = [], []
    for line in sexpr.children(tree, 'gr_line'):
        for key in ('start', 'end'):
            point = sexpr.child(line, key)
            xs.append(float(point[1]))
            ys.append(float(point[2]))
    inside = box(min(xs) + 1, min(ys) + 1, max(xs) - 1, max(ys) - 1)
    for zone in sexpr.children(tree, 'zone'):
        if sexpr.child(zone, 'keepout') is not None:
            continue
        ring = [(float(p[1]), float(p[2])) for p in sexpr.children(sexpr.child(sexpr.child(zone, 'polygon'), 'pts'), 'xy')]
        cut = Polygon(ring).intersection(inside)
        points = [sexpr.Node(['xy', repr(x), repr(y)]) for x, y in list(cut.exterior.coords)[:-1]]
        zone.append(sexpr.Node(['filled_polygon', sexpr.Node(['layer', sexpr.Q(str(sexpr.value(zone, 'layer')))]),
                                sexpr.Node(['pts', *points])]))
    return sexpr.dumps(tree) + '\n'


class DescriptionTest(unittest.TestCase):

    def setUp(self):
        self.description = fixture.load_description(DESCRIPTION)
        self.text, self.project, self.features = fixture.render(self.description)
        self.tree = sexpr.parse(self.text)

    def test_the_same_description_gives_the_same_bytes(self):
        again = fixture.render(fixture.load_description(DESCRIPTION))
        self.assertEqual(again[0], self.text)
        self.assertEqual(json.dumps(again[2], sort_keys=True), json.dumps(self.features, sort_keys=True))

    def test_the_board_is_a_two_layer_rectangle_of_the_stated_size(self):
        copper = [str(row[1]) for row in sexpr.child(self.tree, 'layers')[1:] if str(row[1]).endswith('.Cu')]
        self.assertEqual(copper, ['F.Cu', 'B.Cu'])
        lines = [n for n in sexpr.children(self.tree, 'gr_line') if sexpr.value(n, 'layer') == 'Edge.Cuts']
        xs = [float(sexpr.child(n, key)[1]) for n in lines for key in ('start', 'end')]
        ys = [float(sexpr.child(n, key)[2]) for n in lines for key in ('start', 'end')]
        self.assertEqual(len(lines), 4)
        self.assertEqual([max(xs) - min(xs), max(ys) - min(ys)], self.description['size_mm'])
        self.assertEqual([min(xs), min(ys)], self.description['origin_mm'])

    def test_every_feature_is_labelled_once_in_silkscreen_and_probed(self):
        labels = Counter(str(n[1]) for n in sexpr.children(self.tree, 'gr_text') if sexpr.value(n, 'layer') == 'F.SilkS')
        ids = [feature['id'] for feature in self.description['features']]
        self.assertEqual(ids, list('ABCDEFGHIJK'))
        self.assertEqual(labels, Counter(ids + ['POUR FILL TEST']))             # and the board says what it is
        texts = [str(n[1]) for n in sexpr.children(self.tree, 'gr_text')]
        self.assertEqual(texts[-1], self.description['title']['text'])           # written last: no identifier moves
        self.assertEqual([feature['id'] for feature in self.features['features']], ids)
        for feature in self.features['features']:
            self.assertTrue(feature['measures'], feature['id'])
            self.assertTrue(feature['title'])
            for spec in feature['measures']:
                self.assertIn(spec['kind'], ('present', 'clearance', 'section', 'relief', 'net_gap', 'connected'))
                pour_fill.measure({}, spec)                      # every probe is one the comparison can evaluate

    def test_three_pours_and_one_keepout_carry_the_stated_parameters(self):
        p = self.description['parameters']
        zones = sexpr.children(self.tree, 'zone')
        pours = [z for z in zones if sexpr.child(z, 'keepout') is None]
        self.assertEqual(len(zones) - len(pours), 1)
        found = sorted((str(sexpr.child(z, 'net')[-1]), str(sexpr.value(z, 'layer')), int(sexpr.value(z, 'priority')))
                       for z in pours)
        self.assertEqual(found, [('GND', 'B.Cu', 1), ('GND', 'F.Cu', 1), ('VCC', 'F.Cu', 0)])
        for zone in pours:
            fill = sexpr.child(zone, 'fill')
            self.assertEqual(float(sexpr.value(sexpr.child(zone, 'connect_pads'), 'clearance')), p['clearance_mm'])
            self.assertEqual(float(sexpr.value(zone, 'min_thickness')), p['min_width_mm'])
            self.assertEqual(float(sexpr.value(fill, 'thermal_gap')), p['thermal_gap_mm'])
            self.assertEqual(float(sexpr.value(fill, 'thermal_bridge_width')), p['thermal_spoke_width_mm'])
            self.assertEqual(int(sexpr.value(fill, 'island_removal_mode')), 0)
        rules = self.project['board']['design_settings']['rules']
        self.assertEqual(rules['min_copper_edge_clearance'], p['edge_clearance_mm'])
        self.assertEqual(self.project['net_settings']['classes'][0]['clearance'], p['net_class_clearance_mm'])

    def test_solid_pads_are_marked_on_the_pad_because_that_is_what_the_exporter_carries(self):
        marked = {}
        for footprint in sexpr.children(self.tree, 'footprint'):
            reference = next(str(prop[2]) for prop in sexpr.children(footprint, 'property') if str(prop[1]) == 'Reference')
            marked[reference] = [sexpr.value(pad, 'zone_connect') for pad in sexpr.children(footprint, 'pad')]
        self.assertEqual(marked['A1'], [None, None, None])
        self.assertEqual([str(v) for v in marked['B1']], ['2', '2', '2'])

    def test_the_necks_are_drawn_just_above_and_just_below_the_minimum_width(self):
        p = self.description['parameters']
        necks = {f['id']: f for f in self.description['features'] if f['kind'] == 'neck'}
        self.assertGreater(necks['E']['neck_mm'], p['min_width_mm'])
        self.assertLess(necks['F']['neck_mm'], p['min_width_mm'])
        for feature in self.features['features']:
            if feature['id'] not in necks:
                continue
            section = next(m for m in feature['measures'] if m['kind'] == 'section')
            between = abs(section['to'][1] - section['from'][1]) - p['track_width_mm']       # edge to edge
            self.assertAlmostEqual(between - 2 * p['clearance_mm'], necks[feature['id']]['neck_mm'], places=6)
        intended = {f['id']: f['measures'][0]['intended'] for f in self.features['features'] if f['id'] in necks}
        self.assertEqual(intended['E'], {'copper_mm': 0.3, 'pieces': 1})
        self.assertEqual(intended['F'], {'copper_mm': 0.0, 'pieces': 0})

    def test_the_island_ring_is_closed_and_of_another_net(self):
        ring = next(f for f in self.description['features'] if f['kind'] == 'island')['box']
        ox, oy = self.description['origin_mm']
        corners = {(ox + x, oy + y) for x in ring[0::2] for y in ring[1::2]}
        ends = Counter()
        for segment in sexpr.children(self.tree, 'segment'):
            for key in ('start', 'end'):
                point = (float(sexpr.child(segment, key)[1]), float(sexpr.child(segment, key)[2]))
                if point in corners:
                    self.assertEqual(str(sexpr.child(segment, 'net')[-1]), 'SIG')
                    ends[point] += 1
        self.assertEqual(ends, Counter({corner: 2 for corner in corners}))

    def test_a_bad_description_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = json.loads(DESCRIPTION.read_text(encoding='utf-8'))
            for change, word in ((lambda d: d['features'].append(dict(d['features'][0])), 'repeat'),
                                 (lambda d: d['features'][0].update(kind='spiral'), 'unknown kind'),
                                 (lambda d: d['parameters'].update(island_removal='sometimes'), 'island_removal'),
                                 (lambda d: d.pop('pours'), 'pours')):
                data = json.loads(json.dumps(good))
                change(data)
                path = Path(tmp) / 'd.json'
                path.write_text(json.dumps(data), encoding='utf-8')
                with self.subTest(word=word), self.assertRaises(fixture.FixtureError) as caught:
                    fixture.load_description(path)
                self.assertIn(word, str(caught.exception))
            with self.assertRaises(fixture.FixtureError):
                fixture.load_description(Path(tmp) / 'absent.json')


class NewBoardTemplateTest(unittest.TestCase):

    def setUp(self):
        self.text = fixture.render(fixture.load_description(DESCRIPTION))[0]
        self.tree = sexpr.parse(self.text)
        self.template = ET.fromstring(_template_board())
        self.derived, self.report = fusion_board.new_board_template(self.template, self.tree)
        self.board = self.derived.find('drawing/board')

    def test_nothing_of_the_other_board_is_left(self):
        for tag in ('libraries', 'elements', 'signals', 'errors'):
            self.assertEqual(len(self.board.find(tag)), 0, tag)
        self.assertIsNone(self.board.find('sketches'))
        self.assertEqual({node.tag for node in self.board.find('plain')}, {'wire'})
        self.assertEqual(self.report['removed'], ['boardshape', 'sketches'])

    def test_the_stack_and_rules_are_the_templates_own(self):
        self.assertEqual(ET.tostring(self.board.find('designrules')),
                         ET.tostring(self.template.find('drawing/board/designrules')))
        self.assertEqual(ET.tostring(self.derived.find('drawing/settings')),
                         ET.tostring(self.template.find('drawing/settings')))
        self.assertEqual(len(self.template.find('drawing/board/elements')), 1)        # the template is not changed

    def test_the_outline_is_the_new_boards_in_the_native_frame(self):
        wires = Counter(tuple(sorted(((float(w.get('x1')), float(w.get('y1'))), (float(w.get('x2')), float(w.get('y2'))))))
                        for w in self.board.findall('plain/wire'))
        self.assertEqual(wires, Counter({((0, 0), (50, 0)): 1, ((50, 0), (50, 30)): 1,
                                         ((0, 30), (50, 30)): 1, ((0, 0), (0, 30)): 1}))
        self.assertEqual(self.report['origin_mm'], [100, 110])
        self.assertEqual(fusion_board.frame(self.derived, self.tree), (100, 110))

    def test_the_cached_shape_is_written_again_closed_counter_clockwise_with_the_cut_out(self):
        shape = self.board.find('boardshape')
        self.assertEqual(list(self.board).index(shape), list(self.board).index(self.board.find('mfgpreviewcolors')) + 1)
        ring = [(float(v.get('x')), float(v.get('y'))) for v in shape.find('polygonoutlinesegments')]
        self.assertEqual(ring[0], ring[-1])
        self.assertEqual(Polygon(ring).area, 1500)
        self.assertTrue(Polygon(ring).exterior.is_ccw)
        holes = shape.findall('polygonholelist/polygonholesegments')
        self.assertEqual(len(holes), 1)
        hole = [(float(v.get('x')), float(v.get('y'))) for v in holes[0]]
        self.assertEqual(hole[0], hole[-1])
        self.assertEqual(len(hole), 89)
        centre = Polygon(hole).centroid
        self.assertAlmostEqual(centre.x, 8, places=6)
        self.assertAlmostEqual(centre.y, 30 - 24.5, places=6)           # y is up in the native frame
        for x, y in hole:
            self.assertAlmostEqual(((x - 8) ** 2 + (y - 5.5) ** 2) ** 0.5, 2, places=6)

    def test_the_exporter_accepts_the_derived_template_and_refuses_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'b.kicad_pcb'
            path.write_text(self.text, encoding='utf-8')
            nets = {name: name for name in ('GND', 'VCC', 'SIG')}
            with self.assertRaises(ValueError):
                fusion_board.build(self.template, path, nets, {})         # another outline: still refused
            document, _, report = fusion_board.build(self.derived, path, nets, {})
        self.assertEqual(report['frame_mm'], [100, 110])
        pours = [(s.get('name'), p.get('layer')) for s in document.iter('signal') for p in s.findall('polygonpour')]
        self.assertEqual(sorted(pours), [('GND', '1'), ('GND', '304'), ('VCC', '1')])

    def test_an_outline_it_cannot_write_is_refused(self):
        # arcs are written (as curved wires); a Bezier curve on the outline is not
        curve = self.text.replace('(gr_text "A"', '(gr_curve (pts (xy 100 80) (xy 101 81) (xy 101 79) (xy 102 80)) '
                                  '(stroke (width 0.1) (type solid)) (layer "Edge.Cuts")) (gr_text "A"', 1)
        with self.assertRaises(ValueError) as caught:
            fusion_board.new_board_template(self.template, sexpr.parse(curve))
        self.assertIn('lines, arcs and circular cut-outs', str(caught.exception))
        open_outline = self.text.replace('(end 100 80)', '(end 100 81)', 1)
        self.assertNotEqual(open_outline, self.text)
        with self.assertRaises(ValueError) as caught:
            fusion_board.new_board_template(self.template, sexpr.parse(open_outline))
        self.assertIn('not closed', str(caught.exception))


class ExportTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)
        text, project, features = fixture.render(fixture.load_description(DESCRIPTION))
        self.board = self.work / 'board' / 'pour-fill-test.kicad_pcb'
        self.board.parent.mkdir()
        self.board.write_text(_with_fills(text), encoding='utf-8')
        self.board.with_suffix('.kicad_pro').write_text(json.dumps(project), encoding='utf-8')
        self.features = self.work / 'board' / 'features.json'
        self.features.write_text(json.dumps(features), encoding='utf-8')

    def export(self, archive=False, **rules):
        template = _template_archive(self.work / ('template-%d.f3z' % len(rules)), **rules)
        report, paths = fixture.export(self.board, template, self.work / ('out-%d' % len(rules)), 'pour-fill-test',
                                       archive=archive)
        return template, report, paths

    def test_the_upload_is_the_board_alone_and_says_what_it_keeps_of_the_template(self):
        template, report, paths = self.export()
        self.assertEqual(sorted(paths), ['brd', 'document'])
        self.assertEqual(sorted(p.name for p in paths['brd'].parent.iterdir()), ['pour-fill-test.brd'])
        self.assertEqual(report['upload'], {'file': 'pour-fill-test.brd', 'sha256': fixture._sha(paths['brd']),
                                            'form': 'board document alone (.brd)',
                                            'holds': 'one board; no schematic, no 3D document, no project'})
        self.assertEqual(report['outputs'], {'pour-fill-test.brd': fixture._sha(paths['brd'])})
        self.assertEqual(report['template']['sha256'], fixture._sha(template))
        foreign = report['foreign_content']
        origin = {row['section']: row['origin'] for row in foreign['sections']}
        self.assertEqual(foreign['remaining'], ['classes', 'designrules', 'settings'])
        self.assertEqual((origin['mfgpreviewcolors'], origin['layers']), ('empty', 'empty'))   # this template has none
        for written in ('plain', 'libraries', 'elements', 'signals', 'boardshape'):
            self.assertEqual(origin[written], 'written for this board', written)
        self.assertEqual(origin['errors'], 'empty')
        self.assertNotIn('sketches', origin)
        self.assertEqual(foreign['not_in_the_upload'], ['DesignDescription.json', 'Manifest.json', 'm.f3d', 's.fsch'])
        self.assertEqual((foreign['template_names_searched'], foreign['template_names_found']), (5, []))
        raw = paths['brd'].read_bytes()
        for word in (b'Other Design', b'other board', b'OLD', b'H1', b'HOLE'):
            self.assertNotIn(word, raw)
        self.assertTrue(any('not been opened in the application' in line for line in report['not_verified']))

    def test_the_names_of_the_template_are_read_from_its_description_and_one_in_the_board_is_refused(self):
        template = _template_archive(self.work / 'named.f3z')
        self.assertEqual(fixture.template_names(template),
                         ['Other Design', 'Other Design 3D', 'Other Design 3D.f3d', 'Other Design.fbrd', 'named'])
        text = self.board.read_text(encoding='utf-8').replace('"POUR FILL TEST"', '"Other Design"')
        self.assertIn('"Other Design"', text)
        self.board.write_text(text, encoding='utf-8')
        with self.assertRaises(fixture.FixtureError) as caught:
            fixture.export(self.board, template, self.work / 'refused', 'pour-fill-test')
        self.assertIn('would carry a name of the template design: Other Design', str(caught.exception))
        self.assertFalse((self.work / 'refused' / 'pour-fill-test.brd').exists())

    def test_the_archive_is_written_only_when_asked_and_keeps_everything_else(self):
        template, report, paths = self.export(archive=True)
        self.assertEqual(report['frame_mm'], [100, 110])
        alone, _ = pour_fill.fusion_document(paths['brd'])
        packed, kind = pour_fill.fusion_document(paths['f3z'])
        self.assertEqual(kind, 'f3z')
        self.assertEqual(ET.tostring(alone), ET.tostring(packed))
        with zipfile.ZipFile(template) as before, zipfile.ZipFile(paths['f3z']) as after:
            self.assertEqual(before.namelist(), after.namelist())
            for name in before.namelist():
                if not name.endswith('.fbrd'):
                    self.assertEqual(before.read(name), after.read(name), name)
        actions = {name: member['action'] for name, member in report['archive_members'].items()}
        self.assertEqual(Counter(actions.values()), Counter({'preserved': 4, 'replaced': 1}))
        self.assertEqual(report['outputs'][paths['brd'].name], fixture._sha(paths['brd']))
        self.assertEqual(report['upload']['file'], 'pour-fill-test.brd')            # still the upload
        self.assertTrue(any('it is not the file to upload' in line for line in report['not_verified']))

    def test_the_exported_pours_carry_no_fill_and_the_right_settings(self):
        _, report, paths = self.export()
        root, _ = pour_fill.fusion_document(paths['brd'])
        pours = pour_fill.fusion_pours(root)
        self.assertEqual(len(pours), 3)
        self.assertTrue(all(pour['shapes'] is None for pour in pours))
        found = {(p['net'], p['layer']): p['attributes'] for p in pours}
        self.assertEqual(found[('GND', '1')], {'layer': '1', 'width': '0.25', 'thermalwidth': '0.4', 'isolate': '0.3',
                                               'rank': '5', 'orphans': 'no'})
        self.assertEqual(found[('VCC', '1')]['rank'], '6')
        self.assertEqual(found[('GND', '304')]['layer'], '304')
        restricts = [n for n in root.findall('drawing/board/plain/polygon') if n.get('layer') in ('41', '42', '43')]
        self.assertEqual([n.get('layer') for n in restricts], ['41'])
        self.assertEqual({(n.tag, n.get('width')) for n in root.find('drawing/board/plain') if n.get('layer') == '20'},
                         {('wire', '0.002'), ('circle', '0.2')})
        thermals = {(e.get('name'), pad.get('name')): pad.get('thermals')
                    for e in root.findall('drawing/board/elements/element')
                    for package in root.iter('package') if package.get('name') == e.get('package')
                    for pad in list(package.findall('smd')) + list(package.findall('pad'))}
        self.assertEqual({thermals[('A1', n)] for n in '123'}, {'yes'})
        self.assertEqual({thermals[('B1', n)] for n in '123'}, {'no'})

    def test_the_mapping_states_what_is_written_and_what_is_only_retained(self):
        _, report, paths = self.export()
        table = fixture.mapping(self.board, paths['brd'], tuple(report['frame_mm']))
        rows = {(row[0], row[1]): row for row in table['pours']}
        clearance = rows[('F.Cu / GND', 'connect_pads clearance')]
        self.assertEqual((clearance[2], clearance[3], clearance[4], clearance[5]),
                         (0.3, 'polygonpour isolate', '0.3', 'written'))
        self.assertEqual(rows[('F.Cu / VCC', 'priority')][4], '6')
        self.assertEqual(rows[('B.Cu / GND', 'zone layer')][4], '304')
        gap = rows[('F.Cu / GND', 'fill thermal_gap')]
        self.assertEqual((gap[2], gap[4]), (0.254, '10mil'))
        self.assertIn('NOT WRITTEN', gap[5])
        self.assertIn('equal to the KiCad value', gap[5])
        self.assertEqual(rows[('F.Cu / GND', 'zone pad connection')][5], 'NOT WRITTEN')
        edge = next(row for row in table['board'] if row[1] == 'copper to edge clearance')
        self.assertIn('equal to the KiCad value', edge[5])
        page = fixture.mapping_markdown(table, report)
        for wanted in ('polygonpour isolate', 'slThermalIsolate', 'NOT WRITTEN', 'A1.3', 'restrict layer',
                       'A Fusion point (x, y) is the KiCad point (x + 100, 110 - y).'):
            self.assertIn(wanted, page)

    def test_a_retained_rule_that_differs_is_said_to_differ(self):
        _, report, paths = self.export(thermal='20mil', edge='10mil')
        table = fixture.mapping(self.board, paths['brd'], tuple(report['frame_mm']))
        gap = next(row for row in table['pours'] if row[1] == 'fill thermal_gap')
        edge = next(row for row in table['board'] if row[1] == 'copper to edge clearance')
        self.assertIn('DIFFERS from the KiCad value', gap[5])
        self.assertIn('DIFFERS from the KiCad value', edge[5])
        # and the comparison of a file made from it names the two settings
        returned = fixture.simulated_return(paths['brd'], pour_fill.kicad_board(self.board)['fills'],
                                            {'1': 'F.Cu', '304': 'B.Cu'}, tuple(report['frame_mm']),
                                            self.work / 'returned.brd')
        result = pour_fill.compare(self.board, returned, frame=tuple(report['frame_mm']))
        self.assertEqual(result['exit_code'], 5)
        self.assertTrue(any('thermal gap' in finding for finding in result['findings']))
        self.assertTrue(any('edge clearance' in finding for finding in result['findings']))

    def test_the_dry_run_reaches_agreement_difference_a_changed_design_and_not_verified(self):
        _, report, paths = self.export()
        record = fixture.dry_run(self.board, paths['brd'], self.features, report, self.work / 'dry')
        self.assertTrue(record['passed'])
        self.assertTrue(all(record['checks'].values()), record['checks'])
        self.assertEqual(len(record['checks']), 6)
        self.assertTrue(record['synthetic'])
        self.assertEqual([(c['case'], c['exit'], c['status'], c['container']) for c in record['cases']],
                         [('agrees', 0, 'within_tolerance', 'brd'), ('agrees_as_board_file', 0, 'within_tolerance', 'fbrd'),
                          ('differs', 5, 'differs', 'brd'), ('design_changed', 5, 'design_changed', 'brd'),
                          ('not_verified', 6, 'not_verified', 'brd')])
        cases = {c['case']: c for c in record['cases']}
        self.assertEqual([c['design'] for c in record['cases']],
                         ['unchanged', 'unchanged', 'unchanged', 'changed', 'unchanged'])
        changed = cases['design_changed']
        self.assertEqual(changed['design_changes'], ['pad', 'pour setting', 'track'])
        self.assertEqual(len(record['altered']['design_edits']), 3)
        self.assertTrue(changed['findings'][0].startswith('design changed: pad '))
        self.assertEqual(changed['not_comparable_layers'], ['F.Cu'])
        self.assertEqual(changed['layer_status'], {'B.Cu / GND': 'within_tolerance', 'F.Cu / GND': 'not_comparable',
                                                   'F.Cu / VCC': 'not_comparable'})
        self.assertIn('export the board as a Fusion board file (.fbrd) instead', cases['not_verified']['what_to_do'])
        page = (self.work / 'dry' / 'dry-run-design-changed.md').read_text(encoding='utf-8')
        self.assertIn('Verdict: **design changed** (exit 5)', page)
        self.assertIn('not comparable', page)
        with zipfile.ZipFile(self.work / 'dry' / 'SYNTHETIC-return-kicad-fill-unaltered.fbrd') as container:
            self.assertEqual(len([n for n in container.namelist() if 'BlobParts' in n and n.endswith('.brd')]), 1)
        agrees = json.loads((self.work / 'dry' / 'dry-run-agrees.json').read_text(encoding='utf-8'))
        self.assertEqual([row['symmetric_difference_mm2'] for row in agrees['layers']], [0.0, 0.0, 0.0])
        self.assertEqual({pour['outline'] for pour in agrees['pours']}, {'same'})
        differs = json.loads((self.work / 'dry' / 'dry-run-differs.json').read_text(encoding='utf-8'))
        shrunk = record['altered']['shrunk_by_0.1_mm']
        row = next(r for r in differs['layers'] if (r['layer'], r['net']) == (shrunk['layer'], shrunk['net']))
        self.assertAlmostEqual(row['edge_distance_mm']['p50'], 0.1, places=3)
        self.assertTrue(all(name.startswith(('SYNTHETIC-', 'dry-run')) for name in os.listdir(self.work / 'dry')))

    def test_a_synthetic_return_is_read_back_as_the_fill_it_was_written_from(self):
        _, report, paths = self.export()
        fills = pour_fill.kicad_board(self.board)['fills']
        ring_with_hole = fills[('F.Cu', 'GND')].difference(box(110, 90, 115, 95))
        altered = {('F.Cu', 'GND'): lambda g: ring_with_hole}
        out = fixture.simulated_return(paths['brd'], fills, {'1': 'F.Cu', '304': 'B.Cu'}, (100, 110),
                                       self.work / 'r.brd', altered)
        root, _ = pour_fill.fusion_document(out)
        read, stored, _ = pour_fill.fusion_fills(pour_fill.fusion_pours(root), {'1': 'F.Cu', '304': 'B.Cu'}, (100, 110))
        self.assertAlmostEqual(read[('F.Cu', 'GND')].symmetric_difference(ring_with_hole).area, 0, places=9)
        self.assertEqual(len(read[('F.Cu', 'GND')].interiors), 1)
        self.assertAlmostEqual(read[('B.Cu', 'GND')].symmetric_difference(fills[('B.Cu', 'GND')]).area, 0, places=9)
        # in the file the hole sits in the native frame: x - 100, 110 - y
        hole = root.find('.//polygonholesegments')
        self.assertEqual({(v.get('x'), v.get('y')) for v in hole}, {('10', '20'), ('15', '20'), ('15', '15'), ('10', '15')})

    def test_the_design_edit_of_the_dry_run_is_three_edits_and_each_is_found(self):
        _, report, paths = self.export()
        fills = pour_fill.kicad_board(self.board)['fills']
        names = {'1': 'F.Cu', '304': 'B.Cu'}
        done = []
        out = fixture.simulated_return(paths['brd'], fills, names, (100, 110), self.work / 'edited.brd',
                                       edit=lambda root: done.extend(fixture.edit_design(root)))
        self.assertEqual(len(done), 3)
        before, _ = pour_fill.fusion_document(paths['brd'])
        after, _ = pour_fill.fusion_document(out)
        found = pour_fill.design_changes(before, after, names, (100, 110))
        self.assertEqual(done, ['part C1 moved 0.5 mm', 'one top track of net SIG deleted',
                                'isolate of the top pour set to 0.5'])
        self.assertEqual(Counter((c['kind'], c['change']) for c in found['changes']),      # a part of two surface pads
                         Counter({('pad', 'moved'): 2, ('track', 'gone'): 1, ('pour setting', 'changed'): 1}))
        self.assertEqual(found['affected_layers'], ['F.Cu'])
        moved = [c for c in found['changes'] if c['kind'] == 'pad']
        self.assertEqual({c['what'].split('.')[0] for c in moved}, {done[0].split()[1]})
        self.assertEqual({c['moved_mm'] for c in moved}, {0.5})
        untouched = fixture.simulated_return(paths['brd'], fills, names, (100, 110), self.work / 'untouched.brd')
        same, _ = pour_fill.fusion_document(untouched)
        self.assertEqual(pour_fill.design_changes(before, same, names)['verdict'], 'unchanged')

    def test_the_return_form_is_proven_only_by_a_file_that_holds_every_fill(self):
        _, report, paths = self.export()
        fills = pour_fill.kicad_board(self.board)['fills']
        saved = fixture.simulated_return(paths['brd'], fills, {'1': 'F.Cu', '304': 'B.Cu'}, (100, 110),
                                         self.work / 'a board file.fbrd')
        proven = fixture.return_evidence(pour_fill.stored_fill_survey([saved]))
        self.assertEqual(proven, 'read from `a board file.fbrd`, saved by Fusion in that form (3 of 3 pours hold it).')
        for files in ([], [paths['brd']], [self.work / 'absent.fbrd']):
            self.assertTrue(fixture.return_evidence(pour_fill.stored_fill_survey(files)).startswith('NOT PROVEN'))
        self.assertTrue(fixture.return_evidence(None).startswith('NOT PROVEN'))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(fixture.main(['forms', str(saved)]), 0)
        self.assertEqual(json.loads(out.getvalue())['forms']['fbrd']['verdict'], 'every pour holds a stored fill')
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(fixture.main(['forms', str(paths['brd'])]), 6)


@unittest.skipUnless(ENGINE, 'needs KiCad (KFR_KICAD_ROOT)')
class EngineTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.work = Path(cls._tmp.name)
        cls.package = fixture.package(DESCRIPTION, _template_archive(cls.work / 'template.f3z'), cls.work / 'package')
        cls.folder = cls.work / 'package'
        # a second package, given a board file that holds its fill as evidence of the return form
        saved = fixture.simulated_return(
            cls.folder / 'pour-fill-test.brd', pour_fill.kicad_board(cls.folder / 'pour-fill-test.kicad_pcb')['fills'],
            {'1': 'F.Cu', '304': 'B.Cu'}, (100, 110), cls.work / 'evidence' / 'saved by the application.fbrd')
        cls.proven = fixture.package(DESCRIPTION, cls.work / 'template.f3z', cls.work / 'proven', [saved])
        cls.reference = json.loads((cls.folder / 'kicad-reference.json').read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def values(self, feature):
        found = next(f for f in self.reference['features'] if f['id'] == feature)
        return {(v['measure'], v['value_name']): v['value'] for v in found['values']}

    def test_kicad_fills_every_feature_as_the_description_intends(self):
        self.assertEqual(self.reference['not_as_intended'], [])
        checked = [v for f in self.reference['features'] for v in f['values'] if 'as_intended' in v]
        self.assertGreater(len(checked), 40)
        self.assertTrue(all(v['as_intended'] for v in checked))

    def test_the_fill_is_the_engines_and_is_recorded(self):
        fill = self.reference['fill']
        self.assertEqual(fill['fills_removed_first'], 0)
        self.assertNotEqual(fill['source_board_sha256'], fill['filled_board_sha256'])
        self.assertEqual(fill['filled_board_sha256'], fixture._sha(self.folder / 'pour-fill-test.kicad_pcb'))
        layers = {(row['layer'], row['net']): row for row in self.reference['layers']}
        self.assertEqual(sorted(layers), [('B.Cu', 'GND'), ('F.Cu', 'GND'), ('F.Cu', 'VCC')])
        self.assertTrue(all(row['area_mm2'] > 200 and row['islands'] == 1 for row in layers.values()))

    def test_the_engine_fills_the_same_board_to_the_same_bytes(self):
        board, _ = fixture.write_board(DESCRIPTION, self.work / 'again' / 'unfilled')
        first, _ = fixture.fill(board, self.work / 'again' / 'one')
        second, _ = fixture.fill(board, self.work / 'again' / 'two')
        self.assertEqual(fixture._sha(first), fixture._sha(second))
        self.assertEqual(fixture._sha(first), self.reference['fill']['filled_board_sha256'])

    def test_the_designed_cases_come_out_as_designed(self):
        a, b = self.values('A'), self.values('B')
        self.assertEqual(a[('surface pad 1, top', 'spokes')], 4)
        self.assertAlmostEqual(a[('surface pad 1, top', 'spoke_width_mm')], 0.4, places=2)
        self.assertAlmostEqual(a[('through pad 3, bottom', 'gap_mm')], 0.254, delta=0.01)
        self.assertEqual(b[('surface pad 1, top', 'spokes')], 0)
        self.assertEqual(b[('through pad 3, bottom', 'covered')], 1.0)
        self.assertAlmostEqual(self.values('C')[('pour to the track', 'distance_mm')], 0.3, delta=0.005)
        self.assertAlmostEqual(self.values('D')[('pour to the via, bottom', 'distance_mm')], 0.3, delta=0.005)
        self.assertAlmostEqual(self.values('E')[('copper across the neck', 'copper_mm')], 0.3, delta=0.005)
        self.assertEqual(self.values('F')[('copper across the neck', 'copper_mm')], 0.0)
        self.assertIs(self.values('G')[('pour inside the ring', 'copper')], False)
        self.assertIs(self.values('H')[('pour inside the keep-out', 'copper')], False)
        self.assertIs(self.values('I')[('lower-priority pour in the overlap', 'copper')], False)
        self.assertAlmostEqual(self.values('I')[('gap between the two pours', 'distance_mm')], 0.3, delta=0.01)
        # KiCad takes the edge clearance from the centre of the outline line, whatever its width
        j = self.values('J')
        self.assertAlmostEqual(j[('pour to the cut-out', 'distance_mm')], 1.016, delta=0.005)
        self.assertAlmostEqual(j[('pour to the board edge', 'distance_mm')], 1.016, delta=0.005)
        self.assertAlmostEqual(self.values('K')[('copper along a probe across the drawn edge', 'copper_mm')], 3.0,
                               delta=0.005)

    def test_the_package_is_data_only_and_names_what_it_holds(self):
        names = sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob('*') if p.is_file())
        for wanted in ('INSTRUCTIONS.md', 'PARAMETER-MAPPING.md', 'export-report.json', 'kicad-fill-bottom.svg',
                       'kicad-fill-top.svg', 'kicad-reference.json', 'kicad-reference.md', 'package.json',
                       'pour-fill-test.brd', 'pour-fill-test.features.json', 'return-form-evidence.json', 'FILES.md',
                       'pour-fill-test.kicad_pcb', 'pour-fill-test.kicad_pro', 'dry-run/dry-run.json',
                       'dry-run/dry-run-design-changed.md', 'dry-run/SYNTHETIC-return-design-changed.brd'):
            self.assertIn(wanted, names)
        self.assertEqual([n for n in names if n.endswith(('.f3z', '.fbrd', '.brd')) and '/' not in n],
                         ['pour-fill-test.brd'])                                     # one file to upload, no other
        self.assertFalse([n for n in names if n.endswith(('.py', '.sh', '.js', '.mjs', '.bat', '.ps1', '.cmd'))])
        self.assertFalse([n for n in names if n.endswith(('.kicad_prl', '.drc.json'))])       # engine leftovers
        self.assertEqual(sorted(self.package['files']), [n for n in names if n != 'package.json'])
        recorded = self.package['files']
        self.assertEqual(recorded['pour-fill-test.brd'], fixture._sha(self.folder / 'pour-fill-test.brd'))
        self.assertEqual(self.package['upload']['sha256'], recorded['pour-fill-test.brd'])
        self.assertEqual(self.package['return']['file'], 'pour-fill-test-return.fbrd')

    def test_the_instructions_are_one_page_and_label_what_is_not_verified(self):
        instructions = (self.folder / 'INSTRUCTIONS.md').read_text(encoding='utf-8')
        for wanted in ('`pour-fill-test.brd`, and nothing else', 'Upload `pour-fill-test.brd` and open the board',
                       '       pour-fill-test-return.fbrd', 'Do not change', '**Not verified in Fusion.**',
                       'It names no menu', 'your Fusion version calls "upload", "fill the pours", "save" and "export"',
                       'Not verified: this file has never been opened in Fusion.', '"POUR FILL TEST"',
                       '50 x 30 mm', 'is not proven to hold it', 'stop, note the exact words, tell us',
                       'It offers no `.fbrd` export for this board: stop, tell us which forms it offers.',
                       'Settings only: design rules with the layer stack, net classes, editor settings.'):
            self.assertIn(wanted, instructions)
        for unwanted in ('.f3z', 'Ratsnest', 'RATSNEST', 'Repour', 'Other Design', 'python'):
            self.assertNotIn(unwanted, instructions)
        lines = instructions.splitlines()
        self.assertLess(len(lines), 62)                                             # one page
        self.assertLess(max(len(line) for line in lines), 100)
        files = (self.folder / 'FILES.md').read_text(encoding='utf-8')
        for wanted in ('python -m kicad_fusion.verify.pour_fill pour-fill-test.kicad_pcb <Downloads>/'
                       'pour-fill-test-return.fbrd --export-report export-report.json --features '
                       'pour-fill-test.features.json --exported pour-fill-test.brd',
                       fixture._sha(self.folder / 'pour-fill-test.brd'), fixture._sha(self.work / 'template.f3z'),
                       'Exit 6'):
            self.assertIn(wanted, files)

    def test_the_return_form_is_stated_as_proven_only_with_a_file_that_shows_it(self):
        without = (self.folder / 'INSTRUCTIONS.md').read_text(encoding='utf-8')
        self.assertIn('holds the filled copper:' + chr(10) + 'NOT PROVEN by a file read for this package', without)
        self.assertFalse(self.package['return']['proven_by_files_read'])
        self.assertTrue(any('no file read for this package' in line for line in self.package['export_not_verified']))
        self.assertEqual(json.loads((self.folder / 'return-form-evidence.json').read_text(encoding='utf-8'))['files'], [])
        proven = (self.work / 'proven' / 'INSTRUCTIONS.md').read_text(encoding='utf-8')
        self.assertIn('read from `saved by the application.fbrd`, saved by Fusion in that form (3 of 3 pours hold it).',
                      proven)
        self.assertTrue(self.proven['return']['proven_by_files_read'])
        self.assertFalse(any('no file read for this package' in line for line in self.proven['export_not_verified']))
        survey = json.loads((self.work / 'proven' / 'return-form-evidence.json').read_text(encoding='utf-8'))
        self.assertEqual(survey['forms']['fbrd']['verdict'], 'every pour holds a stored fill')
        self.assertEqual(survey['forms']['brd']['verdict'], 'no file of this form was read')

    def test_the_dry_run_on_the_engines_fill_passes_and_can_fail(self):
        self.assertTrue(self.package['dry_run_passed'])
        self.assertEqual([(c['case'], c['exit']) for c in self.package['dry_run']],
                         [('agrees', 0), ('agrees_as_board_file', 0), ('differs', 5), ('design_changed', 5),
                          ('not_verified', 6)])
        changed = json.loads((self.folder / 'dry-run' / 'dry-run-design-changed.json').read_text(encoding='utf-8'))
        self.assertEqual(changed['status'], 'design_changed')
        self.assertEqual(changed['returned_against_exported']['affected_layers'], ['F.Cu'])
        self.assertEqual({(row['layer'], row['status']) for row in changed['layers']},
                         {('F.Cu', 'not_comparable'), ('B.Cu', 'within_tolerance')})
        self.assertEqual({row['measured_status'] for row in changed['layers'] if row['layer'] == 'F.Cu'},
                         {'within_tolerance'})
        self.assertEqual({f['id']: f['verdict'] for f in changed['features']}['K'], 'same')        # bottom only
        self.assertEqual({f['id']: f['verdict'] for f in changed['features']}['G'], 'not_comparable')
        differs = json.loads((self.folder / 'dry-run' / 'dry-run-differs.json').read_text(encoding='utf-8'))
        verdicts = {feature['id']: feature['verdict'] for feature in differs['features']}
        self.assertEqual(verdicts['A'], 'differs')              # the relief that was closed
        self.assertEqual(verdicts['K'], 'differs')              # the layer that was shrunk
        self.assertEqual(verdicts['G'], 'same')
        agrees = json.loads((self.folder / 'dry-run' / 'dry-run-agrees.json').read_text(encoding='utf-8'))
        self.assertEqual({feature['verdict'] for feature in agrees['features']}, {'same'})

    def test_a_folder_that_is_not_empty_is_refused(self):
        with self.assertRaises(fixture.FixtureError):
            fixture.package(DESCRIPTION, self.work / 'template.f3z', self.folder)


if __name__ == '__main__':
    unittest.main()
