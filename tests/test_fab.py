"""Tests for the fabrication gate.

Split the way the rest of the suite is: the pure half (stackup, derate, outline,
drill classification, rule-set diff, waivers, the failure-mode registry) runs in
the default tier with no KiCad; the one integration test runs the whole gate on
``boards/blink.yaml`` and is skipped unless ``KFR_KICAD_ROOT`` is set.

The board fixtures here are minimal but *valid* s-expressions: every one loads in
KiCad 10, which is what makes the outline and zone detectors worth testing against
them rather than against a hand-built tree.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import cli, evidence, io
from kicad_fusion.fab import derate, export, gate, stackup

REPO = Path(__file__).resolve().parents[1]
BLINK = REPO / 'boards' / 'blink.yaml'
REGISTRY = REPO / 'checks' / 'registry.yaml'

CLOSED_BOARD = '''(kicad_pcb (version 20260206) (generator "t")
	(general (thickness 1.6))
	(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "Edge.Cuts" user))
	(gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 10 0) (end 10 10) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 10 10) (end 0 10) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 0 10) (end 0 0) (layer "Edge.Cuts") (width 0.1))
)'''

OPEN_BOARD = '''(kicad_pcb (version 20260206) (generator "t")
	(general (thickness 1.6))
	(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "Edge.Cuts" user))
	(gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 10 0) (end 10 10) (layer "Edge.Cuts") (width 0.1))
)'''

CIRCLE_BOARD = '''(kicad_pcb (version 20260206) (generator "t")
	(general (thickness 1.6))
	(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "Edge.Cuts" user))
	(gr_circle (center 5 5) (end 8 5) (layer "Edge.Cuts") (width 0.1))
)'''

ZONED_BOARD = '''(kicad_pcb (version 20260206) (generator "t")
	(general (thickness 1.6))
	(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "Edge.Cuts" user))
	(zone (net 0) (net_name "") (layer "F.Cu")
		(filled_polygon (pts (xy 0 0) (xy 1 1))))
	(zone (net 0) (net_name "") (layer "B.Cu"))
)'''


class DerateTest(unittest.TestCase):
    """The estimates are labelled, and the arithmetic is the standard formulas."""

    def test_ampacity_is_an_estimate_and_monotonic_in_width(self):
        narrow = derate.ampacity(0.25)
        wide = derate.ampacity(1.0)
        self.assertFalse(narrow['verified'])
        self.assertGreater(wide['amps'], narrow['amps'])
        self.assertIn('IPC-2221', narrow['formula'])

    def test_internal_traces_carry_less_than_external(self):
        self.assertLess(derate.ampacity(1.0, internal=True)['amps'],
                        derate.ampacity(1.0)['amps'])

    def test_microstrip_impedance_refuses_a_degenerate_stack(self):
        self.assertIsNone(derate.microstrip_impedance(0.0, 0.4))
        self.assertIsNone(derate.microstrip_impedance(0.4, 0.0))

    def test_microstrip_impedance_is_an_estimate(self):
        result = derate.microstrip_impedance(0.4, 0.2)
        self.assertFalse(result['verified'])
        self.assertGreater(result['ohms'], 0)

    def test_copper_weight_conversion(self):
        self.assertAlmostEqual(derate.copper_thickness_mm(1.0), 0.035)
        self.assertAlmostEqual(derate.copper_thickness_mm(2.0), 0.070)


class StackupTest(unittest.TestCase):

    def test_reads_copper_layers_and_thickness(self):
        report = stackup.read_stackup(CLOSED_BOARD)
        self.assertEqual(report['copper_layers'], ['F.Cu', 'B.Cu'])
        self.assertEqual(report['layer_count'], 2)
        self.assertAlmostEqual(report['board_thickness_mm'], 1.6)
        self.assertFalse(report['verified'])

    def test_rejects_a_non_board(self):
        with self.assertRaises(stackup.StackupError):
            stackup.copper_layers('(kicad_sch)')

    def test_no_thickness_when_absent(self):
        bare = '(kicad_pcb (version 20260206))'
        self.assertIsNone(stackup.board_thickness_mm(bare))


class OutlineTest(unittest.TestCase):

    def test_a_closed_rectangle_is_closed(self):
        self.assertTrue(gate.outline_closure(CLOSED_BOARD)['closed'])

    def test_an_open_chain_is_open(self):
        report = gate.outline_closure(OPEN_BOARD)
        self.assertFalse(report['closed'])
        self.assertEqual(len(report['open_endpoints']), 2)

    def test_a_circle_is_closed_by_itself(self):
        report = gate.outline_closure(CIRCLE_BOARD)
        self.assertTrue(report['closed'])
        self.assertEqual(report['closed_shapes'], 1)


class ZoneFillTest(unittest.TestCase):

    def test_an_unfilled_zone_is_reported(self):
        report = gate.zone_fill_state(ZONED_BOARD)
        self.assertEqual(report['zones'], 2)
        self.assertEqual(report['unfilled'], 1)
        self.assertFalse(report['ok'])

    def test_a_board_with_no_zones_is_vacuously_filled(self):
        report = gate.zone_fill_state(CLOSED_BOARD)
        self.assertEqual(report['zones'], 0)
        self.assertTrue(report['ok'])


class DrillClassificationTest(unittest.TestCase):

    def test_every_hole_classified_passes(self):
        stats = {'drill_holes': [
            {'plated': True}, {'plated': False}, {'plated': True}]}
        report = gate.classify_drill(stats)
        self.assertTrue(report['ok'])
        self.assertEqual(report['plated'], 2)
        self.assertEqual(report['npth'], 1)

    def test_an_unclassified_hole_fails(self):
        stats = {'drill_holes': [{'plated': True}, {'diameter': 1.0}]}
        report = gate.classify_drill(stats)
        self.assertFalse(report['ok'])
        self.assertEqual(report['unclassified'], 1)


class PosRowCountTest(unittest.TestCase):

    def test_counts_data_rows_and_ignores_the_header(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'pos.csv'
            path.write_text(
                'Ref,Val,Package,PosX,PosY,Rot,Side\n'
                '"R1","470","R_0805",1,2,0,top\n'
                '"U1","LM7805","TO-220",3,4,90,top\n',
                encoding='utf-8')
            self.assertEqual(gate.pos_row_count(path), 2)


class ExportSetTest(unittest.TestCase):

    @staticmethod
    def _complete():
        return {kind: {'kind': kind, 'ok': True, 'files': files}
                for kind, files in {
                    'gerbers': ['m-F_Cu.gtl', 'm-B_Cu.gbl', 'm-Edge_Cuts.gm1',
                                'm-F_Mask.gts', 'm-B_Mask.gbs'],
                    'drill': ['m-PTH.drl', 'm-NPTH.drl'],
                    'pos': ['m-pos.csv'],
                    'stats': ['m-stats.json'],
                    'step': ['m.step'],
                    'ipcd356': ['m.ipcd356'],
                }.items()}

    def test_a_complete_set_passes(self):
        report = export.check_export_set(self._complete())
        self.assertTrue(report['ok'], report['missing'])

    def test_a_single_pos_extension_is_enough(self):
        report = self._complete()
        report['pos']['files'] = ['m.pos']  # the .pos spelling, no .csv
        self.assertTrue(export.check_export_set(report)['ok'])

    def test_a_missing_copper_layer_is_reported(self):
        report = self._complete()
        report['gerbers']['files'] = ['m-F_Cu.gtl', 'm-B_Cu.gbl']  # no edge cuts
        checked = export.check_export_set(report)
        self.assertFalse(checked['ok'])
        self.assertTrue(any('gerbers' in item for item in checked['missing']))

    def test_a_missing_drill_file_is_reported(self):
        report = self._complete()
        report['drill']['files'] = []
        checked = export.check_export_set(report)
        self.assertFalse(checked['ok'])
        self.assertTrue(any('drill' in item for item in checked['missing']))


def _drc_doc(by_type=(), unconnected=0):
    """A DRC JSON document, in the shape kicad-cli writes: one violation OBJECT
    per finding (``count`` objects of a type), each carrying its item list."""
    return json.dumps({
        'kicad_version': '10.0.6',
        'source': 't.kicad_pcb',
        'violations': [{'severity': 'error', 'type': kind, 'description': 'd',
                        'items': [{'description': 'item 0',
                                   'pos': {'x': 0, 'y': 0}}]}
                       for kind, count in by_type for _ in range(count)],
        'unconnected_items': [{'description': f'u{index}'}
                              for index in range(unconnected)],
    })


class DrcReportCapsTest(unittest.TestCase):
    """A list at exactly KiCad's truncation cap is a lower bound, not a count.

    The cap is measured behaviour (docs/findings.md): five violation types on one
    real board all reported exactly 199 items while the board held 396 offending
    segments, and unconnected lists sat at exactly 499 across different boards.
    Pass/fail must not move -- a capped non-empty list is still non-empty -- but
    the number must carry its unreliability.
    """

    def test_a_clean_report_is_reliable(self):
        drc = gate.parse_drc_report(_drc_doc())
        self.assertTrue(drc['ok'])
        self.assertTrue(drc['counts_reliable'])
        self.assertEqual(drc['types_at_cap'], [])
        self.assertFalse(drc['unconnected_at_cap'])

    def test_199_items_of_one_type_is_the_cap(self):
        drc = gate.parse_drc_report(_drc_doc(by_type=[('track_width', 199)]))
        self.assertFalse(drc['ok'])
        self.assertEqual(drc['count'], 199)
        self.assertEqual(drc['types_at_cap'], ['track_width'])
        self.assertFalse(drc['counts_reliable'])

    def test_198_and_200_items_are_not_the_cap(self):
        for count in (198, 200):
            drc = gate.parse_drc_report(_drc_doc(by_type=[('track_width', count)]))
            self.assertTrue(drc['counts_reliable'], count)
            self.assertEqual(drc['count'], count)

    def test_clearance_has_the_extended_cap(self):
        """Source-pinned: only DRCE_CLEARANCE and unconnected get 499, not 199."""
        drc = gate.parse_drc_report(_drc_doc(by_type=[('clearance', 199)]))
        self.assertTrue(drc['counts_reliable'])
        drc = gate.parse_drc_report(_drc_doc(by_type=[('clearance', 499)]))
        self.assertEqual(drc['types_at_cap'], ['clearance'])
        self.assertFalse(drc['counts_reliable'])

    def test_only_the_capped_type_is_named(self):
        drc = gate.parse_drc_report(_drc_doc(by_type=[('track_width', 199),
                                                      ('clearance', 12)]))
        self.assertEqual(drc['types_at_cap'], ['track_width'])

    def test_the_cap_counts_objects_not_items(self):
        """199 objects of two items each flatten to 398 -- and are still the cap.

        Measured on a real board: three types reported exactly 199 violation
        objects while the flattened list held 598 items.  Counting items sails
        past the trap.
        """
        doc = json.loads(_drc_doc(by_type=[('solder_mask_bridge', 199)]))
        for violation in doc['violations']:
            violation['items'] = violation['items'] + [
                dict(item) for item in violation['items']]
        drc = gate.parse_drc_report(json.dumps(doc))
        self.assertEqual(drc['count'], 398)
        self.assertEqual(drc['types_at_cap'], ['solder_mask_bridge'])
        self.assertFalse(drc['counts_reliable'])

    def test_499_unconnected_is_the_cap_and_still_fails(self):
        drc = gate.parse_drc_report(_drc_doc(unconnected=499))
        self.assertFalse(drc['ok'])
        self.assertTrue(drc['unconnected_at_cap'])
        self.assertFalse(drc['counts_reliable'])

    def test_498_unconnected_is_not_the_cap(self):
        drc = gate.parse_drc_report(_drc_doc(unconnected=498))
        self.assertFalse(drc['ok'])
        self.assertFalse(drc['unconnected_at_cap'])
        self.assertTrue(drc['counts_reliable'])

    def test_run_drc_asks_for_every_track_error(self):
        """Without --all-track-errors each type's list stops at 199 items."""
        completed = mock.Mock(returncode=0, stdout='', stderr='')
        with mock.patch.object(gate.env, 'kicad_cli', return_value='kicad-cli'), \
                mock.patch.object(gate.subprocess, 'run',
                                  return_value=completed) as run:
            gate.run_drc('b.kicad_pcb', 'out.json')
        command = run.call_args[0][0]
        self.assertIn('--all-track-errors', command)
        self.assertIn('--severity-all', command)
        self.assertEqual(command[-1], 'b.kicad_pcb')


