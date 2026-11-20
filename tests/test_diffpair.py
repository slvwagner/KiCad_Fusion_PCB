"""Differential pairs: partner names, geometry, clicks, the gate and its verdicts."""

import math
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import diffpair


class PartnerTests(unittest.TestCase):
    def test_kicad_suffixes(self):
        self.assertEqual(diffpair.partner('ENC_B+'), 'ENC_B-')
        self.assertEqual(diffpair.partner('ENC_B-'), 'ENC_B+')
        self.assertEqual(diffpair.partner('USB_DP'), 'USB_DN')
        self.assertIsNone(diffpair.partner('GND'))

    def test_trailing_digits_and_underscores_are_skipped_as_kicad_does(self):
        self.assertEqual(diffpair.partner('USB_DP1'), 'USB_DN1')
        self.assertEqual(diffpair.partner('LVDS_N0'), 'LVDS_P0')
        self.assertEqual(diffpair.partner('D+_1'), 'D-_1')
        self.assertIsNone(diffpair.partner('NET_12'))      # T is not a polarity
        self.assertIsNone(diffpair.partner('_12'))


class PlanTests(unittest.TestCase):
    # side by side at one connector (2.54 apart), 8 mm apart at the other
    BY_NET = {'B+': [('J3.8', 0.0, 0.0, {'F.Cu', 'B.Cu'}), ('J2.5', 60.0, 30.0, {'*.Cu'})],
              'B-': [('J3.7', 0.0, 2.54, {'F.Cu', 'B.Cu'}), ('J2.1', 68.0, 30.0, {'*.Cu'})]}

    def setUp(self):
        self.plan = diffpair.plan('B+', 'B-', self.BY_NET, ['F.Cu', 'B.Cu'])

    def test_the_coupled_start_is_where_the_pads_sit_together(self):
        self.assertEqual((self.plan['from'], self.plan['partner_from']), ('J3.8', 'J3.7'))
        self.assertEqual((self.plan['to'], self.plan['partner_to']), ('J2.5', 'J2.1'))

    def test_breakouts_lie_between_the_ends_beyond_the_far_spread(self):
        far_mid = (64.0, 30.0)
        self.assertEqual(self.plan['far_spread_mm'], 8.0)
        self.assertTrue(self.plan['breakouts'])
        for x, y in self.plan['breakouts']:
            self.assertGreaterEqual(math.hypot(x - far_mid[0], y - far_mid[1]), 8.0 - 1e-9)
            self.assertLess(x, far_mid[0])          # towards the near end

    def test_only_layers_every_pad_is_on(self):
        self.assertEqual(self.plan['layers'], ['F.Cu', 'B.Cu'])
        by_net = dict(self.BY_NET)
        by_net['B-'] = [('J3.7', 0.0, 2.54, {'F.Cu'}), ('J2.1', 68.0, 30.0, {'*.Cu'})]
        self.assertEqual(diffpair.plan('B+', 'B-', by_net, ['F.Cu', 'B.Cu'])['layers'], ['F.Cu'])


class GeometryTests(unittest.TestCase):
    BOX = (0.0, 0.0, 10.0, 4.0)

    def test_the_ray_leaves_the_box_on_the_nearer_side(self):
        self.assertEqual(diffpair.leave_box((5.0, 2.0), (25.0, 2.0), self.BOX), (10.0, 2.0))
        x, y = diffpair.leave_box((5.0, 2.0), (25.0, 22.0), self.BOX)
        self.assertAlmostEqual(y, 4.0)              # the top edge comes first
        self.assertAlmostEqual(x, 7.0)

    def test_a_start_outside_the_box_is_left_alone(self):
        self.assertEqual(diffpair.leave_box((12.0, 2.0), (30.0, 9.0), self.BOX), (12.0, 2.0))
        self.assertEqual(diffpair.leave_box((5.0, 9.0), (30.0, 9.0), self.BOX), (5.0, 9.0))

    def test_never_beyond_the_target(self):
        self.assertEqual(diffpair.leave_box((5.0, 2.0), (6.0, 2.0), self.BOX), (6.0, 2.0))

    def test_clicks_follow_the_path_at_the_step_and_stay_off_the_end(self):
        path = [(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)]         # 15 mm with a corner
        clicks = diffpair.clicks_along(path, step=3.0, min_end=2.0)
        self.assertEqual(clicks[0], (0.0, 0.0))
        self.assertEqual(clicks[1:4], [(3.0, 0.0), (6.0, 0.0), (9.0, 0.0)])
        self.assertEqual(clicks[4], (10.0, 2.0))             # 12 mm along: past the corner, on the path
        self.assertEqual(len(clicks), 5)                     # 15 mm would be the end itself
        for x, y in clicks:
            self.assertTrue(y == 0.0 or x == 10.0)           # every click is on the corridor
            self.assertGreaterEqual(math.dist((x, y), path[-1]), 2.0)

    def test_a_short_path_has_only_its_start(self):
        self.assertEqual(diffpair.clicks_along([(0.0, 0.0), (4.0, 0.0)], step=3.0, min_end=2.0), [(0.0, 0.0)])


