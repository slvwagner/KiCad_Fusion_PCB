"""Regression coverage for stack verdicts, importer aliases and source rotations."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from kicad_fusion.review import source_stack_revision as stack


class StackVerdicts(unittest.TestCase):
    def test_cli_preserves_native_and_report_findings(self):
        for details in ({'drc_exit_code': 5}, {'drc': {'violations': [{}]}},
                        {'drc': {'unconnected_items': [{}]}},
                        {'drc': {'schematic_parity': [{}]}}):
            with self.subTest(details=details), patch.object(stack, 'run', return_value={'board': details}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(stack.main(['--root', 'example', '--design', 'input.f3z']), 5)

    def test_incomplete_verification_is_not_success(self):
        board = dict(drc_exit_code=0, drc={'ok': True}, fusion='not_verified', fabrication='not_verified')
        self.assertEqual(stack.result_code({'board': board}), 6)
        board.update(fusion='verified', fabrication='verified')
        self.assertEqual(stack.result_code({'board': board}), 0)

    def test_recipe_records_operation_without_inventing_an_owner_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'example.kicad_sch').write_text('(kicad_sch)')
            (root / 'input.f3z').write_bytes(b'example')
            (root / 'review-source.json').write_text(json.dumps({'inputs': {'schematic': {}}}))
            with patch.object(stack.delivery, 'require_record', return_value=root / 'example.kicad_sch'), patch.object(stack.env, 'kicad_version', return_value='example'), patch('kicad_fusion.review.schematic_revision.build'), patch.object(stack, 'stack_board', return_value={'drc_exit_code': 0, 'drc': {'ok': True}}):
                report = stack.run(root, 'input.f3z', 'example')
            recipe = json.loads((root / 'spec/revisions/example.json').read_text())
            self.assertNotIn('decision', recipe['engineering'])
            self.assertIn('sha256', recipe['engineering']['change'])
            self.assertEqual(report['exit_code'], 6)


class ImporterAlias(unittest.TestCase):
    def run_build(self, footprint=True, excluded=False, removal=False):
        from kicad_fusion.review import board_revision
        captured = {}
        class WorkerReached(Exception):
            pass
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); project = root / 'revision/project'; project.mkdir(parents=True)
            (project / 'example.kicad_pcb').write_text('(kicad_pcb (footprint "L:P" (property "Reference" "UNK9")))')
            (project / 'example.kicad_sch').write_text('(kicad_sch)')
            (project / 'example.kicad_pro').write_text('{}')
            (root / 'revision/revision-report.json').write_text('{"outputs": {}}')
            plan = root / 'plan.json'
            plan.write_text(json.dumps(dict(placements={}, net_renames={}, removals=['UNK9'] if removal else [])))
            def native(cmd, log):
                if '--worker' in cmd:
                    captured.update(json.loads(Path(cmd[-1]).read_text()))
                    raise WorkerReached
                out = Path(cmd[cmd.index('-o') + 1])
                if cmd[cmd.index('--format') + 1] == 'kicadxml':
                    fields = '<footprint>L:P</footprint>' if footprint else ''
                    fields += '<property name="exclude_from_board"/>' if excluded else ''
                    out.write_text('<export><components><comp ref="9"><value>IC</value>' + fields + '</comp></components><nets><net name="N"><node ref="9" pin="1"/></net></nets></export>')
                else:
                    out.write_text('(export (nets (net (name "N") (node (ref "9") (pin "1")))))')
            with patch('kicad_fusion.emit.linked_import._run', side_effect=native), patch('kicad_fusion.env.kicad_cli', return_value='cli'), patch('kicad_fusion.env.kicad_python', return_value='python'), patch('kicad_fusion.env.kicad_version', return_value='example'):
                try:
                    board_revision.build(root, 'revision', plan, 'out')
                except WorkerReached:
                    pass
        return captured

    def test_retained_alias_needs_no_placement_and_gets_native_nets(self):
        for footprint in (True, False):
            with self.subTest(footprint=footprint):
                cfg = self.run_build(footprint=footprint)
                self.assertEqual(set(cfg['components']), {'UNK9'})
                self.assertEqual(cfg['terminals'], {'UNK9': {'1': 'N'}})
                self.assertEqual(cfg['additions'], {})

    def test_excluded_alias_requires_explicit_removal(self):
        with self.assertRaisesRegex(ValueError, 'absent from the schematic'):
            self.run_build(excluded=True)
        cfg = self.run_build(excluded=True, removal=True)
        self.assertEqual(cfg['components'], {})
        self.assertEqual(cfg['removals'], ['UNK9'])


class RotationPrecision(unittest.TestCase):
    def test_signed_fractional_and_repeated_pinless_rotations(self):
        from kicad_fusion.emit.legacy_sch import calibrate_transform
        lib = ET.fromstring('<library><symbols><symbol name="L"/></symbols><devicesets><deviceset name="D"><gates><gate name="G" symbol="L"/></gates></deviceset></devicesets></library>')
        sheet = ET.fromstring('<sheet><instances>' + ''.join('<instance part="X1" gate="G" rot="%s"/>' % rot for rot in ('R22.5', 'R22.5', 'MR-22.5', 'SM22.5')) + '</instances></sheet>')
        model = types.SimpleNamespace(sheets=[sheet], sch=None, deviceset_of=lambda _: (lib, lib.find('devicesets/deviceset')))
        rule, report = calibrate_transform(model, types.SimpleNamespace(pin_geometry=lambda *_: {}))
        self.assertEqual(rule, {'R22.5': (22.5, None), 'MR-22.5': (157.5, 'x'), 'SM22.5': (202.5, 'x')})
        self.assertEqual(report['unmeasured_rots']['R22.5']['instances'], 2)
