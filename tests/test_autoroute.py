"""Tests for the autorouter bridge.

Two tiers, like the rest of the suite: the text/DSN/SES surgery and the mocked
failure paths run in the default tier with no KiCad; the integration tier runs
the bridge against a board the engine itself builds, and is skipped unless
``KFR_KICAD_ROOT`` is set.

Generality is asserted, not claimed: every fixture is an invented mini-project
whose net names, layer count and class names share nothing with the board these
tools were measured on.  See vendor/PROVENANCE.md for the adoption record.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import autoroute
from kicad_fusion.autoroute import AutorouteError, boards, dsn, ses
from kicad_fusion.autoroute.text import matching_paren, read_token

REPO = Path(__file__).resolve().parents[1]
BLINK = REPO / 'boards' / 'blink.yaml'

# An invented two-layer mini-project.  Names deliberately share no prefix with
# any board these tools were ported from: the policy arrives as parameters,
# never as baked-in topology.
MINI_DSN = '''(pcb mini
  (structure
    (boundary (path pcb 0 0 0 40000 0 40000 40000 0 40000)))
  (network
    (net "LED_RED" (pins U1-1 R3-1))
    (net LED_BLUE (pins U1-2 R4-1))
    (net "TEMP_ALERT" (pins U1-5 J2-3))
    (net VUSB (pins J1-1 U1-8))
    (class kicad_default
      "LED_RED" LED_BLUE "TEMP_ALERT" VUSB
      (circuit
        (use_via Via[0-2]_600:300_um)
        (rule (width 125000) (clearance 125000)))))
  (wiring
    (wire (path Top 125000 1000 1000 5000 1000) (type route))
    (wire (path Bottom 125000 2000 2000 8000 2000) (type route))))
'''

# A session in freerouting's own spelling: names quoted AND bare, vias with
# AND without a (type ...) flag, coordinates over several lines.
MINI_SES = '''(routes
  (net "A B"
    (wire (path Top 10000 0 0 30000 40000)
      (type protect))
    (via "Via[0-2]_600:300_um" 10000 10000
      (type protect)))
  (net XTAL_IN
    (wire (path Bottom 10000 0 0 0 50000)))
  (net LED_RED
    (via Via[0-2]_400:200_um 5000 5000)))
'''


class TextSurgeryTest(unittest.TestCase):

    def test_matching_paren_skips_quotes(self):
        text = '(a "(not real )" b)'
        self.assertEqual(matching_paren(text, 0), len(text))

    def test_matching_paren_refuses_unbalanced(self):
        with self.assertRaises(ValueError):
            matching_paren('(a (b', 0)

    def test_read_token_quoted_and_bare(self):
        self.assertEqual(read_token(' "A B" rest', 0), ('A B', 6))
        self.assertEqual(read_token(' XTAL_IN)', 0), ('XTAL_IN', 8))


class StageByPinsTest(unittest.TestCase):

    def test_out_of_stage_nets_lose_their_pins_not_their_entry(self):
        out, stats = dsn.stage_by_pins(MINI_DSN, lambda n: n.startswith('LED'))
        self.assertEqual(sorted(stats['kept']), ['LED_BLUE', 'LED_RED'])
        self.assertEqual(sorted(stats['dropped']), ['TEMP_ALERT', 'VUSB'])
        self.assertIn('(net "TEMP_ALERT")', out)
        self.assertIn('(net "VUSB")', out)
        # The kept nets keep their pins, bare-spelled names included.
        self.assertIn('(net LED_BLUE (pins U1-2 R4-1))', out)
        self.assertIn('(net "LED_RED" (pins U1-1 R3-1))', out)
        # Nothing to fan out for a dropped net.
        self.assertNotIn('(pins U1-5', out)

    def test_existing_wiring_is_protected_unless_asked_not_to(self):
        out, stats = dsn.stage_by_pins(MINI_DSN, lambda n: False)
        self.assertEqual(stats['protected'], 2)
        self.assertNotIn('(type route)', out)
        out, stats = dsn.stage_by_pins(MINI_DSN, lambda n: False,
                                       protect_existing=False)
        self.assertEqual(stats['protected'], 0)
        self.assertIn('(type route)', out)

    def test_strip_wiring_leaves_the_session_the_only_copper_source(self):
        out, stats = dsn.stage_by_pins(MINI_DSN, lambda n: True,
                                       strip_wiring=True)
        self.assertEqual(stats['wires_stripped'], 2)
        self.assertNotIn('(wire ', out)
        self.assertIn('(wiring', out)

    def test_strip_wiring_refuses_a_dsn_without_wiring(self):
        bare = '(pcb mini (network (net LED_RED (pins U1-1 R3-1))))'
        with self.assertRaises(AutorouteError):
            dsn.stage_by_pins(bare, lambda n: True, strip_wiring=True)


class SplitClassesTest(unittest.TestCase):

    RANK = staticmethod(
        lambda n: 0 if n.startswith('LED') else (1 if n == 'TEMP_ALERT' else 2))

    def test_one_class_per_rank_rules_carried_verbatim(self):
        out, stats = dsn.split_classes(MINI_DSN, self.RANK)
        self.assertEqual(stats['nets'], 4)
        self.assertEqual(stats['classes'], {'RANK_0': 2, 'RANK_1': 1,
                                            'RANK_2': 1})
        # The (circuit ...) rules live in every derived class, unchanged.
        self.assertEqual(out.count('(circuit'), 3)
        self.assertEqual(out.count('(width 125000)'), 3)
        self.assertIn('(class RANK_0', out)
        self.assertIn('"LED_BLUE"', out)

    def test_class_names_are_a_parameter(self):
        out, stats = dsn.split_classes(MINI_DSN, self.RANK,
                                       class_names={0: 'leds', 1: 'sense',
                                                    2: 'power_like'})
        self.assertEqual(sorted(stats['classes']),
                         ['leds', 'power_like', 'sense'])

    def test_a_constant_rank_is_refused(self):
        with self.assertRaises(AutorouteError):
            dsn.split_classes(MINI_DSN, lambda n: 7)

    def test_a_single_net_buckets_honestly_when_allowed(self):
        _, stats = dsn.split_classes(MINI_DSN, lambda n: 7,
                                     allow_degenerate=True)
        self.assertEqual(stats['classes'], {'RANK_7': 4})

    def test_two_source_classes_with_different_rules_are_not_flattened(self):
        two = MINI_DSN.replace(
            '(class kicad_default',
            '(class extra CAL_REF\n      (circuit\n        (rule (width 250000))))'
            '\n    (class kicad_default')
        with self.assertRaises(AutorouteError):
            dsn.split_classes(two, self.RANK)


class SessionNetsTest(unittest.TestCase):

    def test_names_quoted_and_bare_and_no_padstack_misattribution(self):
        nets = ses.session_nets(MINI_SES)
        self.assertEqual(sorted(nets), ['A B', 'LED_RED', 'XTAL_IN'])
        # The ported defect: a bare net name must not be read as the first
        # quoted padstack inside its body.
        self.assertNotIn('Via[0-2]_600:300_um', nets)

    def test_lengths_vias_and_segments(self):
        nets = ses.session_nets(MINI_SES)
        # A 3-4-5 path at 0.1 um units: 50000 -> 5.0 mm.
        self.assertAlmostEqual(nets['A B']['length_mm'], 5.0)
        self.assertEqual(nets['A B']['segments'], 1)
        self.assertAlmostEqual(nets['XTAL_IN']['length_mm'], 5.0)
        # Typed vias count too (the source matched only untyped).
        self.assertEqual(nets['A B']['vias'], 1)
        self.assertEqual(nets['LED_RED']['vias'], 1)

    def test_a_session_without_routes_is_empty_not_an_error(self):
        self.assertEqual(ses.session_nets('(resolution)'), {})


class SessionsDifferTest(unittest.TestCase):

    def test_loss_is_reported_with_gain_symmetrically(self):
        before = ses.session_nets(MINI_SES)
        after = {key: dict(value) for key, value in before.items()}
        del after['XTAL_IN']                                  # copper vanished
        after['A B']['length_mm'] += 4.0                      # copper gained
        after['A B']['vias'] += 1
        after['CAL_REF'] = {'length_mm': 1.0, 'vias': 0, 'segments': 1}
        diff = ses.sessions_differ(before, after)
        self.assertAlmostEqual(diff['gained']['A B'], 4.0)
        self.assertIn('XTAL_IN', diff['vanished_nets'])
        self.assertIn('CAL_REF', diff['new_nets'])
        self.assertEqual(diff['vias_delta'], {'A B': 1})

    def test_layout_noise_inside_the_tolerance_is_not_copper(self):
        before = {'N': {'length_mm': 10.0, 'vias': 2, 'segments': 3}}
        after = {'N': {'length_mm': 10.02, 'vias': 2, 'segments': 3}}
        diff = ses.sessions_differ(before, after)
        self.assertEqual(diff['gained'], {})
        self.assertEqual(diff['lost'], {})
        self.assertEqual(diff['vias_delta'], {})

    def test_a_via_delta_is_copper_moved(self):
        before = {'N': {'length_mm': 10.0, 'vias': 2, 'segments': 3}}
        after = {'N': {'length_mm': 10.0, 'vias': 3, 'segments': 3}}
        self.assertEqual(ses.sessions_differ(before, after)['vias_delta'],
                         {'N': 1})


class BoardsWithoutKicadTest(unittest.TestCase):
    """The engine side fails closed, with the engine itself kept out of the loop.

    Board operations run through a worker under KiCad's python; these tests mock
    the worker boundary (``env.kicad_python`` + ``subprocess.run`` /
    ``boards._run_worker``) so they run in the default tier.
    """

    def test_the_package_imports_without_kicad(self):
        # This module importing at all in the default tier is the test.
        self.assertTrue(hasattr(boards, 'import_ses'))
        self.assertTrue(hasattr(autoroute, 'AutorouteError'))

    def _worker_returns(self, payload):
        def fake(op, *args, **kwargs):
            return payload
        return fake

    def test_a_refused_worker_run_raises_with_its_message(self):
        run = mock.Mock(returncode=3, stdout='', stderr='ImportSpecctraSES '
                        'refused s.ses; the board was not saved')
        with mock.patch.object(boards.env, 'kicad_python', return_value='py'), \
                mock.patch.object(boards.subprocess, 'run', return_value=run):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / 'out.kicad_pcb'
                with self.assertRaises(AutorouteError) as caught:
                    boards.import_ses('b.kicad_pcb', 's.ses', out)
                self.assertIn('not saved', str(caught.exception))
                self.assertFalse(out.exists(), 'a refused import must not save')

    def test_a_worker_that_writes_no_result_is_an_error(self):
        run = mock.Mock(returncode=0, stdout='', stderr='')
        with mock.patch.object(boards.env, 'kicad_python', return_value='py'), \
                mock.patch.object(boards.subprocess, 'run', return_value=run):
            with self.assertRaises(AutorouteError):
                boards.unconnected_count('b.kicad_pcb')

    def test_the_result_travels_by_file_not_stdout(self):
        def fake_run(command, **kwargs):
            result_at = command.index('--result') + 1
            Path(command[result_at]).write_text(
                json.dumps({'unconnected': 7}), encoding='utf-8')
            return mock.Mock(returncode=0,
                             stdout='SWIG teardown warning noise', stderr='')
        with mock.patch.object(boards.env, 'kicad_python', return_value='py'), \
                mock.patch.object(boards.subprocess, 'run',
                                  side_effect=fake_run):
            self.assertEqual(boards.unconnected_count('b.kicad_pcb'), 7)

    def test_widen_below_refuses_a_net_without_a_class_width(self):
        reply = {'floor_by_net': {}, 'missing': ['LED_RED']}
        with mock.patch.object(boards, '_run_worker',
                               side_effect=self._worker_returns(reply)) as worker:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / 'out.kicad_pcb'
                with self.assertRaises(AutorouteError) as caught:
                    boards.widen_below('b.kicad_pcb', out)
        self.assertIn('LED_RED', str(caught.exception))
        self.assertEqual([c[0][0] for c in worker.call_args_list],
                         ['netclass-widths'],
                         'a refusal must happen before any widening is sent')

    def test_explicit_min_width_needs_no_netclasses(self):
        seen = {}

        def fake(op, *args, **kwargs):
            seen['plan'] = json.loads(Path(args[-1]).read_text
                                      (encoding='utf-8'))
            return {'widened': 1}
        with mock.patch.object(boards, '_run_worker', side_effect=fake):
            result = boards.widen_below('b.kicad_pcb', 'out.kicad_pcb',
                                        min_width_mm=0.125)
        self.assertEqual(seen['plan'], {'floor_nm': 125000})
        self.assertEqual(result['widened'], 1)

    def test_netclass_floors_pass_through_per_net(self):
        calls = []

        def fake(op, *args, **kwargs):
            calls.append(op)
            if op == 'netclass-widths':
                return {'floor_by_net': {'LED_RED': 125000, 'VUSB': 250000},
                        'missing': []}
            if op == 'widen':
                return {'widened': 2}
            raise AssertionError(op)
        with mock.patch.object(boards, '_run_worker', side_effect=fake):
            result = boards.widen_below('b.kicad_pcb', 'out.kicad_pcb')
        self.assertEqual(calls, ['netclass-widths', 'widen'])
        self.assertEqual(result['widened'], 2)

    def test_clean_dangling_removes_only_named_kinds(self):
        report = {'violations': [
            {'type': 'track_dangling', 'items': [{'uuid': '{AAA}'},
                                                 {'uuid': '{BBB}'}]},
            {'type': 'clearance', 'items': [{'uuid': '{CCC}'}]},
        ]}

        def fake_drc(board, outfile, cli=None, refill_zones=True):
            Path(outfile).write_text(json.dumps(report), encoding='utf-8')
            self.assertTrue(refill_zones, 'the default must not trust stale fills')
            return 0, '', ''
        removed = {}

        def fake_worker(op, *args, **kwargs):
            uuids = json.loads(Path(args[-1]).read_text(encoding='utf-8'))
            removed['uuids'] = uuids
            return {'removed': len(uuids), 'removed_vias': 0, 'out': str(args[1])}
        with mock.patch.object(boards.gate_module, 'run_drc',
                               side_effect=fake_drc), \
                mock.patch.object(boards, '_run_worker',
                                  side_effect=fake_worker):
            result = boards.clean_dangling_round('b.kicad_pcb', 'o.kicad_pcb')
        self.assertEqual(removed['uuids'], ['aaa', 'bbb'],
                         'clearance findings are not cleanup')
        self.assertEqual(result['findings'], 2)


class WorkerTest(unittest.TestCase):
    """The worker's own logic, with pcbnew faked at the import boundary."""

    def test_op_widen_moves_only_upward(self):
        from kicad_fusion.autoroute import worker

        low = mock.MagicMock()
        low.GetClass.return_value = 'PCB_TRACK'
        low.GetWidth.return_value = 93600
        low.GetLength.return_value = 5000000
        high = mock.MagicMock()
        high.GetClass.return_value = 'PCB_TRACK'
        high.GetWidth.return_value = 250000
        fake = mock.MagicMock()
        fake.LoadBoard.return_value.GetTracks.return_value = [low, high]
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / 'plan.json'
            plan.write_text(json.dumps({'floor_nm': 125000}), encoding='utf-8')
            with mock.patch.dict('sys.modules', {'pcbnew': fake}):
                result = worker.op_widen(['b.kicad_pcb',
                                          str(Path(tmp) / 'o.kicad_pcb'),
                                          str(plan)])
        low.SetWidth.assert_called_once_with(125000)
        high.SetWidth.assert_not_called()
        self.assertEqual(result['widened'], 1)
        self.assertAlmostEqual(result['length_mm'], 5.0)

    def test_op_import_refusal_is_an_exit_3_with_a_message(self):
        from kicad_fusion.autoroute import worker

        fake = mock.MagicMock()
        fake.LoadBoard.return_value.GetTracks.return_value = []
        fake.ImportSpecctraSES.return_value = False
        with tempfile.TemporaryDirectory() as tmp:
            result_path = Path(tmp) / 'result.json'
            with mock.patch.dict('sys.modules', {'pcbnew': fake}), \
                    mock.patch('sys.stderr'):
                code = worker.main(['import', '--result', str(result_path),
                                    'b.kicad_pcb', 's.ses',
                                    str(Path(tmp) / 'o.kicad_pcb')])
            self.assertEqual(code, 3)
            self.assertFalse(result_path.exists())
            fake.LoadBoard.return_value.Save.assert_not_called()


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        from kicad_fusion import env
        env.kicad_root()
    except Exception:
        return False
    return BLINK.is_file()


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the bridge for real')
class AutorouteOnBlinkTest(unittest.TestCase):
    """The bridge against a board the engine itself builds and routes.

    The acceptance spec has nothing in common with the ported tools' origin
    board: four nets, two layers, one netclass.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.outdir = Path(self._tmp.name)

    def _build_board(self):
        from kicad_fusion import cli
        with mock.patch('sys.stderr'):
            code = cli.main(['route', str(BLINK), '--outdir', str(self.outdir)])
        self.assertEqual(code, 0)
        return self.outdir / 'blink.kicad_pcb'

    def test_export_reports_what_the_router_was_given(self):
        board = self._build_board()
        stats = boards.export_dsn(board, self.outdir / 'board.dsn')
        self.assertGreaterEqual(stats['dsn_nets'], 4)
        self.assertGreater(stats['dsn_pins'], 10)
        self.assertEqual(stats['unconnected'], 0)
        # The staged rewrite works on the exported text itself.  The DSN merges
        # collinear tracks into polylines, so "(type route)" entries count
        # wires, not board tracks -- compare against the text, not the census.
        text = (self.outdir / 'board.dsn').read_text(encoding='utf-8')
        routed = text.count('(type route)')
        self.assertGreater(routed, 0)
        staged, stage_stats = dsn.stage_by_pins(text, lambda n: False)
        self.assertEqual(stage_stats['kept'], [])
        self.assertEqual(len(stage_stats['dropped']), stats['dsn_nets'])
        self.assertEqual(stage_stats['protected'], routed)

    def test_unconnected_count_and_clusters_agree_on_a_clean_board(self):
        board = self._build_board()
        self.assertEqual(boards.unconnected_count(board), 0)
        clusters = boards.net_clusters(board)
        self.assertTrue(all(c == 1 for c in clusters.values()), clusters)

    def test_widen_below_on_a_compliant_board_widens_nothing(self):
        board = self._build_board()
        result = boards.widen_below(board, self.outdir / 'wide.kicad_pcb',
                                    min_width_mm=0.125)
        self.assertEqual(result['widened'], 0)

    def test_clean_dangling_round_on_a_clean_board_removes_nothing(self):
        board = self._build_board()
        result = boards.clean_dangling_round(board,
                                             self.outdir / 'clean.kicad_pcb')
        self.assertEqual(result['findings'], 0)
        self.assertEqual(result['removed'], 0)

    def test_strip_copper_leaves_a_bare_board_with_its_pads(self):
        board = self._build_board()
        bare = self.outdir / 'bare.kicad_pcb'
        result = boards.strip_copper(board, bare)
        self.assertEqual(result['after']['tracks'], 0)
        self.assertEqual(result['after']['vias'], 0)
        self.assertEqual(result['after']['zones'], 0)
        self.assertGreater(result['removed_tracks'], 0)
        # Pads and their nets are the problem statement, not copper to remove.
        self.assertGreater(result['after']['netted_pads'], 0)
        self.assertGreater(result['unconnected'], 0)
        # The source stays the source.
        self.assertNotEqual(board.read_bytes(), bare.read_bytes())

    def test_strip_copper_refuses_to_overwrite_its_input(self):
        board = self._build_board()
        before = board.read_bytes()
        with self.assertRaises(AutorouteError):
            boards.strip_copper(board, board)
        self.assertEqual(board.read_bytes(), before)

    def test_measure_route_binds_the_report_to_the_board(self):
        board = self._build_board()
        from kicad_fusion.autoroute import measure
        result = measure.measure_route(board, board)
        self.assertEqual(result['engine_unconnected']['delta'], 0)
        self.assertEqual(result['drc_by_type'], {})


if __name__ == '__main__':
    unittest.main()
