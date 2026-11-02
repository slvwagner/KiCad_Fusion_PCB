"""Complete saved-project capture/return and path repair, with negative controls."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from kicad_fusion.cli import main
from kicad_fusion.review import kicad_package, project_links
from kicad_fusion.roundtrip import intake, readback
from tests.test_roundtrip_readback import BOARD, NATIVE, POLICY


SCH = '''(kicad_sch (uuid "root")
 (symbol (uuid "s1") (property "Reference" "R1") (property "Value" "100k"))
 (symbol (uuid "s2") (property "Reference" "R2") (property "Value" "100k")))'''
NATIVE_SCH = '<eagle><drawing><schematic><parts><part name="R1" value="100k"/><part name="R2" value="100k"/></parts></schematic></drawing></eagle>'


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        (self.project / 'design.kicad_pcb').write_text(BOARD)
        (self.project / 'design.kicad_sch').write_text(SCH)
        (self.project / 'design.kicad_pro').write_text('{}')
        self.archive = self.root / 'baseline.zip'
        kicad_package.build(self.root, self.project, out_zip='baseline.zip', doc_path='baseline.json')
        self.saved = self.root / 'saved'
        with zipfile.ZipFile(self.archive) as z:
            z.extractall(self.saved)
        self.saved /= 'design'
        self.source = self.root / 'source.f3z'
        with zipfile.ZipFile(self.source, 'w') as z:
            z.writestr('board.fbrd', NATIVE)
            z.writestr('sheet.fsch', NATIVE_SCH)
            z.writestr('mechanical.f3d', b'mechanical-cache')
        self.policy = self.root / 'policy.json'
        self.policy.write_text(json.dumps(POLICY))

    def edit(self, text):
        (self.saved / 'design.kicad_pcb').write_text(text)

    def capture(self):
        output = self.root / 'intake'
        intake.capture(self.archive, self.saved, output, source=self.source)
        return output

    def test_real_capture_prepare_preserves_source_and_unrelated_members(self):
        original = self.source.read_bytes()
        self.edit(BOARD.replace('width 0.2', 'width 0.4'))
        captured = self.capture()
        result, code = intake.prepare(captured, self.source, POLICY, self.root / 'candidate')
        self.assertEqual(code, 6)
        self.assertFalse(result['fabrication_ready'])
        self.assertEqual(self.source.read_bytes(), original)
        with zipfile.ZipFile(self.root / 'candidate/candidate.f3z') as z:
            self.assertEqual(z.read('mechanical.f3d'), b'mechanical-cache')
            board = ET.fromstring(z.read('board.fbrd'))
            self.assertEqual(board.find('drawing/board/signals/signal/wire').get('width'), '0.4')
        self.assertEqual(intake.verify_intake(captured)[1]['findings'][0]['kind'], 'board_segment')

    def test_unknown_edit_blocks_entire_candidate(self):
        self.edit(BOARD.replace('width 0.2', 'width 0.4').replace('end 120 110', 'end 121 110'))
        result, code = intake.prepare(self.capture(), self.source, POLICY, self.root / 'blocked')
        self.assertEqual(code, 5)
        self.assertTrue(result['plan']['unsupported'])
        self.assertFalse((self.root / 'blocked/candidate.f3z').exists())

    def test_projection_only_retains_native_bytes(self):
        self.edit(BOARD.replace('"t1"', '"t2"'))
        result, code = intake.prepare(self.capture(), self.source, POLICY, self.root / 'projection')
        self.assertEqual(code, 6)
        self.assertFalse(result['physical_changes'])
        self.assertEqual((self.root / 'projection/candidate.f3z').read_bytes(), self.source.read_bytes())

    def test_changed_source_or_intake_refused(self):
        captured = self.capture()
        original = self.source.read_bytes()
        self.source.write_bytes(original + b'changed')
        with self.assertRaisesRegex(ValueError, 'baseline'):
            intake.prepare(captured, self.source, POLICY, self.root / 'out')
        self.source.write_bytes(original)
        (captured / 'saved/design.kicad_pcb').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'input changed'):
            intake.verify_intake(captured)

    def test_cli_findings_and_unverified_never_become_zero(self):
        self.edit(BOARD.replace('width 0.2', 'width 0.4'))
        captured = self.root / 'intake'
        self.assertEqual(main(['exchange', 'capture', '--archive', str(self.archive),
            '--workspace', str(self.saved), '--source', str(self.source), '--out', str(captured)]), 5)
        self.assertEqual(main(['exchange', 'prepare', '--intake', str(captured),
            '--source', str(self.source), '--policy', str(self.policy), '--out', str(self.root / 'out')]), 6)

    def test_numeric_nets_have_same_semantics_as_inline_names(self):
        coded = BOARD.replace('(layers (0', '(net 1 "GND") (layers (0').replace('(net "GND")', '(net 1)')
        self.assertEqual(readback.compare_board(BOARD, coded, 'board'), [])
        self.assertTrue(readback.compare_board(coded, coded.replace('"GND"', '"OTHER"'), 'board'))

    def test_unknown_settings_and_duplicate_schematic_ids_are_visible(self):
        self.assertTrue(readback.project_changes({}, {'board': {'design_settings': {'min_clearance': 0.2}}}))
        with self.assertRaisesRegex(ValueError, 'Duplicate schematic'):
            readback.compare_schematic(SCH, SCH.replace('"s2"', '"s1"'), 's')

    def test_unmapped_field_on_new_copper_blocks_candidate(self):
        extra = '(segment (start 100 100) (end 105 100) (width 0.2) (layer "F.Cu") (net "GND") (uuid "extra") (locked yes))'
        self.edit(BOARD[:-1] + extra + ')')
        result, code = intake.prepare(self.capture(), self.source, POLICY, self.root / 'blocked')
        self.assertEqual(code, 5)
        self.assertIn('unmapped', result['plan']['unsupported'][0]['reason'])

    def test_bad_archive_uses_tooling_exit(self):
        self.archive.write_bytes(b'not a zip')
        self.assertEqual(main(['exchange', 'scan', '--archive', str(self.archive),
            '--workspace', str(self.saved), '--out', str(self.root/'report.json')]), 2)


class ProjectLinksTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'root.kicad_sch').write_text('(kicad_sch (uuid "root") (sheet (uuid "sheet") (property "Sheetfile" "child.kicad_sch")))')
        (self.root / 'child.kicad_sch').write_text('(kicad_sch (uuid "child") (symbol (uuid "symbol") (property "Reference" "R1")))')
        self.board = self.root / 'board.kicad_pcb'
        self.text = '(kicad_pcb\r\n (footprint "P(with parens)" (uuid "fp") (at 2 3) (property "Reference" "R1") (path "/root/sheet/symbol"))\r\n)'
        self.board.write_bytes(self.text.encode())
        self.netlist = self.root / 'engine.xml'
        self.netlist.write_text('<export><components><comp ref="R1"><sheetpath tstamps="/sheet/"/><tstamps>symbol</tstamps></comp></components></export>')

    def test_wrong_root_or_sheet_prefix_no_longer_passes_suffix_audit(self):
        self.assertFalse(kicad_package.identity_audit(self.board, self.root)['live_update_paths'])
        self.board.write_text(self.text.replace('/root/sheet/symbol', '/other/symbol'))
        self.assertFalse(project_links.audit(self.board, self.root)['live_update_paths'])

    def test_repair_preserves_all_other_bytes_and_does_not_claim_gui_update(self):
        result = project_links.repair(self.board, self.netlist, self.root, self.root / 'repaired.kicad_pcb')
        self.assertTrue(result['live_update_paths'])
        self.assertFalse(result['native_update_verified'])
        self.assertEqual((self.root / 'repaired.kicad_pcb').read_bytes(), self.text.replace('/root/sheet/symbol', '/sheet/symbol').encode())
        self.assertEqual(self.board.read_bytes(), self.text.encode())

    def test_mismatched_engine_paths_refused_before_writing(self):
        self.netlist.write_text(self.netlist.read_text().replace('/sheet/', '/wrong/'))
        with self.assertRaisesRegex(ValueError, 'hierarchy'):
            project_links.repair(self.board, self.netlist, self.root, self.root / 'out.kicad_pcb')
        self.assertFalse((self.root / 'out.kicad_pcb').exists())

    def test_repeated_child_instances_have_distinct_paths(self):
        path = self.root / 'root.kicad_sch'
        text = path.read_text()
        path.write_text(text[:-1] + '(sheet (uuid "second") (property "Sheetfile" "child.kicad_sch")))')
        self.assertEqual(project_links.schematic_paths(self.root), {'/sheet/symbol', '/second/symbol'})

    def test_package_builder_recognizes_hierarchical_root(self):
        self.board.write_text(self.text.replace('/root/sheet/symbol', '/sheet/symbol'))
        (self.root / 'board.kicad_pro').write_text('{}')
        _, result = kicad_package.build(self.root, self.root, out_zip='portable.zip', doc_path='portable.json')
        self.assertTrue(result['live_update_paths'])
        with zipfile.ZipFile(self.root / 'portable.zip') as z:
            self.assertEqual(json.loads(z.read('board/project-manifest.json'))['schematic'], 'root.kicad_sch')
