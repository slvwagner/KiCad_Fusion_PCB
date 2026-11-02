"""STEP coverage, freshness and publication boundaries without a CAD install."""
import json
import contextlib
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from kicad_fusion.fab import step
from kicad_fusion.evidence import digest


class StepTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.board = self.root / 'board.kicad_pcb'
        self.board.write_text('(kicad_pcb (footprint "P" (property "Reference" "R1") (model "${KIPRJMOD}/body.step")) (footprint "P" (property "Reference" "R2")))')
        self.model = self.root / 'body.step'
        self.model.write_bytes(b'fixture model')
        self.expected = self.root / 'expected.json'
        self.expected.write_text(json.dumps(dict(component_references=['R1'], board_bounds_xy_mm=[0,0,20,10], board_cutout_probe_points_mm=[[2,3]])))

    def runner(self, command, **kwargs):
        if '--version' in command:
            return SimpleNamespace(returncode=0, stdout='test-version', stderr='')
        Path(command[command.index('-o')+1]).write_bytes(b'ISO-10303-21;')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def reader(self, path, expected):
        return dict(passed=True, board_body_checked=True, outline_bounds_checked=True,
                    open_cutouts_checked=1, component_references=['R1'], step_sha256=digest(path))

    def export(self, reader=None):
        with patch('kicad_fusion.env.kicad_cli', return_value=Path('fixture-cli')):
            return step.export(self.board, self.expected, self.root/'out', expected_version='test-version',
                               runner=self.runner, reader=reader or self.reader)

    def test_publish_bound_proof_and_explicit_missing_models(self):
        proof = self.export()
        self.assertTrue(proof['passed'])
        self.assertEqual(proof['components_without_models'], ['R2'])
        self.assertFalse(proof['manufacturing_approved'])
        self.assertEqual(proof['inputs'][str(self.model)], digest(self.model))
        self.assertEqual(proof['step_sha256'], digest(self.root/'out/assembly.step'))

    def test_relative_output_is_resolved_before_engine_changes_directory(self):
        def runner(command, **kwargs):
            if '-o' in command:
                self.assertTrue(Path(command[command.index('-o')+1]).is_absolute())
            return self.runner(command, **kwargs)
        with contextlib.chdir(self.root), patch('kicad_fusion.env.kicad_cli', return_value=Path('fixture-cli')):
            result=step.export(self.board.name,self.expected.name,'relative',
                expected_version='test-version',runner=runner,reader=self.reader)
        self.assertTrue(result['passed'])

    def test_false_or_incomplete_reader_refuses_publication(self):
        for field in ('board_body_checked', 'outline_bounds_checked', 'passed'):
            def reader(path, expected):
                result = self.reader(path, expected)
                result[field] = False
                return result
            with self.subTest(field=field), self.assertRaises(step.StepMismatch):
                self.export(reader)
            self.assertFalse((self.root/'out').exists())

    def test_model_mutation_during_export_is_not_fresh_evidence(self):
        def reader(path, expected):
            self.model.write_bytes(b'changed')
            return self.reader(path, expected)
        with self.assertRaisesRegex(ValueError, 'dependency changed'):
            self.export(reader)
        self.assertFalse((self.root/'out').exists())

    def test_expected_subset_cannot_hide_a_modelled_part(self):
        self.board.write_text(self.board.read_text().replace('(property "Reference" "R2")', '(property "Reference" "R2") (model "body.step")'))
        with self.assertRaises(step.StepMismatch): self.export()

    def test_invalid_expectations_are_not_silently_skipped(self):
        expected = json.loads(self.expected.read_text())
        for value in (None, [], [0,0,0,1], [0,0,float('nan'),1]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                step.expectations(dict(expected, board_bounds_xy_mm=value))
