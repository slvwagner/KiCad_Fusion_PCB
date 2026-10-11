"""Tests for the board-side helpers: component map and design-rule transfer."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.emit.kicad_pcb import apply_design_rules
from kicad_fusion.ir.kicad import board_components

BOARD = '''(kicad_pcb
	(version 20260206)
	(layers
		(0 "F.Cu" signal)
		(31 "B.Cu" signal)
	)
	(footprint "RESC1005X40"
		(layer "F.Cu")
		(at 10 20 90)
		(property "Reference" "R1"
			(at 0 0 0)
		)
		(property "Value" "10k 1%"
			(at 0 0 0)
		)
		(pad "1" smd roundrect
			(at 0 0 0)
			(net "+3V3")
		)
		(pad "2" smd roundrect
			(at 2 0 0)
			(net "GND")
		)
	)
	(footprint "SOIC8"
		(layer "B.Cu")
		(at 30 40 0)
		(property "Reference" "U1"
			(at 0 0 0)
		)
		(property "Value" "OPA"
			(at 0 0 0)
		)
		(pad "1" smd roundrect
			(at 0 0 0)
			(net 0)
		)
	)
	(footprint "BOARD_HOLE"
		(layer "F.Cu")
	)
)
'''

EAGLE_BOARD = '''<?xml version="1.0"?>
<eagle version="9.7.0">
 <drawing>
  <board>
   <designrules>
    <param name="mdWireWire" value="0.125mm"/>
    <param name="msWidth" value="0.125mm"/>
    <param name="msDrill" value="0.2mm"/>
    <param name="mdDrill" value="6mil"/>
    <param name="mdCopperDimension" value="40mil"/>
    <param name="rlMinViaOuter" value="0.1mm"/>
   </designrules>
   <classes>
    <class number="0" name="default" width="0" drill="0"/>
    <class number="1" name="POWERSUPPLY3.3v" width="0.2" drill="0.3"/>
   </classes>
  </board>
 </drawing>
</eagle>
'''


class BoardComponentsTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.board = Path(self._tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def test_reads_reference_footprint_and_value(self):
        found = board_components(self.board)
        self.assertEqual(found['R1']['footprint'], 'RESC1005X40')
        self.assertEqual(found['R1']['value'], '10k 1%')
        self.assertEqual(found['U1']['footprint'], 'SOIC8')

    def test_records_only_pads_that_are_actually_on_a_named_net(self):
        found = board_components(self.board)
        self.assertEqual(found['R1']['connected_pads'], ['1', '2'])
        # Pad "1" sits on net 0, which is the unnamed net -- not a connection.
        self.assertEqual(found['U1']['connected_pads'], [])

    def test_skips_a_footprint_with_no_reference(self):
        self.assertNotIn(None, board_components(self.board))
        self.assertEqual(len(board_components(self.board)), 2)

    def test_rejects_a_file_that_is_not_a_board(self):
        other = Path(self._tmp.name) / 'x.kicad_sch'
        other.write_text('(kicad_sch)', encoding='utf-8')
        with self.assertRaises(ValueError):
            board_components(other)


class DesignRulesTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.eagle = Path(self._tmp.name) / 'b.brd'
        self.eagle.write_text(EAGLE_BOARD, encoding='utf-8')
        self.project = Path(self._tmp.name) / 'p.kicad_pro'
        self.project.write_text(json.dumps({'meta': {'filename': 'p.kicad_pro'}}), encoding='utf-8')

    def test_converts_mil_and_mm_rules(self):
        applied = apply_design_rules(self.project, self.eagle)
        self.assertEqual(applied['rules']['min_clearance'], 0.125)
        self.assertEqual(applied['rules']['min_track_width'], 0.125)
        # 6 mil and 40 mil are recorded in mils and must come out in mm.
        self.assertAlmostEqual(applied['rules']['min_hole_to_hole'], 0.1524, places=6)
        self.assertAlmostEqual(applied['rules']['min_copper_edge_clearance'], 1.016, places=6)

    def test_does_not_leak_float_noise_into_the_project_file(self):
        apply_design_rules(self.project, self.eagle)
        text = self.project.read_text(encoding='utf-8')
        self.assertNotIn('0.15239999', text)

    def test_the_first_class_is_named_Default_capitalised(self):
        # KiCad matches the class name literally; "default" is not recognised and
        # the board silently falls back to KiCad's own 0.2 mm clearance.
        apply_design_rules(self.project, self.eagle)
        classes = json.loads(self.project.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertEqual(classes[0]['name'], 'Default')
        self.assertEqual(classes[0]['clearance'], 0.125)

    def test_later_classes_keep_their_names_and_take_the_larger_value(self):
        apply_design_rules(self.project, self.eagle)
        classes = json.loads(self.project.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertEqual([c['name'] for c in classes], ['Default', 'POWERSUPPLY3.3v'])
        self.assertEqual(classes[1]['track_width'], 0.2)

    def test_rejects_a_document_with_no_board(self):
        self.eagle.write_text('<?xml version="1.0"?><eagle><drawing/></eagle>', encoding='utf-8')
        with self.assertRaises(Exception):
            apply_design_rules(self.project, self.eagle)


if __name__ == '__main__':
    unittest.main()