class GateTests(unittest.TestCase):
    STATE = {'unconnected': 32, 'non_silk': 0}
    CLEAN = {'opened': [], 'only_before': []}
    DRC = {'unconnected_items': [
        {'items': [{'description': 'Pad 1 [A+] of J1'}, {'description': 'Pad 2 [A+] of J2'}]},
        {'items': [{'description': 'Zone [GND] on B.Cu'}, {'description': 'Zone [GND] on B.Cu'}]}],
        'violations': [
            {'type': 'clearance', 'items': [{'description': 'Track [A+]'}, {'description': 'Pad 1 [B]'}]},
            {'type': 'silk_overlap', 'items': [{'description': 'Text'}]}]}

    def test_a_new_open_shows_although_the_total_fell(self):
        before = diffpair.open_items({'unconnected_items': self.DRC['unconnected_items'][:1] * 2})
        after = diffpair.open_items({'unconnected_items': self.DRC['unconnected_items'][1:]})
        new = after - before
        self.assertEqual(sum(after.values()), 1)            # fewer opens in total ...
        self.assertEqual(diffpair._nets_of(new), {'GND'})   # ... and still a new one
        clauses = diffpair.judge(self.STATE, {'unconnected': 31, 'non_silk': 0}, new, Counter(), self.CLEAN)
        self.assertTrue(clauses['unconnected_falls'])
        self.assertFalse(clauses['no_new_open'])

    def test_silkscreen_findings_are_not_violations_here(self):
        items = diffpair.violation_items(self.DRC)
        self.assertEqual(list(items), [('clearance', ('Pad 1 [B]', 'Track [A+]'))])
        self.assertEqual(sum(diffpair.violation_items(None).values()), 0)

    def test_one_violation_swapped_for_another_fails_although_the_count_held(self):
        new = Counter({('clearance', ('Track [A-]', 'Via [C]')): 1})
        clauses = diffpair.judge(self.STATE, {'unconnected': 30, 'non_silk': 0}, Counter(), new, self.CLEAN)
        self.assertTrue(clauses['non_silk_held'])
        self.assertFalse(clauses['no_new_violation'])

    def test_every_clause_can_fail_alone(self):
        good = {'unconnected': 30, 'non_silk': 0}
        self.assertTrue(all(diffpair.judge(self.STATE, good, Counter(), Counter(), self.CLEAN).values()))
        cases = {'unconnected_falls': (dict(good, unconnected=32), self.CLEAN),
                 'non_silk_held': (dict(good, non_silk=1), self.CLEAN),
                 'no_net_opened': (good, {'opened': ['X'], 'only_before': []})}
        for clause, (after, clusters) in cases.items():
            clauses = diffpair.judge(self.STATE, after, Counter(), Counter(), clusters)
            self.assertEqual([k for k, v in clauses.items() if not v], [clause])

    def test_the_most_coupled_passing_candidate_wins_and_ties_keep_the_order(self):
        entries = [{'trial': 'a', 'accepted': True, 'coupling': {'coupled_mm': 50.0}},
                   {'trial': 'b', 'accepted': False, 'coupling': {'coupled_mm': 99.0}},
                   {'trial': 'c', 'accepted': True, 'coupling': {'coupled_mm': 55.0}},
                   {'trial': 'd', 'accepted': True, 'coupling': {'coupled_mm': 55.0}},
                   {'trial': 'e', 'exit': 3}]
        self.assertEqual(diffpair.pick(entries)['trial'], 'c')
        self.assertIsNone(diffpair.pick(entries[1:2] + entries[4:]))

    def test_exit_codes_keep_findings_and_tooling_apart(self):
        tooling = lambda e: e.get('exit') == 2
        self.assertEqual(diffpair.outcome([{'exit': 0}], {'trial': 'a'}, tooling), (0, 'routed'))
        self.assertEqual(diffpair.outcome([{'exit': 3}, {'exit': 2}], None, tooling), (5, 'no_candidate_passed'))
        self.assertEqual(diffpair.outcome([{'exit': 2}, {'exit': 2}], None, tooling), (2, 'tooling_failure'))


class CouplingTests(unittest.TestCase):
    BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (segment (start 0 0) (end 10 0) (width 0.2) (layer "F.Cu") (net "A+") (uuid "p1"))
  (segment (start 10 0) (end 10 5) (width 0.2) (layer "F.Cu") (net "A+") (uuid "p2"))
  (segment (start 0 0.45) (end 10 0.45) (width 0.2) (layer "F.Cu") (net "A-") (uuid "n1"))
  (segment (start 10 0.45) (end 14 3) (width 0.2) (layer "B.Cu") (net "A-") (uuid "n2"))
)'''

    def test_only_the_side_by_side_stretch_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(self.BOARD, encoding='utf-8')
            got = diffpair.coupling(board, 'A+', 'A-', 0.45)
            wrong_pitch = diffpair.coupling(board, 'A+', 'A-', 0.60)
        self.assertEqual((got['p_mm'], got['n_mm']), (15.0, 14.74))
        self.assertAlmostEqual(got['coupled_mm'], 10.0, delta=0.3)
        # the pitch is part of the claim; one 0.1 mm sample of the P track's
        # other leg passes the N end at exactly 0.60 -- distance, not parallelism
        self.assertLessEqual(wrong_pitch['coupled_mm'], 0.1)


class MainTests(unittest.TestCase):
    def test_bad_arguments_are_exit_2_not_a_traceback(self):
        for argv in ([], ['b', 'w'], ['b', 'w', 'o', '--net'], ['b', 'w', 'o', 'extra']):
            self.assertEqual(diffpair.main(argv), 2, argv)

    def test_the_net_option_may_sit_anywhere(self):
        with mock.patch.object(diffpair, 'route_pair', return_value=(0, {})) as route:
            self.assertEqual(diffpair.main(['--net', 'A+', 'b', 'w', 'o']), 0)
            route.assert_called_once_with('b', 'w', 'o', 'A+')

    def test_a_failure_inside_is_tooling(self):
        with mock.patch.object(diffpair, 'route_pair', side_effect=OSError('disk')):
            self.assertEqual(diffpair.main(['b', 'w', 'o']), 2)


if __name__ == '__main__':
    unittest.main()
