"""Copper pours through the native board export: every layer spelling, nothing guessed.

The defect this file starts from: the exporter read a pour's layer from
``(layer ...)`` only.  A pour rebuilt by a fresh import is written with
``(layers "F.Cu")``, so the first board that had been imported and was to be
exported again failed with ``KeyError: 'None'`` -- on a lookup, with no word
about pours or layers.  The tests below state the layer forms KiCad writes, what
one zone on several layers becomes, what is refused, and that the settings table
the exporter publishes (``POUR_SETTINGS``) names exactly the attributes it
writes.  All data is invented; no KiCad is needed.
"""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion.emit import fusion_board

OUTLINE = ((100, 50, 140, 50), (140, 50, 140, 80), (140, 80, 100, 80), (100, 80, 100, 50))
RING = '(xy 101 51) (xy 139 51) (xy 139 79) (xy 101 79)'


def _zone(scope, ring=RING, priority=1, islands=0, net='GND', key='aaaaaaaa-0000-0000-0000-000000000001'):
    return (f'(zone (net "{net}") {scope} (name "") (uuid "{key}") (hatch edge 0.5) '
            f'(priority {priority}) (connect_pads (clearance 0.3)) (min_thickness 0.25) '
            f'(filled_areas_thickness no) (fill (island_removal_mode {islands}) '
            f'(thermal_gap 0.254) (thermal_bridge_width 0.4)) (polygon (pts {ring})))')


def _board(*zones, copper=('F.Cu', 'B.Cu')):
    table = ' '.join(f'({index} "{name}" signal)' for index, name in enumerate(copper))
    outline = ' '.join(
        f'(gr_line (start {a} {b}) (end {c} {d}) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
        for a, b, c, d in OUTLINE)
    return f'(kicad_pcb (version 20260206) (generator "pcbnew") (layers {table}) {outline} {" ".join(zones)})'


def _template(numbers=('1', '16')):
    stack = ''.join(f'<layerdef layer="{n}" type="Signal"/>' for n in numbers)
    return ET.fromstring(f'''<eagle version="9.7.0"><drawing><layers/><board>
<plain>
<wire x1="0" y1="0" x2="40" y2="0" width="0.1" layer="20"/>
<wire x1="40" y1="0" x2="40" y2="30" width="0.1" layer="20"/>
<wire x1="40" y1="30" x2="0" y2="30" width="0.1" layer="20"/>
<wire x1="0" y1="30" x2="0" y2="0" width="0.1" layer="20"/>
</plain>
<libraries/>
<designrules name="d"><layerstackup>{stack}</layerstackup></designrules>
<elements/><signals/>
</board></drawing></eagle>''')


class PourExportTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _export(self, text, template=None):
        path = Path(self._tmp.name) / 'board.kicad_pcb'
        path.write_text(text, encoding='utf-8')
        document, _, report = fusion_board.build(
            template if template is not None else _template(), path, {'GND': 'GND', 'VCC': 'VCC'}, {})
        pours = [(signal.get('name'), pour) for signal in document.iter('signal')
                 for pour in signal.findall('polygonpour')]
        return pours, report

    def test_a_pour_written_with_layers_is_exported_like_one_written_with_layer(self):
        # The defect: (layers "F.Cu") is what a rebuilt pour carries, and it raised
        # KeyError('None').
        plural, _ = self._export(_board(_zone('(layers "F.Cu")')))
        single, _ = self._export(_board(_zone('(layer "F.Cu")')))
        self.assertEqual(len(plural), 1)
        self.assertEqual([(net, dict(pour.attrib)) for net, pour in plural],
                         [(net, dict(pour.attrib)) for net, pour in single])
        net, pour = plural[0]
        self.assertEqual(net, 'GND')
        self.assertEqual(dict(pour.attrib), {'layer': '1', 'width': '0.25', 'thermalwidth': '0.4',
                                             'isolate': '0.3', 'rank': '5', 'orphans': 'no'})
        # the outline is the drawn ring in the native frame: x - 100, 80 - y
        ring = [(v.get('x'), v.get('y')) for v in pour.find('polygonoutlineobjects')]
        self.assertEqual(ring, [('1', '29'), ('39', '29'), ('39', '1'), ('1', '1')])

    def test_the_bottom_layer_follows_the_template_stack(self):
        pours, _ = self._export(_board(_zone('(layers "B.Cu")')))
        self.assertEqual([pour.get('layer') for _, pour in pours], ['16'])
        extended, _ = self._export(_board(_zone('(layers "B.Cu")')), _template(('1', '304')))
        self.assertEqual([pour.get('layer') for _, pour in extended], ['304'])

    def test_a_zone_on_two_layers_is_one_pour_per_layer_and_is_reported(self):
        for scope in ('(layers "F.Cu" "B.Cu")', '(layers "F&B.Cu")', '(layers "*.Cu")'):
            with self.subTest(scope=scope):
                pours, report = self._export(_board(_zone(scope)))
                self.assertEqual([pour.get('layer') for _, pour in pours], ['1', '16'])
                self.assertEqual(len({ET.tostring(pour.find('polygonoutlineobjects')) for _, pour in pours}), 1)
                notes = [n for n in report['limitations'] if n['kind'] == 'pour_written_as_several_pours']
                self.assertEqual(len(notes), 1)
                self.assertEqual(notes[0]['pours'], 2)
                self.assertEqual(notes[0]['status'], 'not_verified')

    def test_one_layer_is_not_reported_as_split(self):
        _, report = self._export(_board(_zone('(layers "F.Cu")')))
        self.assertFalse([n for n in report['limitations'] if n['kind'] == 'pour_written_as_several_pours'])

    def test_rank_and_orphans_follow_priority_and_island_mode(self):
        pours, _ = self._export(_board(
            _zone('(layers "F.Cu")', priority=0, islands=1, net='VCC', key='aaaaaaaa-0000-0000-0000-000000000002'),
            _zone('(layer "F.Cu")', priority=5, islands=0)))
        found = {net: (pour.get('rank'), pour.get('orphans')) for net, pour in pours}
        self.assertEqual(found, {'VCC': ('6', 'yes'), 'GND': ('1', 'no')})

    def test_a_pour_outline_with_an_arc_is_refused_and_named(self):
        ring = '(xy 101 51) (arc (start 139 51) (mid 139.5 65) (end 139 79)) (xy 101 79)'
        with self.assertRaises(ValueError) as caught:
            self._export(_board(_zone('(layers "F.Cu")', ring=ring)))
        self.assertIn('arc', str(caught.exception))
        self.assertIn('aaaaaaaa-0000-0000-0000-000000000001', str(caught.exception))

    def test_a_pour_on_a_layer_outside_the_stack_is_refused_and_named(self):
        for scope in ('(layers "In1.Cu")', '(layer "F.SilkS")'):
            with self.subTest(scope=scope), self.assertRaises(ValueError) as caught:
                self._export(_board(_zone(scope)))
            self.assertIn('outside the copper stack', str(caught.exception))
            self.assertIn('aaaaaaaa-0000-0000-0000-000000000001', str(caught.exception))

    def test_a_zone_without_a_layer_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self._export(_board(_zone('')))
        self.assertIn('no layer', str(caught.exception))

    def test_the_published_settings_table_names_exactly_what_is_written(self):
        # POUR_SETTINGS is what a fill comparison reports as "carried"; a pour
        # attribute the table does not name, or a named one never written, would
        # make that report wrong without any test failing.
        pours, _ = self._export(_board(_zone('(layers "F.Cu")')))
        written = set(pours[0][1].attrib) | {'polygonoutlineobjects'}
        named = set()
        for _, native, state in fusion_board.POUR_SETTINGS:
            if state == 'written' and native.startswith('polygon'):
                named.add(native.split()[1].rstrip(',') if native.startswith('polygonpour ') else native.split()[0])
        self.assertEqual(named, written)
        states = {state for _, _, state in fusion_board.POUR_SETTINGS}
        self.assertEqual(states, {'written', 'retained', 'not written', 'refused'})
        for _, native, state in fusion_board.POUR_SETTINGS:
            if state in ('retained', 'not written'):
                for attribute in native.replace(',', ' ').split():
                    self.assertNotIn(attribute, written, native)


if __name__ == '__main__':
    unittest.main()
