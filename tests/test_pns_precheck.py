"""The link closer's native pre-check: when it is used, and what it may decide."""

import unittest
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, native_ops, pns

CLEAN = {'opened': [], 'only_before': [], 'closed': ['A']}


class GateClauseTests(unittest.TestCase):
    STATE = {'unconnected': 5, 'non_silk': 2}

    def failed(self, after, clusters=CLEAN):
        return [k for k, v in pns.gate_clauses(self.STATE, after, clusters).items() if not v]

    def test_a_link_that_closes_cleanly_passes(self):
        self.assertEqual(self.failed({'unconnected': 4, 'non_silk': 2}), [])

    def test_each_clause_fails_alone(self):
        self.assertEqual(self.failed({'unconnected': 5, 'non_silk': 2}), ['unconnected_falls'])
        self.assertEqual(self.failed({'unconnected': 4, 'non_silk': 3}), ['non_silk_held'])
        self.assertEqual(self.failed({'unconnected': 4, 'non_silk': 2}, dict(CLEAN, opened=['B'])),
                         ['no_net_opened'])
        self.assertEqual(self.failed({'unconnected': 4, 'non_silk': 2}, dict(CLEAN, only_before=['B'])),
                         ['no_net_opened'])


class AvailabilityTests(unittest.TestCase):
    def available(self, profile=None, backend='windows', binary=None):
        with mock.patch.object(pns, 'backend', return_value=backend), \
                mock.patch.object(native_ops, 'binary', side_effect=binary):
            return pns.native_precheck(profile or {})

    ON = {'search': {'native_precheck': True}}

    def test_opt_in_only(self):
        self.assertIsNone(self.available())                                # off unless asked for
        self.assertIsNone(self.available({'search': {'native_precheck': False}}))
        self.assertTrue(callable(self.available(self.ON)))

    def test_off_under_wsl_and_without_a_trusted_exe_even_when_asked(self):
        self.assertIsNone(self.available(self.ON, backend='wsl'))
        self.assertIsNone(self.available(self.ON, binary=AutorouteError('kfr_native_ops.exe changed since it was recorded')))
        self.assertIsNone(self.available(self.ON, binary=AutorouteError('not built')))


class VerdictTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(pns, 'backend', return_value='windows'), mock.patch.object(native_ops, 'binary'):
            self.check = pns.native_precheck({'search': {'native_precheck': True}})

    def test_the_answer_has_the_engine_checks_shape(self):
        drc = {'violations': [{'type': 'clearance'}, {'type': 'silk_overlap'}, {'type': 'track_dangling'}]}
        got = {'unconnected': 3, 'clusters': {'A': 1}, 'drc': drc}
        with mock.patch.object(native_ops, 'check', return_value=got) as call:
            after, clusters = self.check('cand.kicad_pcb', 'folder')
        self.assertEqual(after, {'unconnected': 3, 'non_silk': 2, 'drc_objects': 3})
        self.assertEqual(clusters, {'A': 1})
        self.assertIs(call.call_args.kwargs['save'], False)           # the candidate file is not rewritten
        self.assertLessEqual(call.call_args.kwargs['timeout'], 120)   # a hung check cannot stall a batch

    def test_a_check_that_could_not_run_decides_nothing(self):
        with mock.patch.object(native_ops, 'check', side_effect=AutorouteError('native judge failed')):
            self.assertIsNone(self.check('cand.kicad_pcb', 'folder'))


class NativeVerdictTests(unittest.TestCase):
    """What the native check may decide alone -- judged against its own baseline."""

    BASE = ({'unconnected': 5, 'non_silk': 40, 'drc_objects': 90}, {'A': 2, 'B': 1, 'GND': 1})

    def candidate(self, unconnected=4, non_silk=40, clusters=None):
        return ({'unconnected': unconnected, 'non_silk': non_silk, 'drc_objects': 90},
                clusters or {'A': 1, 'B': 1, 'GND': 1})

    def test_a_constant_offset_from_the_engine_does_not_refuse(self):
        # the native DRC counts 40 non-silk findings where the engine counts 2
        # (library findings under empty settings); both its readings carry them
        clauses, wants_stitch = pns.native_verdict(self.candidate(), self.BASE, 'A', {'GND'})
        self.assertTrue(all(clauses.values()))
        self.assertFalse(wants_stitch)
        # judged against the engine's baseline instead, the same candidate would be refused
        engine_state = {'unconnected': 5, 'non_silk': 2}
        self.assertFalse(pns.gate_clauses(engine_state, self.candidate()[0], {'opened': [], 'only_before': []})
                         ['non_silk_held'])

    def test_a_real_regression_is_refused(self):
        clauses, _ = pns.native_verdict(self.candidate(non_silk=41), self.BASE, 'A', {'GND'})
        self.assertEqual([k for k, v in clauses.items() if not v], ['non_silk_held'])
        split = self.candidate(clusters={'A': 1, 'B': 2, 'GND': 1})
        clauses, _ = pns.native_verdict(split, self.BASE, 'A', {'GND'})
        self.assertFalse(clauses['no_net_opened'])

    def test_a_link_that_closed_but_split_a_pour_goes_on_to_the_engine(self):
        closed_but_no_fewer_opens = self.candidate(unconnected=5)
        clauses, wants_stitch = pns.native_verdict(closed_but_no_fewer_opens, self.BASE, 'A', {'GND'})
        self.assertFalse(clauses['unconnected_falls'])
        self.assertTrue(wants_stitch)
        self.assertFalse(pns.native_refuses(clauses, wants_stitch, number=3, audit_every=10))
        _clauses, without_ground = pns.native_verdict(closed_but_no_fewer_opens, self.BASE, 'A', set())
        self.assertFalse(without_ground)

    def test_only_a_failed_unaudited_candidate_is_dropped_natively(self):
        failed = {'unconnected_falls': False, 'non_silk_held': True, 'no_net_opened': True}
        passed = dict(failed, unconnected_falls=True)
        self.assertTrue(pns.native_refuses(failed, False, number=3, audit_every=10))
        self.assertFalse(pns.native_refuses(passed, False, number=3, audit_every=10))   # never accepts either
        self.assertFalse(pns.native_refuses(failed, False, number=20, audit_every=10))  # audited: engine too
        self.assertFalse(pns.native_refuses(failed, False, number=7, audit_every=1))    # audit everything


if __name__ == '__main__':
    unittest.main()