class RuleSetTest(unittest.TestCase):
    """The doctrine clause: a relaxation is caught, a tightening is not."""

    def test_extracts_rules_netclasses_and_custom_rules_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = {'board': {'design_settings': {
                'rules': {'min_clearance': 0.2, 'min_track_width': 0.25},
                'drc': {'severities': {'clearance': 'error'}}}},
                'net_settings': {'classes': [
                    {'name': 'Default', 'clearance': 0.2, 'track_width': 0.25}]}}
            (root / 'p.kicad_pro').write_text(json.dumps(project), encoding='utf-8')
            (root / 'p.kicad_dru').write_text('(version 1)', encoding='utf-8')
            rules = gate.extract_rule_set(root, 'p')
            self.assertEqual(rules['rules']['min_clearance'], 0.2)
            self.assertEqual(rules['netclasses'][0]['track_width'], 0.25)
            self.assertEqual(rules['drc_severities']['clearance'], 'error')
            self.assertIsNotNone(rules['custom_rules_sha256'])

    def test_a_decreased_clearance_is_a_relaxation(self):
        relaxed = gate.diff_rule_set({'rules': {'min_clearance': 0.2}},
                                     {'rules': {'min_clearance': 0.15}})
        self.assertEqual([r['rule'] for r in relaxed], ['min_clearance'])

    def test_a_tightened_clearance_is_not_a_relaxation(self):
        relaxed = gate.diff_rule_set({'rules': {'min_clearance': 0.2}},
                                     {'rules': {'min_clearance': 0.3}})
        self.assertEqual(relaxed, [])

    def test_a_netclass_width_decrease_is_a_relaxation(self):
        before = {'netclasses': [{'name': 'Default', 'track_width': 0.3}]}
        after = {'netclasses': [{'name': 'Default', 'track_width': 0.2}]}
        relaxed = gate.diff_rule_set(before, after)
        self.assertEqual([r['rule'] for r in relaxed], ['Default.track_width'])

    def test_a_severity_downgrade_is_a_relaxation(self):
        before = {'drc_severities': {'clearance': 'error'}}
        after = {'drc_severities': {'clearance': 'warning'}}
        relaxed = gate.diff_rule_set(before, after)
        self.assertEqual([r['rule'] for r in relaxed], ['drc_severity.clearance'])

    def test_a_custom_rules_change_is_reported(self):
        before = {'custom_rules_sha256': 'a' * 64}
        after = {'custom_rules_sha256': 'b' * 64}
        relaxed = gate.diff_rule_set(before, after)
        self.assertEqual([r['rule'] for r in relaxed], ['custom_rules'])


