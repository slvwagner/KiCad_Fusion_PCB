"""Length matching: where meanders may go, the gate that judges them, and the run around both."""

import contextlib
import math
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, tuning

# A+ runs 20 mm then a 3 mm leg; A- is coupled beside its first 12 mm (0.45 pitch), then leaves.
P1 = '(segment (start 0 0) (end 20 0) (width 0.2) (layer "F.Cu") (net "A+") (uuid "p1"))'
BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  %s
  (segment (start 20 0) (end 20 3) (width 0.2) (layer "F.Cu") (net "A+") (uuid "p2"))
  (segment (start 0 0.45) (end 12 0.45) (width 0.2) (layer "F.Cu") (net "A-") (uuid "n1"))
  (segment (start 12 0.45) (end 12 9) (width 0.2) (layer "F.Cu") (net "A-") (uuid "n2"))
  (segment (start 30 30) (end 40 30) (width 0.2) (layer "F.Cu") (net "OTHER") (uuid "o1"))
  (via (at 40 30) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "OTHER") (uuid "v1"))
)''' % P1


def bumped(depth):
    """The board with a bump of ``depth`` in A+'s uncoupled run: 2 * depth longer, same ends."""
    points = [(0, 0), (14, 0), (14, -depth), (17, -depth), (17, 0), (20, 0)]
    segments = '\n  '.join(
        '(segment (start %s %s) (end %s %s) (width 0.2) (layer "F.Cu") (net "A+") (uuid "b%d"))'
        % (a[0], a[1], b[0], b[1], i) for i, (a, b) in enumerate(zip(points, points[1:])))
    return BOARD.replace(P1, segments)


class BoardCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'proj').mkdir()
        self.board = self.root / 'proj' / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def variant(self, old, new):
        other = self.root / 'v.kicad_pcb'
        other.write_text(BOARD.replace(old, new), encoding='utf-8')
        return other


class MeasureTests(BoardCase):
    def test_centreline_is_the_sum_of_the_tracks(self):
        self.assertAlmostEqual(tuning.centreline(self.board, 'A+'), 23.0)
        self.assertAlmostEqual(tuning.centreline(self.board, 'A-'), 20.55)

    def test_the_bump_fixture_adds_twice_its_depth_and_keeps_the_ends(self):
        other = self.root / 'bump.kicad_pcb'
        other.write_text(bumped(3.5), encoding='utf-8')
        self.assertAlmostEqual(tuning.centreline(other, 'A+'), 30.0)
        self.assertEqual(tuning.net_ends(other, 'A+'), tuning.net_ends(self.board, 'A+'))

    def test_ends_are_the_points_one_track_uses(self):
        self.assertEqual(tuning.net_ends(self.board, 'A+'), {(0.0, 0.0), (20.0, 3.0)})

    def test_other_copper_ignores_the_tuned_net_and_sees_every_other_change(self):
        base = tuning.other_copper(self.board, {'A+'})
        # A- twice, OTHER's track, and its via once per layer it spans (as the
        # copper reader lists it -- the same on both sides of a comparison)
        self.assertEqual(sum(base.values()), 5)
        moved_own = self.variant('(end 20 3)', '(end 20 4)')
        self.assertEqual(tuning.other_copper(moved_own, {'A+'}), base)
        moved_other = self.variant('(end 40 30) (width', '(end 40 31) (width')
        self.assertNotEqual(tuning.other_copper(moved_other, {'A+'}), base)
        moved_partner = self.variant('(end 12 9)', '(end 12 9.5)')
        self.assertNotEqual(tuning.other_copper(moved_partner, {'A+'}), base)


class StretchTests(BoardCase):
    def test_only_the_uncoupled_run_of_a_track_is_offered(self):
        runs = tuning.uncoupled_stretches(self.board, 'A+', 'A-', 0.45)
        long_run = runs[0]
        # the first 12 mm are coupled; the run starts after them, inset
        self.assertGreaterEqual(long_run['start'][0], 12.0)
        self.assertLessEqual(long_run['end'][0], 20.0 - tuning.INSET_MM + 1e-9)
        self.assertLess(long_run['start'][0], long_run['end'][0])
        self.assertAlmostEqual(long_run['start'][1], 0.0)
        self.assertLess(long_run['length_mm'], 8.6)
        self.assertGreater(long_run['length_mm'], 7.0)
        self.assertFalse(long_run.get('coupled'))

    def test_a_fully_coupled_track_is_not_offered_and_the_free_leg_still_is(self):
        board = self.variant('(end 12 0.45)', '(end 20 0.45)')
        runs = tuning.uncoupled_stretches(board, 'A+', 'A-', 0.45)
        self.assertEqual(len(runs), 1)                       # the 3 mm leg, nothing of the 20 mm track
        self.assertAlmostEqual(runs[0]['start'][0], 20.0)
        self.assertAlmostEqual(runs[0]['end'][0], 20.0)

    def test_coupled_spans_grow_from_the_end_nearer_the_far_point(self):
        spans = tuning.coupled_spans(self.board, 'A+', (20.0, 0.0), 12.0)
        self.assertEqual([s['length_mm'] for s in spans], [4.0, 6.0, 8.0, 12.0])
        for s in spans:
            self.assertTrue(s['coupled'])
            self.assertAlmostEqual(s['start'][0], 20.0 - tuning.INSET_MM)     # laid from the far end
            self.assertAlmostEqual(math.dist(s['start'], s['end']), s['length_mm'])
        near = tuning.coupled_spans(self.board, 'A+', (0.0, 0.0), 12.0)
        self.assertAlmostEqual(near[0]['start'][0], tuning.INSET_MM)

    def test_no_coupled_span_unless_the_caller_allows_one_and_none_beyond_it(self):
        self.assertEqual(tuning.coupled_spans(self.board, 'A+', (20.0, 0.0), 0.0), [])
        self.assertEqual(tuning.coupled_spans(self.board, 'A+', (20.0, 0.0), 3.9), [])
        allowed = tuning.coupled_spans(self.board, 'A+', (20.0, 0.0), 6.0)
        self.assertEqual([s['length_mm'] for s in allowed], [4.0, 6.0])

    def test_spans_never_exceed_the_track(self):
        spans = tuning.coupled_spans(self.board, 'A+', (20.0, 0.0), 40.0, spans_mm=(4.0, 30.0, 40.0))
        self.assertEqual([s['length_mm'] for s in spans], [4.0, 20.0 - 2 * tuning.INSET_MM])


class GateTests(unittest.TestCase):
    def facts(self, **change):
        base = {'target_mm': 30.0, 'tuned_mm': 30.0, 'partner_before_mm': 30.0, 'partner_after_mm': 30.0,
                'other_copper_same': True, 'ends_same': True, 'coupled_before_mm': 12.0, 'coupled_after_mm': 11.5,
                'coupling_budget_mm': 4.0, 'rule_gain_mm': 7.0, 'centreline_gain_mm': 7.0,
                'length_violations': [],
                'before': {'unconnected': 2, 'non_silk': 0}, 'after': {'unconnected': 2, 'non_silk': 0},
                'new_opens': Counter(), 'new_violations': Counter(),
                'clusters': {'opened': [], 'only_before': []}}
        base.update(change)
        return base

    def failed(self, **change):
        return [k for k, v in tuning.judge(self.facts(**change), 0.1).items() if not v]

    def test_a_clean_candidate_passes(self):
        self.assertEqual(self.failed(), [])

    def test_every_clause_can_fail_alone(self):
        cases = {'skew_within_limit': {'tuned_mm': 29.8},
                 'no_length_violation_left': {'length_violations': [('skew_out_of_range', ('Track [A+]',))]},
                 'partner_length_unchanged': {'partner_after_mm': 30.01},
                 'other_copper_unchanged': {'other_copper_same': False},
                 'ends_unchanged': {'ends_same': False},
                 'coupling_loss_bounded': {'coupled_after_mm': 7.0},
                 'length_gain_confirmed': {'centreline_gain_mm': 7.02},
                 'opens_not_risen': {'after': {'unconnected': 3, 'non_silk': 0}},
                 'non_silk_held': {'after': {'unconnected': 2, 'non_silk': 1}},
                 'no_new_open': {'new_opens': Counter({('x',): 1})},
                 'no_new_violation': {'new_violations': Counter({('clearance', ('x',)): 1})},
                 'no_net_opened': {'clusters': {'opened': ['N'], 'only_before': []}}}
        self.assertEqual(set(cases), set(tuning.judge(self.facts(), 0.1)))   # none left untested
        for clause, change in cases.items():
            self.assertEqual(self.failed(**change), [clause])

    def test_an_uncoupled_stretch_may_cost_no_coupling(self):
        self.assertEqual(self.failed(coupling_budget_mm=0.0), ['coupling_loss_bounded'])
        self.assertEqual(self.failed(coupling_budget_mm=0.0, coupled_after_mm=11.9), [])

    def test_length_violations_are_those_naming_the_pair(self):
        found = Counter({('skew_out_of_range', ('Track [A+] on F.Cu',)): 1,
                         ('length_out_of_range', ('Track [OTHER] on F.Cu',)): 1,
                         ('clearance', ('Track [A+] on F.Cu', 'Pad 1 [B]')): 1})
        self.assertEqual(tuning.length_violations(found, ('A+', 'A-')),
                         [('skew_out_of_range', ('Track [A+] on F.Cu',))])

    def test_an_unconfirmed_length_is_not_verified_not_a_finding(self):
        unconfirmed = {'exit': 0, 'clauses': dict.fromkeys(tuning.judge(self.facts(), 0.1), True)}
        unconfirmed['clauses']['length_gain_confirmed'] = False
        other = {'exit': 0, 'clauses': dict(unconfirmed['clauses'], no_new_open=False)}
        self.assertEqual(tuning.outcome([unconfirmed], None), (6, 'not_verified'))
        self.assertEqual(tuning.outcome([other], None), (5, 'no_candidate_passed'))
        self.assertEqual(tuning.outcome([{'exit': 3}], None), (5, 'no_candidate_passed'))
        self.assertEqual(tuning.outcome([], None), (5, 'no_candidate_passed'))
        self.assertEqual(tuning.outcome([unconfirmed], {'trial': 'x'}), (0, 'matched'))

    def test_a_match_with_an_unchecked_clause_is_not_verified(self):
        clauses = tuning.judge(self.facts(new_opens=None), 0.1)
        self.assertIsNone(clauses['no_new_open'])
        won = {'trial': 'x', 'unverified': ['no_new_open']}
        self.assertEqual(tuning.outcome([won], won), (6, 'matched_not_verified'))


class RunTests(BoardCase):
    """match_pair end to end, with the adapter and the engine scripted."""

    def run_match(self, script, lengths=None, **kwargs):
        """``script``: per adapter call, ``(exit, rule length of A+ after in mm or None, bump depth)``."""
        calls = []

        def fake_call(board_path, trial_dir, request):
            code, tuned, depth = script[len(calls)]
            calls.append(dict(request, trial=trial_dir.name))
            trial_dir.mkdir(parents=True)
            candidate = trial_dir / 'candidate-b.kicad_pcb'
            run = {'status': 'tuned' if code == 0 else 'too_short'}
            if code == 0:
                candidate.write_text(bumped(depth), encoding='utf-8')
                run['rule_length_nm'] = {'before': {'A+': 23.0e6, 'A-': 30.0e6},
                                         'after': {'A+': tuned * 1e6, 'A-': 30.0e6}}
            return code, run, candidate

        by_net = {'A+': [('J1.1', 0.0, 0.0, {'F.Cu'}), ('J2.1', 20.0, 3.0, {'F.Cu'})],
                  'A-': [('J1.2', 0.0, 0.45, {'F.Cu'}), ('J2.2', 12.0, 9.0, {'F.Cu'})]}
        clean = {'opened': [], 'only_before': []}
        with contextlib.ExitStack() as stack:
            enter = lambda target, **kw: stack.enter_context(mock.patch(target, **kw))
            enter('kicad_fusion.autoroute.tuning.diffpair.find_pairs', return_value=([('A+', 'A-')], by_net))
            enter('kicad_fusion.autoroute.tuning.diffpair.router_sizes', return_value={'width': 0.2, 'gap': 0.25})
            enter('kicad_fusion.autoroute.tuning.stack.copper_layers', return_value=['F.Cu', 'B.Cu'])
            enter('kicad_fusion.autoroute.tuning.measure', return_value=lengths or {'A+': 23.0, 'A-': 30.0})
            enter('kicad_fusion.autoroute.pns._measure', return_value=({'unconnected': 0, 'non_silk': 0}, {}))
            enter('kicad_fusion.autoroute.tuning.boards.net_clusters', return_value={})
            enter('kicad_fusion.autoroute.tuning.boards.clusters_differ', return_value=clean)
            enter('kicad_fusion.autoroute.tuning.campaign.sha', return_value='sha')
            enter('kicad_fusion.autoroute.tuning.campaign.write_output',
                  side_effect=lambda src, out: (out.parent.mkdir(parents=True, exist_ok=True),
                                                shutil.copyfile(src, out)))
            enter('kicad_fusion.autoroute.tuning._call', side_effect=fake_call)
            code, report = tuning.match_pair(self.board, self.root / 'work', self.root / 'out' / 'b.kicad_pcb',
                                             0.1, **kwargs)
        return code, report, calls

    def test_the_second_call_corrects_the_first_and_is_the_one_judged(self):
        code, report, calls = self.run_match([(0, 29.0, 3.0), (0, 30.0, 3.5)])
        self.assertEqual((code, report['verdict'], report['kept']), (0, 'matched', 'try-01'))
        self.assertEqual([c['trial'] for c in calls], ['try-01a', 'try-01b'])
        self.assertEqual(calls[0]['target_length_nm']['opt'], 30000000)
        self.assertEqual(calls[1]['target_length_nm']['opt'], 31000000)     # re-aimed by the 1 mm offset
        self.assertEqual(calls[0]['layer'], 'F.Cu')
        kept = report['tries'][0]
        self.assertTrue(kept['board'].endswith(str(Path('try-01b') / 'candidate-b.kicad_pcb')))
        self.assertEqual(kept['rule_gain_mm'], 7.0)
        self.assertEqual(kept['centreline_gain_mm'], 7.0)                   # measured on b's own board
        self.assertEqual(report['rule_length_mm']['after'], {'A+': 30.0, 'A-': 30.0})
        self.assertTrue((self.root / 'out' / 'b.kicad_pcb').is_file())

    def test_a_failed_second_call_is_never_judged_on_the_first_calls_board(self):
        script = [(0, 29.0, 3.0), (3, None, None)] + [(3, None, None)] * 20
        code, report, calls = self.run_match(script)
        first = report['tries'][0]
        self.assertEqual(first['exit'], 3)
        self.assertNotIn('clauses', first)
        self.assertNotIn('board', first)
        self.assertEqual((code, report['verdict'], report['output']), (5, 'no_candidate_passed', None))
        self.assertFalse((self.root / 'out').exists())

    def test_a_kicad_gain_the_centreline_does_not_show_is_not_verified(self):
        # the adapter claims 30.0 (a 7 mm gain) but the copper it wrote gained 6 mm
        code, report, _calls = self.run_match([(0, 30.0, 3.0)] + [(3, None, None)] * 20)
        self.assertEqual([k for k, v in report['tries'][0]['clauses'].items() if not v],
                         ['length_gain_confirmed'])
        self.assertEqual((code, report['verdict']), (6, 'not_verified'))

    def test_within_the_limit_nothing_is_called_or_written(self):
        code, report, calls = self.run_match([], lengths={'A+': 29.95, 'A-': 30.0})
        self.assertEqual((code, report['verdict'], report['output'], calls), (0, 'already_matched', None, []))

    def test_coupled_track_is_touched_only_when_allowed(self):
        refuse = [(3, None, None)] * 40
        _code, report, _calls = self.run_match(refuse)
        self.assertFalse(any(t['coupled_stretch'] for t in report['tries']))
        shutil.rmtree(self.root / 'work')
        _code, report, _calls = self.run_match(refuse, max_coupled_span_mm=6.0)
        spans = sorted({t['stretch_mm'] for t in report['tries'] if t['coupled_stretch']})
        self.assertEqual(spans, [4.0, 6.0])

    def test_an_adapter_failure_stops_the_run_as_tooling(self):
        with mock.patch.object(tuning, 'match_pair', side_effect=AutorouteError('the adapter failed')):
            self.assertEqual(tuning.main(['b', 'w', 'o', '--max-skew-mm', '0.1']), 2)

    def test_call_raises_on_anything_but_tuned_or_not_tuned(self):
        import subprocess
        for result in ((2, {'error': 'Net is not fully routed: A+'}), (3221225477, {'error': 'crash'})):
            with mock.patch('kicad_fusion.review.playground.copy_electronics',
                            side_effect=lambda src, dst: dst.mkdir(parents=True)), \
                    mock.patch('kicad_fusion.autoroute.pns.route', return_value=result), \
                    mock.patch.object(tuning.shutil, 'copyfile'):
                with self.assertRaisesRegex(AutorouteError, 'adapter failed'):
                    tuning._call(self.board, self.root / ('t%d' % result[0]), {'net': 'A+'})
        with mock.patch('kicad_fusion.review.playground.copy_electronics',
                        side_effect=lambda src, dst: dst.mkdir(parents=True)), \
                mock.patch('kicad_fusion.autoroute.pns.route', side_effect=subprocess.TimeoutExpired('x', 1)), \
                mock.patch.object(tuning.shutil, 'copyfile'):
            with self.assertRaisesRegex(AutorouteError, 'timed out'):
                tuning._call(self.board, self.root / 'tt', {'net': 'A+'})


class EntryTests(BoardCase):
    def test_the_skew_limit_has_no_default(self):
        self.assertEqual(tuning.main(['b', 'w', 'o']), 2)
        self.assertEqual(tuning.main(['b', 'w', 'o', '--max-skew-mm']), 2)
        for bad in (0, -1, None):
            with self.assertRaisesRegex(AutorouteError, 'no default'):
                tuning.match_pair(self.board, self.root / 'w', self.root / 'o.kicad_pcb', bad)

    def test_inputs_and_outputs_are_kept_apart(self):
        with self.assertRaisesRegex(AutorouteError, 'never written'):
            tuning.match_pair(self.board, self.root / 'w', self.board, 0.1)
        with self.assertRaisesRegex(AutorouteError, 'must not be'):
            tuning.match_pair(self.board, self.board.parent / 'work', self.root / 'o.kicad_pcb', 0.1)
        existing = self.root / 'o.kicad_pcb'
        existing.write_text('old', encoding='utf-8')
        with self.assertRaisesRegex(AutorouteError, 'output exists'):
            tuning.match_pair(self.board, self.root / 'w', existing, 0.1)
        self.assertEqual(existing.read_text(encoding='utf-8'), 'old')

    def test_options_reach_match_pair(self):
        with mock.patch.object(tuning, 'match_pair', return_value=(0, {})) as match:
            self.assertEqual(tuning.main(['--max-skew-mm', '0.1', 'b', 'w', 'o', '--net', 'A+']), 0)
            match.assert_called_once_with('b', 'w', 'o', 0.1, 'A+', 0.0)
        with mock.patch.object(tuning, 'match_pair', return_value=(0, {})) as match:
            tuning.main(['b', 'w', 'o', '--max-skew-mm', '0.1', '--max-coupled-span-mm', '6'])
            match.assert_called_once_with('b', 'w', 'o', 0.1, None, 6.0)
        with mock.patch.object(tuning, 'match_pair', side_effect=OSError('disk')):
            self.assertEqual(tuning.main(['b', 'w', 'o', '--max-skew-mm', '0.1']), 2)


if __name__ == '__main__':
    unittest.main()
