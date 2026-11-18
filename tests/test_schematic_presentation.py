"""Source pin lettering must not erase leads; source fields keep their layout."""
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion import env
from kicad_fusion.emit import legacy_sch
from kicad_fusion.ir.sexpr import child, children, parse, dumps
from kicad_fusion.emit.reimport_schematic import presentation_independent, retained_project_settings


SOURCE = '''<eagle version="9.6.2"><drawing><schematic><libraries><library name="Passive">
<symbols><symbol name="R">
<wire x1="-2.54" y1="-0.889" x2="2.54" y2="-0.889" width="0.1524" layer="94"/>
<wire x1="2.54" y1="-0.889" x2="2.54" y2="0.889" width="0.1524" layer="94"/>
<wire x1="2.54" y1="0.889" x2="-2.54" y2="0.889" width="0.1524" layer="94"/>
<wire x1="-2.54" y1="0.889" x2="-2.54" y2="-0.889" width="0.1524" layer="94"/>
<pin name="1" x="-5.08" y="0" visible="off" length="short" direction="pas"/>
<pin name="2" x="5.08" y="0" visible="off" length="short" direction="pas" rot="R180"/>
<text x="0" y="2.54" size="1.778" layer="95" align="bottom-center">&gt;NAME</text>
<text x="0" y="-2.54" size="1.778" layer="96" align="top-center">&gt;VALUE</text>
</symbol></symbols><devicesets><deviceset name="R" prefix="R"><gates><gate name="G" symbol="R" x="0" y="0"/></gates>
<devices><device name="" package="P"><connects><connect gate="G" pin="1" pad="1"/><connect gate="G" pin="2" pad="2"/></connects></device></devices></deviceset></devicesets>
</library></libraries><parts><part name="R1" library="Passive" deviceset="R" device="" value="10k"/>
<part name="R2" library="Passive" deviceset="R" device="" value="20k"/></parts><sheets><sheet><plain/><instances>
<instance part="R1" gate="G" x="50.8" y="50.8" rot="R90" smashed="yes">
<attribute name="NAME" x="48.26" y="50.8" rot="R90" align="bottom-center" size="1.778"/>
<attribute name="VALUE" x="53.34" y="50.8" rot="R90" align="top-center" size="1.778"/></instance>
<instance part="R2" gate="G" x="76.2" y="50.8" rot="R90" smashed="yes">
<attribute name="VALUE" x="78.74" y="50.8" rot="R90" align="top-center" size="1.778"/></instance>
</instances><nets><net name="HI"><segment><pinref part="R1" gate="G" pin="2"/><pinref part="R2" gate="G" pin="2"/>
<wire x1="50.8" y1="55.88" x2="76.2" y2="55.88" width="0.1524" layer="91"/></segment></net>
<net name="LO"><segment><pinref part="R1" gate="G" pin="1"/><pinref part="R2" gate="G" pin="1"/>
<wire x1="50.8" y1="45.72" x2="76.2" y2="45.72" width="0.1524" layer="91"/></segment></net></nets></sheet></sheets></schematic></drawing></eagle>'''


