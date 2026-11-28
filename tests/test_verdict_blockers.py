"""Regression tests: a failing board, order or via must never come out as passed.

Each case reproduces a defect found in the generalization review of 2026-11-27 (IDs V1,
V2, V4, V6, V8, V9, F2) on synthetic data; each failed before its fix.
"""
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kicad_fusion.fab import gate
from kicad_fusion.emit import fusion_routing_return


def clause(identifier, status):
    c = gate._clause(identifier, identifier, 'hard')
    c['status'] = status
    return c


class Verdict(unittest.TestCase):
    """V1: every failed clause blocks readiness, whatever its id."""

    def test_a_failed_drc_clause_is_a_finding_even_with_nothing_else_open(self):
        clauses = [clause('F1_netlist_parity', 'pass'), clause('F3_drc', 'fail'), clause('F4_fills', 'pass')]
        findings = []
        not_verified, code, ready = gate.verdict(clauses, findings)
        self.assertEqual((code, ready), (gate.EXIT_FINDINGS, False))
        self.assertEqual([(f['clause'], f['type']) for f in findings], [('F3_drc', 'drc_violation')])

    def test_an_unmapped_failed_clause_still_blocks(self):
        findings = []
        _, code, ready = gate.verdict([clause('X9_new_check', 'fail')], findings)
        self.assertEqual((code, ready, findings[0]['type']), (gate.EXIT_FINDINGS, False, 'clause_failed'))

    def test_existing_findings_are_not_duplicated_and_a_clean_run_is_ready(self):
        findings = [{'clause': 'F3_drc', 'type': 'clearance', 'count': 2, 'detail': None}]
        gate.verdict([clause('F3_drc', 'fail')], findings)
        self.assertEqual(len(findings), 1)
        self.assertEqual(gate.verdict([clause('F3_drc', 'pass')], []), ([], gate.EXIT_OK, True))
        self.assertEqual(gate.verdict([clause('F7_drill', 'not_verified')], [])[1], gate.EXIT_NOT_VERIFIED)


EDGE = ('(gr_line (start 0 0) (end 10 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
        '(gr_line (start 10 0) (end 10 5) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')
CIRCLE = '(gr_circle (center 3 3) (end 4 3) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'


def board_file(body):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.kicad_pcb', delete=False, encoding='utf-8')
    tmp.write('(kicad_pcb (version 20241229) (generator "example") %s)' % body)
    tmp.close()
    return tmp.name


class Outline(unittest.TestCase):
    """V2: a closed cut-out does not close an open outline."""

    def test_open_lines_beside_a_circle_are_open(self):
        result = gate.outline_closure(board_file(EDGE + CIRCLE))
        self.assertFalse(result['closed'])
        self.assertEqual(result['closed_shapes'], 1)
        self.assertTrue(result['open_endpoints'])

    def test_a_circle_alone_is_a_closed_outline(self):
        self.assertTrue(gate.outline_closure(board_file(CIRCLE))['closed'])


class DrillAndZones(unittest.TestCase):
    def test_missing_drill_statistics_are_not_verified(self):  # V8
        for stats in ({}, None, {'drill_holes': 'x'}):
            self.assertIsNone(gate.classify_drill(stats)['ok'])
        self.assertTrue(gate.classify_drill({'drill_holes': []})['ok'])
        self.assertFalse(gate.classify_drill({'drill_holes': [{'plated': None}]})['ok'])

    def test_a_keepout_zone_is_not_an_unfilled_pour(self):  # V9
        keepout = '(zone (net 0) (net_name "") (layer "F.Cu") (keepout (tracks not_allowed)) (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))'
        pour = '(zone (net 1) (net_name "N") (layer "F.Cu") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))'
        self.assertEqual(gate.zone_fill_state(board_file(keepout)), {'zones': 0, 'unfilled': 0, 'ok': True})
        self.assertFalse(gate.zone_fill_state(board_file(keepout + pour))['ok'])