class WaiverTest(unittest.TestCase):

    def _write(self, folder, text):
        path = Path(folder) / 'waivers.yaml'
        path.write_text(text, encoding='utf-8')
        return path

    def test_a_valid_waiver_loads(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._write(folder, (
                'waivers:\n'
                '  - clause: N2_ampacity\n'
                '    reason: "traces are 2x IPC-2221 for the load"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n'))
            waivers = gate.load_waivers(path)
            self.assertEqual(waivers[0]['clause'], 'N2_ampacity')
            self.assertEqual(waivers[0]['authorized_by'], 'Florian Wagner')

    def test_a_waiver_on_a_hard_clause_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._write(folder, (
                'waivers:\n'
                '  - clause: F3_drc\n'
                '    reason: "x"\n'
                '    authorized_by: "y"\n'
                '    date: "2026-10-12"\n'))
            with self.assertRaises(gate.GateError):
                gate.load_waivers(path)

    def test_a_waiver_missing_a_field_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._write(folder, (
                'waivers:\n'
                '  - clause: N2_ampacity\n'
                '    reason: "x"\n'
                '    authorized_by: "y"\n'))
            with self.assertRaises(gate.GateError):
                gate.load_waivers(path)

    def test_no_waivers_file_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(gate.load_waivers(Path(folder) / 'absent.yaml'), [])

    def test_apply_moves_only_a_not_verified_estimate(self):
        clauses = [
            {'id': 'N2_ampacity', 'status': 'not_verified', 'waiver': None},
            {'id': 'F3_drc', 'status': 'fail', 'waiver': None},
        ]
        changed = gate.apply_waivers(clauses, [
            {'clause': 'N2_ampacity', 'reason': 'r', 'authorized_by': 'a', 'date': 'd'}])
        self.assertEqual(changed, ['N2_ampacity'])
        self.assertEqual(clauses[0]['status'], 'waived')
        self.assertEqual(clauses[1]['status'], 'fail')


class RegistryTest(unittest.TestCase):
    """The registry is data, but its integrity is a test, not a convention."""

    def test_every_entry_names_a_runnable_detector(self):
        entries = gate.load_registry(REGISTRY)
        self.assertGreater(len(entries), 20)
        self.assertEqual(gate.validate_registry(entries), [])

    def test_an_entry_without_a_detector_is_a_problem(self):
        problems = gate.validate_registry([
            {'id': 'x', 'description': 'd', 'match': 'm', 'clause': 'F2_erc'}])
        self.assertEqual(len(problems), 1)
        self.assertIn('detector', problems[0]['problem'])

    def test_an_unknown_detector_is_a_problem(self):
        problems = gate.validate_registry([
            {'id': 'x', 'description': 'd', 'detector': 'nope', 'match': 'm',
             'clause': 'F2_erc'}])
        self.assertEqual(len(problems), 1)
        self.assertIn('unknown detector', problems[0]['problem'])


class GateCliTest(unittest.TestCase):
    """The gate's tooling path, reachable without KiCad."""

    SPEC = '''project: t
components:
  - ref: R1
    value: 470R
    symbol: Device:R
nets:
  - name: A
    terminals: [R1.1]
'''

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.spec = self.root / 'board.yaml'
        self.spec.write_text(self.SPEC, encoding='utf-8')

    def test_exit_2_when_the_spec_is_missing(self):
        with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['gate', 'fab', str(self.root / 'nope.yaml')]),
                             cli.EXIT_TOOLING)

    def test_exit_2_when_kicad_is_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
                self.assertEqual(cli.main(['gate', 'fab', str(self.spec)]),
                                 cli.EXIT_TOOLING)

    def test_exit_2_when_the_registry_is_invalid(self):
        with tempfile.TemporaryDirectory() as folder:
            bad_registry = Path(folder) / 'registry.yaml'
            bad_registry.write_text(
                'failure_modes:\n  - id: x\n    description: d\n    detector: nope\n'
                '    match: m\n    clause: F2_erc\n', encoding='utf-8')
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
                    self.assertEqual(
                        cli.main(['gate', 'fab', str(self.spec),
                                  '--registry', str(bad_registry)]),
                        cli.EXIT_TOOLING)


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        from kicad_fusion import env
        env.kicad_root()
    except Exception:
        return False
    return BLINK.is_file()


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the gate on blink')
class GateOnBlinkTest(unittest.TestCase):
    """``kfr gate fab`` end to end, on the slice that now has both halves.

    Every clause is checked for real: the schematic half passes, and so does the
    board half -- the gate builds a board, routes it and runs KiCad's DRC on it.
    What holds ``fabrication_ready`` false is the missing rule profile and five
    estimate clauses. The gate must exit ``6`` -- not 0, not 5 -- and report no
    finding, because nothing here is actually wrong.
    """

    def test_the_board_clauses_pass_on_a_board_the_gate_built(self):
        """The board half is checked, not assumed: DRC really does come back clean."""
        with tempfile.TemporaryDirectory() as folder:
            outdir = Path(folder) / 'blink'
            code = cli.main(['gate', 'fab', str(BLINK), '--outdir', str(outdir),
                             '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_NOT_VERIFIED)

            manifest = json.loads(
                (outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            self.assertFalse(manifest['fabrication_ready'])
            by_id = {c['id']: c for c in manifest['clauses']}
            self.assertEqual(by_id['F1_netlist_parity']['status'], 'pass')
            self.assertEqual(by_id['F2_erc']['status'], 'pass')
            for identifier in ('F3_drc', 'F4_fills', 'F5_exports', 'F6_outline',
                               'F7_drill', 'F8_pnp', 'F9_fabnotes',
                               'F11_board_thickness', 'R0_rule_set'):
                self.assertEqual(by_id[identifier]['status'], 'pass', identifier)
            self.assertEqual(by_id['F10_geometry']['status'], 'recorded')
            self.assertEqual(by_id['F10_geometry']['kind'], 'info')
            self.assertEqual(by_id['R1_rule_source']['status'], 'not_verified')
            self.assertEqual(by_id['N1_impedance']['status'], 'not_verified')
            self.assertEqual(manifest['findings'], [])

            # F11 passes because the spec states the thickness and the board the
            # gate wrote carries it -- not because a default happened to match.
            self.assertEqual(by_id['F11_board_thickness']['detail']['origin'], 'spec')
            self.assertEqual(by_id['F11_board_thickness']['detail']['spec_mm'], 1.6)
            self.assertEqual(manifest['stackup']['board_thickness_origin']['status'],
                             'stated')

            # F9 passes because the designer's notes travel with the board --
            # bytes equal to the file the spec named, not a note the pipeline
            # wrote for itself.
            self.assertTrue(by_id['F9_fabnotes']['detail']['matches_spec'])
            notes = (outdir / 'fab-notes.md').read_text(encoding='utf-8')
            self.assertEqual(notes, (REPO / 'boards' / 'blink-fab-notes.md')
                             .read_text(encoding='utf-8'))
            self.assertFalse((outdir / 'fab-notes.md').read_bytes() ==
                             (outdir / 'board-facts.md').read_bytes())

            # What holds the gate open is the estimates, not a missing board.
            self.assertEqual(sorted(manifest['not_verified']),
                             ['N1_impedance', 'N2_ampacity', 'N3_thermal',
                              'N4_assembly_dfm', 'N5_mechanical_fit', 'R1_rule_source'])

            # The board the clauses were checked against is really there, and bound.
            self.assertTrue((outdir / 'blink.kicad_pcb').is_file())
            for name, digest in manifest['bindings'].items():
                self.assertEqual(
                    evidence.digest(outdir / name), digest,
                    f'bound input {name} moved after the gate ran')

    def test_estimate_waivers_require_a_named_profile_before_release(self):
        """Estimate waivers cannot replace a named rule profile; both are required."""
        with tempfile.TemporaryDirectory() as folder:
            outdir = Path(folder) / 'blink'
            waivers = Path(folder) / 'waivers.yaml'
            waivers.write_text(
                'waivers:\n'
                '  - clause: N1_impedance\n'
                '    reason: "uncontrolled impedance accepted for a toy board"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n'
                '  - clause: N2_ampacity\n'
                '    reason: "traces oversized for the load"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n'
                '  - clause: N3_thermal\n'
                '    reason: "no power dissipation to speak of"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n'
                '  - clause: N4_assembly_dfm\n'
                '    reason: "hand assembled"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n'
                '  - clause: N5_mechanical_fit\n'
                '    reason: "no enclosure"\n'
                '    authorized_by: "Florian Wagner"\n'
                '    date: "2026-10-12"\n', encoding='utf-8')
            code = cli.main(['gate', 'fab', str(BLINK), '--outdir', str(outdir),
                             '--waivers', str(waivers), '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_NOT_VERIFIED)
            unqualified = json.loads((outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            self.assertFalse(unqualified['fabrication_ready'])
            self.assertEqual(unqualified['not_verified'], ['R1_rule_source'])
            # A separate synthetic input supplies the missing decision. The
            # original spec, project rules and hard-clause definitions stay intact.
            chosen = Path(folder) / 'chosen.yaml'
            chosen.write_text(BLINK.read_text(encoding='utf-8') + '\nrule_profile: high_bga\n', encoding='utf-8')
            for name in ('mpn-map.yaml', 'blink-fab-notes.md'):
                (Path(folder) / name).write_bytes((BLINK.parent / name).read_bytes())
            outdir = Path(folder) / 'chosen'
            code = cli.main(['gate', 'fab', str(chosen), '--outdir', str(outdir),
                             '--waivers', str(waivers), '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_OK)
            manifest = json.loads(
                (outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            self.assertTrue(manifest['fabrication_ready'])
            by_id = {c['id']: c for c in manifest['clauses']}
            self.assertEqual(by_id['N1_impedance']['status'], 'waived')
            self.assertEqual(by_id['N5_mechanical_fit']['status'], 'waived')
            # Passed on merit, not bought with a waiver.
            self.assertEqual(by_id['F3_drc']['status'], 'pass')
            self.assertEqual(manifest['findings'], [])


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the gate')
class GateWithNoBoardTest(unittest.TestCase):
    """No clause may pass quietly when there is nothing to check it against.

    A spec that does not resolve has no board, so the board clauses must come back
    ``not_verified`` with a reason -- never ``pass`` -- and the run is exit 5, because
    the unresolved spec is itself a finding.  This is the guard the blink test used to
    carry back when the board half did not exist; it is kept, pointed at a spec where
    "no board" is still true.
    """

    def test_a_spec_that_builds_no_board_marks_the_board_clauses_not_verified(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'bad.yaml'
            bad.write_text('project: bad\ncomponents:\n  - ref: U9\n    value: x\n'
                           '    mpn: NOSUCHPART\nnets:\n  - name: A\n'
                           '    terminals: [U9.1]\n', encoding='utf-8')
            outdir = Path(folder) / 'out'
            code = cli.main(['gate', 'fab', str(bad), '--outdir', str(outdir),
                             '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_FINDINGS)

            manifest = json.loads(
                (outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            self.assertFalse(manifest['fabrication_ready'])
            by_id = {c['id']: c for c in manifest['clauses']}
            for identifier in ('F3_drc', 'F4_fills', 'F5_exports', 'F6_outline',
                               'F7_drill', 'F8_pnp', 'F9_fabnotes', 'F10_geometry'):
                self.assertEqual(by_id[identifier]['status'], 'not_verified', identifier)
                self.assertTrue(by_id[identifier]['reason'], identifier)
            self.assertFalse((outdir / 'bad.kicad_pcb').exists(),
                             'a spec that did not resolve must not produce a board')


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the gate on blink')
class GateWithoutFabnotesTest(unittest.TestCase):
    """F9 fails when the spec names no notes -- the clause can fail now.

    The old defect: the writer produced the file the clause then checked, so
    the clause could never fail.  The repaired clause asks for designer intent,
    so a spec that states none must be a finding, exit 5 -- not a quiet pass.
    """

    def test_f9_fails_on_a_spec_with_no_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            # blink minus its fabnotes key, with the map it resolves against.
            text = (REPO / 'boards' / 'blink.yaml').read_text(encoding='utf-8')
            text = '\n'.join(line for line in text.splitlines()
                             if not line.startswith('fabnotes:'))
            spec = root / 'bare.yaml'
            spec.write_text(text + '\n', encoding='utf-8')
            (root / 'mpn-map.yaml').write_text(
                (REPO / 'boards' / 'mpn-map.yaml').read_text(encoding='utf-8'),
                encoding='utf-8')

            outdir = root / 'out'
            code = cli.main(['gate', 'fab', str(spec), '--outdir', str(outdir),
                             '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_FINDINGS)

            manifest = json.loads(
                (outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            by_id = {c['id']: c for c in manifest['clauses']}
            self.assertEqual(by_id['F9_fabnotes']['status'], 'fail')
            self.assertIn('no fab notes', by_id['F9_fabnotes']['detail']['reason'])
            self.assertIn({'clause': 'F9_fabnotes', 'type': 'fabnotes_missing',
                           'count': 1, 'detail': by_id['F9_fabnotes']['detail']},
                          manifest['findings'])
            # The writer must not have left anything for the clause to find.
            self.assertFalse((outdir / 'fab-notes.md').exists())


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the gate on blink')
class GateWithoutThicknessTest(unittest.TestCase):
    """A spec that states no board thickness still builds -- and is not a pass.

    The board is written with the engine default, because the engine would apply
    it to a silent file anyway; what must not happen is that default being read as
    a decision. With every estimate waived, F11 and the unnamed rule profile
    remain open. The run is exit 6; neither hard clause can be waived.
    """

    def _spec_without_thickness(self, root):
        text = (REPO / 'boards' / 'blink.yaml').read_text(encoding='utf-8')
        self.assertIn('\nboard_thickness_mm: 1.6\n', text)
        spec = root / 'silent.yaml'
        spec.write_text('\n'.join(line for line in text.splitlines()
                                  if not line.startswith('board_thickness_mm:')) + '\n',
                        encoding='utf-8')
        for name in ('mpn-map.yaml', 'blink-fab-notes.md'):
            (root / name).write_text((REPO / 'boards' / name).read_text(encoding='utf-8'),
                                     encoding='utf-8')
        return spec

    def test_the_gate_reports_not_verified_and_nothing_else_is_wrong(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spec = self._spec_without_thickness(root)
            waivers = root / 'waivers.yaml'
            waivers.write_text('waivers:\n' + ''.join(
                f'  - clause: {clause}\n    reason: "accepted for a toy board"\n'
                f'    authorized_by: "a named person"\n    date: "2026-01-02"\n'
                for clause in ('N1_impedance', 'N2_ampacity', 'N3_thermal',
                               'N4_assembly_dfm', 'N5_mechanical_fit')), encoding='utf-8')
            outdir = root / 'out'
            code = cli.main(['gate', 'fab', str(spec), '--outdir', str(outdir),
                             '--waivers', str(waivers), '--registry', str(REGISTRY)])
            self.assertEqual(code, cli.EXIT_NOT_VERIFIED)

            manifest = json.loads(
                (outdir / 'fabrication_manifest.json').read_text(encoding='utf-8'))
            self.assertFalse(manifest['fabrication_ready'])
            self.assertEqual(manifest['findings'], [])
            self.assertEqual(manifest['not_verified'], ['F11_board_thickness', 'R1_rule_source'])
            clause = {c['id']: c for c in manifest['clauses']}['F11_board_thickness']
            self.assertEqual(clause['status'], 'not_verified')
            self.assertIn('nobody decided', clause['reason'])
            self.assertEqual(clause['detail']['origin'], 'engine_default')
            self.assertEqual(manifest['stackup']['board_thickness_origin']['status'],
                             'not_verified')

            # The board exists, carries the engine default, and says whose it is.
            self.assertEqual(stackup.board_thickness_mm(outdir / 'blink.kicad_pcb'), 1.6)
            facts = (outdir / 'board-facts.md').read_text(encoding='utf-8')
            self.assertIn('not stated by the spec: engine default', facts)
            self.assertIn('not_verified', facts)

    def test_routing_alone_is_not_a_pass_either(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            spec = self._spec_without_thickness(root)
            with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
                code = cli.main(['route', str(spec), '--outdir', str(root / 'out')])
            self.assertEqual(code, cli.EXIT_NOT_VERIFIED)
            with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
                stated = cli.main(['route', str(BLINK), '--outdir', str(root / 'stated')])
            self.assertEqual(stated, cli.EXIT_OK)


if __name__ == '__main__':
    unittest.main()