class PresentationTests(unittest.TestCase):
    def test_added_drawing_defaults_do_not_exempt_rule_or_existing_pen_changes(self):
        import copy
        before = {'board': {'clearance': 0.5}, 'net_settings': {'classes': [
            {'name':'Default', 'clearance':0.5, 'wire_width':8}]}}
        after = copy.deepcopy(before)
        after['schematic'] = {'drawing': {'default_wire_thickness':6}}
        after['net_settings']['classes'][0]['bus_width'] = 12
        self.assertTrue(retained_project_settings(before, after))
        after['board']['clearance'] = 0.2
        self.assertFalse(retained_project_settings(before, after))
        after['board']['clearance'] = 0.5
        after['net_settings']['classes'][0]['wire_width'] = 6
        self.assertFalse(retained_project_settings(before, after))

    def test_scope_projection_accepts_graphic_visibility_but_rejects_moved_terminals(self):
        before = parse('(symbol S (property "Value" "10k" (at 2 3 0)) (pin passive line (at -5 0 0) (length 2) (hide yes) (name "1" (effects (hide yes))) (number "1")))')
        display = parse('(symbol S (property "Value" "10k" (at 4 3 90)) (pin passive line (at -5 0 0) (length 2) (name "1" (effects (hide yes))) (number "1")))')
        self.assertEqual(presentation_independent(before), presentation_independent(display))
        child(child(display, 'pin'), 'at')[1] = '-6'
        self.assertNotEqual(presentation_independent(before), presentation_independent(display))
        child(child(display, 'pin'), 'at')[1] = '-5'
        child(display, 'property')[2] = '20k'
        self.assertNotEqual(presentation_independent(before), presentation_independent(display))

    def test_pin_lettering_modes_keep_leads_and_electrical_identity(self):
        converter = legacy_sch._converter()
        for visible, name_hidden, number_hidden in [('off', True, True), ('pin', False, True),
                                                   ('pad', True, False), ('both', False, False)]:
            with self.subTest(visible=visible):
                source = ET.fromstring('<pin name="SENSE" x="-5.08" y="0" length="short" direction="in" visible="'+visible+'"/>')
                pin = parse(''.join(converter.pin_lines(source, {'SENSE': '7'}, {})))
                self.assertIsNone(child(pin, 'hide'))
                self.assertEqual(pin[1], 'input')
                self.assertEqual(child(pin, 'at')[1:], ['-5.08', '0', '0'])
                self.assertEqual(child(pin, 'length')[1], '2.54')
                self.assertEqual(child(pin, 'number')[1], '7')
                self.assertEqual(child(child(child(pin, 'name'), 'effects'), 'hide') is not None, name_hidden)
                self.assertEqual(child(child(child(pin, 'number'), 'effects'), 'hide') is not None, number_hidden)

    def test_synthetic_stacked_pins_keep_their_deliberate_hiding(self):
        converter = legacy_sch._converter()
        source = ET.fromstring('<pin name="P" x="0" y="0" length="short" direction="pas" visible="off"/>')
        tree = parse('(symbol X ' + ''.join(converter.pin_lines(source, {'P':'1 2'}, {}, expand_pads=True)) + ')')
        pins = children(tree, 'pin')
        self.assertIsNone(child(pins[0], 'hide'))
        self.assertIsNotNone(child(pins[1], 'hide'))

    def test_fields_keep_source_alignment_size_and_hidden_reference(self):
        converter = legacy_sch._converter()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'source.sch'; source.write_text(SOURCE)
            model = converter.Model(source)
            converter.PROJECT_NAME = 'Fixture'
            rule = {'R90': (90, None)}
            converter.emit_sheet(model, 1, root, rule, {}, standalone=False)
            sheet = root/converter.sheet_filename(1, model)
            before = parse(sheet.read_text())
            changes = legacy_sch.preserve_instance_fields(model, converter, root)
            after = parse(sheet.read_text())
            self.assertTrue(changes)
            self.assertEqual(children(before, 'wire'), children(after, 'wire'))
            self.assertEqual(child(before, 'lib_symbols'), child(after, 'lib_symbols'))
            parts = {legacy_sch._reference_of(p): p for p in children(after, 'symbol')}
            props = {p[1]:p for p in children(parts['R1'], 'property')}
            for name, justify in [('Reference','bottom'), ('Value','top')]:
                effects = child(props[name], 'effects')
                self.assertEqual(child(effects, 'justify')[1:], [justify])
                self.assertEqual(child(child(effects, 'font'), 'size')[1:], ['1.778','1.778'])
                self.assertEqual(child(props[name], 'at')[2:], ['246.38','0'])
            hidden = next(p for p in children(parts['R2'], 'property') if p[1]=='Reference')
            self.assertIsNotNone(child(child(hidden, 'effects'), 'hide'))
            # Applying source presentation twice is stable.
            self.assertEqual(legacy_sch.preserve_instance_fields(model, converter, root), [])

    def test_field_orientation_uses_source_axes_and_true_center(self):
        self.assertEqual(legacy_sch._field_orientation('R90','R90','bottom-center'), (0, ['bottom']))
        self.assertEqual(legacy_sch._field_orientation('MR0','MR0','center-left'), (0, ['left']))
        self.assertEqual(legacy_sch._field_orientation('R0','R0','center'), (0, []))
        with self.assertRaises(ValueError):
            legacy_sch._field_orientation('R0','R45','center')


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'), 'native KiCad opt-in')
class NativePresentationTests(unittest.TestCase):
    def test_visible_leads_and_source_netlist_in_engine_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root/'source.sch'; source.write_text(SOURCE)
            project = root/'project'
            legacy_sch.convert_schematic(source, project, 'Fixture')
            errors, _ = legacy_sch.check_parity(source, project)
            self.assertEqual(errors, [])
            out = root/'plots'; out.mkdir()
            result = env.run_hidden([str(env.kicad_cli()),'sch','export','svg','--output',str(out),
                                    str(project/'Fixture.kicad_sch')], kicad_config_home=root/'profile',
                                    crash_dialogs_suppressed=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            svg = next(p for p in out.glob('*.svg') if p.stem != 'Fixture')
            tree = ET.fromstring(svg.read_bytes())
            labels = [t.text for t in tree.iter() if t.tag.endswith('}text')]
            self.assertNotIn('1', labels, 'source-hidden pin lettering must not leak into native output')
            self.assertNotIn('2', labels)
            paths = {' '.join(p.get('d','').split()) for p in tree.iter() if p.tag.endswith('}path')}
            # Independent engine-rendered geometry at the known fixture's terminals.
            for a,b in [('241.3000','243.8400'),('251.4600','248.9200')]:
                self.assertTrue(any(s in paths for s in [f'M50.8000 {a} L50.8000 {b}',f'M50.8000 {b} L50.8000 {a}']))


if __name__ == '__main__':
    unittest.main()
