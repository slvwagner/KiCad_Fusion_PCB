"""Synthesis preserves project constraints and refuses invalid output before writing."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kicad_fusion.emit import kicad_pcb, kicad_sch
from kicad_fusion.fab import gate


class SynthesisSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.model = dict(project='example', track_width=.25, clearance=.2,
                          via_drill=.4, via_diameter=.8, rule_profile='high_bga',
                          nets=[], footprints=[], tracks=[], vias=[],
                          outline=dict(x0=0, y0=0, x1=10, y1=10))
        self.pro = self.root / 'example.kicad_pro'

    def project(self, rules=None, classes=None):
        self.pro.write_text(json.dumps({'board': {'design_settings': {'rules': rules or {}}},
                                        'net_settings': {'classes': classes or []}}))

    def test_stricter_rules_and_other_classes_survive_successful_write(self):
        other = {'name': 'Precision', 'track_width': .5, 'clearance': .4}
        self.project({'min_hole_clearance': .7, 'min_copper_edge_clearance': .9,
                      'min_silk_clearance': .3}, [other])
        kicad_pcb.write_board(self.model, self.root)
        data = json.loads(self.pro.read_text())
        rules = data['board']['design_settings']['rules']
        self.assertEqual((rules['min_hole_clearance'], rules['min_copper_edge_clearance'],
                          rules['min_silk_clearance']), (.7, .9, .3))
        retained = next(c for c in data['net_settings']['classes'] if c['name'] == 'Precision')
        self.assertEqual({key: retained[key] for key in other}, other)

    def assert_unchanged_after_rejection(self, model):
        for name in ('example.kicad_pcb', 'board-facts.md', 'fab-notes.md'):
            (self.root / name).write_text('previous ' + name)
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        with self.assertRaises(kicad_pcb.SynthesisRuleError):
            kicad_pcb.write_board(model, self.root)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_profile_violation_does_not_overwrite_any_output(self):
        self.project()
        self.assert_unchanged_after_rejection(dict(self.model, track_width=.1))

    def test_retained_global_rule_rejects_incompatible_dimensions(self):
        self.project({'min_track_width': .4})
        self.assert_unchanged_after_rejection(self.model)

    def test_schematic_regeneration_preserves_constraints_for_board_validation(self):
        from tests.test_emit_sch import model
        self.project({'min_track_width': .4})
        before = self.pro.read_bytes()
        kicad_sch.write_project(model(project='example'), self.root)
        self.assertEqual(self.pro.read_bytes(), before)
        self.assert_unchanged_after_rejection(self.model)

    def test_retained_default_class_rejects_incompatible_dimensions(self):
        self.project(classes=[{'name': 'Default', 'track_width': .4}])
        self.assert_unchanged_after_rejection(self.model)

    def test_gate_reports_rule_violation_as_findings(self):
        self.project()
        with patch.object(gate.spec_module, 'load_spec', return_value={'project': 'example'}), \
             patch.object(gate, '_synthesize', return_value={'resolved': True, 'resolution': {}}), \
             patch.object(gate.board_module, 'build_board', return_value=dict(self.model, track_width=.1)), \
             patch.object(gate.env, 'kicad_version', return_value='test'):
            manifest, code = gate.run_gate(self.root / 'spec.yaml', self.root, cli='unused')
        self.assertEqual(code, gate.EXIT_FINDINGS)
        self.assertFalse(manifest['fabrication_ready'])
        self.assertIn('below rule profile', manifest['error'])
        self.assertEqual(json.loads((self.root / 'fabrication_manifest.json').read_text()), manifest)
        self.assertFalse((self.root / 'example.kicad_pcb').exists())
