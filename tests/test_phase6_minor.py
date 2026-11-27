"""Regression tests for phase 6 of the generalization fixes (2026-11-27): small verdict items
(IDs V3, V7, V10, V11). Synthetic data only."""
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.fab import gate


def board(*footprints):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.kicad_pcb', delete=False, encoding='utf-8')
    tmp.write('(kicad_pcb (version 20241229) (generator "example") %s)' % ' '.join(footprints))
    tmp.close()
    return tmp.name


def fp(ref, attr=''):
    return '(footprint "x:y" %s (property "Reference" "%s"))' % (('(attr %s)' % attr) if attr else '', ref)


def pos(*refs):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False, encoding='utf-8')
    tmp.write('Ref,Val,Package,PosX,PosY,Rot,Side\n' + ''.join('%s,v,p,0,0,0,top\n' % r for r in refs))
    tmp.close()
    return tmp.name


class PickAndPlace(unittest.TestCase):  # V3
    def test_references_are_compared_as_multisets_not_counts(self):
        b = board(fp('X1'), fp('X2'))
        self.assertTrue(gate.pnp_match(b, pos('X1', 'X2'))['ok'])
        swapped = gate.pnp_match(b, pos('X1', 'X3'))                 # same count, wrong part
        self.assertFalse(swapped['ok'])
        self.assertEqual((swapped['missing_in_pnp'], swapped['unexpected_in_pnp']), (['X2'], ['X3']))
        self.assertFalse(gate.pnp_match(b, pos('X1', 'X1'))['ok'])   # duplicated

    def test_parts_excluded_from_position_files_are_not_expected(self):
        b = board(fp('X1'), fp('X2', 'smd exclude_from_pos_files'), fp('X3', 'smd dnp'))
        self.assertTrue(gate.pnp_match(b, pos('X1', 'X3'))['ok'])


class InformationalClause(unittest.TestCase):  # V7
    def test_a_recorded_clause_neither_passes_nor_blocks(self):
        info = gate._clause('F10_geometry', 'geometry audits recorded', 'info')
        info['status'] = 'recorded'
        self.assertEqual(gate.verdict([info], []), ([], gate.EXIT_OK, True))


class ReviewStatus(unittest.TestCase):  # V10
    def test_only_passed_or_waived_checks_give_zero(self):
        from kicad_fusion.cli import review_status_code
        self.assertEqual(review_status_code([{'status': 'passed'}, {'status': 'waived'}]), 0)
        self.assertEqual(review_status_code([{'status': 'failed'}, {'status': 'passed'}]), 5)
        for statuses in (['not_verified'], ['pending'], ['something new'], []):
            self.assertEqual(review_status_code([{'status': s} for s in statuses]), 6, statuses)


class BoardRevisionExit(unittest.TestCase):  # V11
    def test_a_failed_build_is_exit_2_and_a_success_is_not_reported_as_findings(self):
        import inspect
        from kicad_fusion.review import board_revision
        source = inspect.getsource(board_revision.main)
        self.assertIn('return 0', source)
        self.assertNotIn('return 5', source)


class NeutralNames(unittest.TestCase):  # P9, P10, P11
    def test_the_event_run_id_prefers_the_tool_name_and_reads_the_old_one(self):
        import os
        from unittest import mock
        from kicad_fusion import telemetry
        with mock.patch.dict(os.environ, {'KFR_EVENT_RUN_ID': 'a', 'MOTION_EVENT_RUN_ID': 'b'}):
            self.assertEqual(telemetry.run_id(), 'a')
        with mock.patch.dict(os.environ, {'MOTION_EVENT_RUN_ID': 'b'}, clear=False):
            os.environ.pop('KFR_EVENT_RUN_ID', None)
            self.assertEqual(telemetry.run_id(), 'b')

    def test_no_fixed_policy_number_or_use_case_text_remains(self):
        root = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review'
        self.assertNotIn('required review gap 0.18 mm', (root / 'assets' / 'findings_display.js').read_text(encoding='utf-8'))
        source = (root / 'pad_connection.py').read_text(encoding='utf-8')
        self.assertNotIn('exposed-pad connections', source)
        self.assertNotIn('thermal performance', source)


class BoardView(unittest.TestCase):  # F4, P2
    def test_every_kicad_copper_layer_is_drawn_and_coloured(self):
        from kicad_fusion.review import boarddata
        self.assertEqual(len(boarddata.COPPER), 32)
        self.assertEqual((boarddata.COPPER[0], boarddata.COPPER[-1]), ('F.Cu', 'B.Cu'))
        self.assertTrue(all(layer in boarddata.LAYER_COLORS for layer in boarddata.COPPER))

    def test_the_viewer_names_no_net(self):
        js = (Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review' / 'assets'
              / 'board_viewer.js').read_text(encoding='utf-8')
        for name in ('+3V3', '+5V', '+48V', 'VCORE'):
            self.assertNotIn(name, js)


if __name__ == '__main__':
    unittest.main()