class RuleBaseline(unittest.TestCase):
    """V6: removed rules count as relaxations; the baseline survives failed and bad runs."""

    def test_removed_rules_and_netclasses_are_relaxations(self):
        previous = {'rules': {'min_clearance': 0.3}, 'netclasses': [{'name': 'Wide', 'track_width': 0.6}]}
        relaxed = gate.diff_rule_set(previous, {'rules': {}, 'netclasses': []})
        self.assertEqual({r['rule'] for r in relaxed}, {'min_clearance', 'netclass Wide'})
        kept = {'rules': {'min_clearance': 0.3}, 'netclasses': [{'name': 'Wide'}]}
        self.assertEqual([r['rule'] for r in gate.diff_rule_set(previous, kept)], ['Wide.track_width'])

    def test_an_unreadable_baseline_is_not_verified_never_a_first_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / gate.RULE_BASELINE).write_text('{broken', encoding='utf-8')
            rules, problem = gate._read_baseline(tmp)
            self.assertIsNone(rules)
            self.assertIn('unreadable', problem)
            r0 = gate._rule_clause(rules, {'rules': {}}, problem)
            self.assertEqual(r0['status'], 'not_verified')

    def test_an_erroring_run_manifest_does_not_erase_the_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / gate.RULE_BASELINE).write_text(json.dumps({'rules': {'min_clearance': 0.3}}), encoding='utf-8')
            (out / 'fabrication_manifest.json').write_text(json.dumps({'exit_code': 2, 'clauses': []}), encoding='utf-8')
            self.assertEqual(gate._read_baseline(out), ({'rules': {'min_clearance': 0.3}}, None))
            (out / gate.RULE_BASELINE).unlink()      # older layout: only a manifest of a run that errored
            rules, problem = gate._read_baseline(out)
            self.assertIsNone(rules)
            self.assertTrue(problem, 'an earlier run without rules is missing evidence, not a first run')


class OrderReady(unittest.TestCase):
    """V4: an open component finding blocks the order."""

    def test_component_findings_block_order_ready(self):
        import test_procurement_package as tp
        from kicad_fusion.procurement import package
        selection = {'supplier': 'S', 'sku': 'X1', 'unit_price_net': '1.00'}
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'board.kicad_pcb'
            board.write_text(tp.board_text(tp.fp('X1', value='V')), encoding='utf-8')
            common = dict(release_id='TEST-1', boards=1, manufacturer={'currency': 'EUR', 'bom_template': 'jlcpcb'}, title='T', quantity_basis='baseline',
                          selections={'X1': selection}, engineering_ready=True, open_review_groups=0)
            clean = package.build(board, Path(tmp) / 'a', **common)
            flagged = package.build(board, Path(tmp) / 'b', component_findings={'X1': ['open question']}, **common)
        self.assertTrue(clean['order_ready'])
        self.assertFalse(flagged['order_ready'])


NATIVE = ('<eagle><drawing><board><plain/><designrules/><signals><signal name="N">'
          '<via x="1" y="1" extent="{extent}" drill="0.3" diameter="0.6"/></signal></signals></board></drawing></eagle>')
KICAD = ('(kicad_pcb (version 20241229) (generator "example") (footprint "x:y" (at 0 0) '
         '(property "Reference" "X1") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "N"))))')


class ViaExtent(unittest.TestCase):
    """F2: only a via spanning the board's first to last layer is written as a through via."""

    @staticmethod
    def vias(text):
        from kicad_fusion.ir.sexpr import parse, children
        return len(children(parse(text), 'via'))

    def run_transfer(self, extent, layer_map):
        with mock.patch.object(fusion_routing_return, 'frame', return_value=(0.0, 0.0)):
            return fusion_routing_return.transfer(ET.fromstring(NATIVE.format(extent=extent)), KICAD, layer_map)

    def test_a_blind_via_is_left_over_not_written_through(self):
        four = {'F.Cu': '1', 'In1.Cu': '2', 'In2.Cu': '15', 'B.Cu': '16'}
        text, report = self.run_transfer('1-2', four)
        self.assertEqual(self.vias(text), 0)
        self.assertIn('via-extent 1-2', json.dumps(report))

    def test_the_through_extent_follows_the_boards_own_numbering(self):
        self.assertEqual(self.vias(self.run_transfer('1-16', {'F.Cu': '1', 'B.Cu': '16'})[0]), 1)
        self.assertEqual(self.vias(self.run_transfer('1-64', {'F.Cu': '1', 'B.Cu': '64'})[0]), 1)
        self.assertEqual(self.vias(self.run_transfer('1-16', {'F.Cu': '1', 'B.Cu': '64'})[0]), 0)


if __name__ == '__main__':
    unittest.main()
