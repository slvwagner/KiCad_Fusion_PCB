"""Failure-boundary regressions for baseline migration, outline intake and retained notes."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kicad_fusion.fab import gate
from kicad_fusion.emit import dxf_outline
from kicad_fusion.ir.eagle_compat import normalize_for_kicad, EagleCompatError
from kicad_fusion.review.schematic_revision import _merge_revision_notes


class BaselineMigration(unittest.TestCase):
    def fail_run(self, root):
        spec = root / 'input.yaml'
        spec.write_text('synthetic')
        with patch.object(gate.spec_module, 'load_spec', return_value={'project': 'fixture'}), \
             patch.object(gate, '_run_gate', side_effect=gate.GateError('engine failure')), \
             patch.object(gate.env, 'kicad_version', return_value='mock'):
            return gate.run_gate(spec, root)

    def test_first_updated_run_preserves_legacy_rules_before_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = {'rules': {'min_clearance': 0.3}}
            (root / 'fabrication_manifest.json').write_text(json.dumps({'rule_set': old}))
            self.assertEqual(self.fail_run(root)[1], 2)
            self.assertEqual(gate._read_baseline(root), (old, None))
            self.assertTrue(gate.diff_rule_set(old, {'rules': {'min_clearance': 0.2}}))

    def test_missing_or_unreadable_previous_rules_remain_unverified(self):
        for text in ('{broken', '{"exit_code": 2}', '[]'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'fabrication_manifest.json').write_text(text)
                self.fail_run(root)
                rules, problem = gate._read_baseline(root)
                self.assertIsNone(rules)
                self.assertTrue(problem)
                self.assertEqual(gate._rule_clause(rules, {}, problem)['status'], 'not_verified')

    def test_migration_failure_does_not_overwrite_legacy_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest = root / 'fabrication_manifest.json'
            manifest.write_text('{"rule_set":{"rules":{}}}')
            before = manifest.read_bytes()
            with patch.object(gate, '_preserve_rule_baseline', side_effect=gate.GateError('disk failure')):
                with self.assertRaises(gate.GateError):
                    self.fail_run(root)
            self.assertEqual(manifest.read_bytes(), before)

    def test_genuine_first_run_does_not_invent_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate._preserve_rule_baseline(tmp)
            self.assertEqual(gate._read_baseline(tmp), (None, None))


BOARD = '(kicad_pcb (gr_rect (start 0 0) (end 10 10) (layer "Edge.Cuts")))'


class EmptyOutline(unittest.TestCase):
    def test_supported_but_empty_entity_is_refused_even_beside_valid_geometry(self):
        invalid = {'type': 'LWPOLYLINE', 'codes': [('70', '0'), ('10', '0'), ('20', '0')]}
        valid = {'type': 'CIRCLE', 'codes': [('10', '2'), ('20', '2'), ('40', '1')]}
        for entities in ([invalid], [valid, invalid]):
            with self.assertRaisesRegex(ValueError, 'no outline geometry'):
                dxf_outline.apply(BOARD, 4, entities)

    def test_cli_refuses_without_creating_output_or_touching_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); board = root / 'board.kicad_pcb'; output = root / 'new.kicad_pcb'
            board.write_text(BOARD)
            with patch.object(dxf_outline, 'read_dxf', return_value=(4, [{'type': 'LWPOLYLINE', 'codes': []}])), patch('builtins.print'):
                self.assertEqual(dxf_outline.main([str(board), str(root/'drawing.dxf'), str(output)]), 2)
            self.assertFalse(output.exists())
            self.assertEqual(board.read_text(), BOARD)

    def test_degenerate_circle_and_segment_are_refused(self):
        for entity in (
            {'type': 'CIRCLE', 'codes': [('10', '0'), ('20', '0'), ('40', '0')]},
            {'type': 'LINE', 'codes': [('10', '0'), ('20', '0'), ('11', '0'), ('21', '0')]}):
            with self.assertRaises(ValueError):
                dxf_outline.apply(BOARD, 4, [entity])


class BadExtendedStack(unittest.TestCase):
    def test_unreadable_stack_cannot_leave_extended_copper_unmapped(self):
        for setup in ('(1+1*64)', 'unknown', ''):
            xml = ('<eagle><drawing><layers><layer number="1" name="Top" active="yes"/>'
                   '<layer number="304" name="Bottom" active="yes"/></layers><board><designrules>'
                   '<param name="layerSetup" value="'+setup+'"/></designrules><plain/><signals>'
                   '<signal name="N"><wire x1="0" y1="0" x2="1" y2="0" width="0.2" layer="304"/>'
                   '</signal></signals></board></drawing></eagle>').encode()
            with self.subTest(setup=setup), self.assertRaises(EagleCompatError):
                normalize_for_kicad(xml)


class PersistentProjectNotes(unittest.TestCase):
    def test_automatic_followup_keeps_project_notes_and_dispositions(self):
        recipe = {'id': 'first', 'open_notes': [{'key': 'qualification', 'title': 'Check pending', 'description': 'Needs measurement'}]}
        rows = _merge_revision_notes([], recipe, True)
        project = next(r for r in rows if r['note_key'] == 'qualification')
        project['owner'] = 'reviewer'; project['disposition'] = 'investigate'
        before = copy.deepcopy(rows)
        next_rows = _merge_revision_notes(rows, {'id': 'readback'}, False)
        self.assertEqual(next_rows, [project])
        self.assertEqual(rows, before)
        changed = _merge_revision_notes(next_rows, {'id': 'later', 'open_notes': [dict(recipe['open_notes'][0], title='Updated wording')]}, False)
        self.assertEqual(changed[0]['id'], project['id'])
        self.assertEqual(changed[0]['disposition'], 'investigate')
        self.assertEqual(changed[0]['title'], 'Updated wording')

    def test_legacy_notes_survive_and_duplicate_keys_are_refused(self):
        old = {'id': 'old-open-item', 'kind': 'schematic_revision', 'status': 'open', 'title': 'Pending check'}
        self.assertEqual(_merge_revision_notes([old], {'id': 'new'}, False), [old])
        note = {'key': 'same', 'title': 'Title', 'description': 'Description'}
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            _merge_revision_notes([], {'id': 'new', 'open_notes': [note, note]}, False)
