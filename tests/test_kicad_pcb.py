"""Tests for the board-side helpers: component map and design-rule transfer."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.emit.kicad_pcb import apply_design_rules, write_board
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

    def test_the_smallest_via_and_the_hole_clearance_come_from_the_source(self):
        # Left out, KiCad applies 0.5 mm and 0.25 mm and the design's own
        # 0.4 mm BGA vias fail DRC (owner's decision 2026-11-18).
        applied = apply_design_rules(self.project, self.eagle)
        rules = {p.split('"')[1]: p.split('"')[3] for p in EAGLE_BOARD.split('<param ')[1:]
                 if 'value="' in p}
        def mm(v):
            return float(v[:-3]) * 0.0254 if v.endswith('mil') else float(v.rstrip('m'))
        self.assertAlmostEqual(applied['rules']['min_via_diameter'],
                               mm(rules['msDrill']) + 2 * mm(rules['rlMinViaOuter']), places=4)
        self.assertAlmostEqual(applied['rules']['min_hole_clearance'], mm(rules['mdDrill']), places=4)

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


def _model(project='t'):
    """The smallest model ``write_board`` accepts: no copper, a closed outline."""
    return {'project': project, 'nets': ['A'], 'footprints': [], 'tracks': [],
            'vias': [], 'via_diameter': 0.8, 'via_drill': 0.4,
            'outline': {'x0': 0, 'y0': 0, 'x1': 10, 'y1': 10},
            'clearance': 0.125, 'track_width': 0.125}


class WriteBoardFabnotesTest(unittest.TestCase):
    """The writer may not invent the file the F9 clause judges.

    ``fab-notes.md`` is designer intent: it exists only when the spec named
    notes, verbatim, and it is *removed* otherwise, so a stale note from an
    earlier run can never pass for a statement nobody made.  The facts the
    emitter may state on its own go to ``board-facts.md``, which nothing gates.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_spec_notes_are_written_verbatim(self):
        write_board(_model(), self.root, fabnotes='# my notes\n')
        self.assertEqual((self.root / 'fab-notes.md').read_text(encoding='utf-8'),
                         '# my notes\n')

    def test_without_notes_a_stale_file_is_removed(self):
        stale = self.root / 'fab-notes.md'
        stale.write_text('left over from an earlier run', encoding='utf-8')
        write_board(_model(), self.root)
        self.assertFalse(stale.exists())

    def test_board_facts_is_not_the_gated_file(self):
        write_board(_model(), self.root)
        self.assertFalse((self.root / 'fab-notes.md').exists())
        facts = (self.root / 'board-facts.md').read_text(encoding='utf-8')
        self.assertIn('Decisions a human must make', facts)


if __name__ == '__main__':
    unittest.main()
