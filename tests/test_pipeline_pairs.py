"""The routing chain with differential pairs: order, protection, the guard, exit codes."""

import contextlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import inspect

from kicad_fusion.autoroute import (AutorouteError, bundle, campaign, contact_via, diffpair, links, loops,
                                    pipeline, pns, tuning)

# the real passes, captured before any test replaces them
REAL = {'pair': diffpair.route_pair, 'bundle': bundle.route, 'freerouting': campaign.route,
        'stitch': contact_via.stitch, 'native-links': pns.close, 'ripup': pns.rip_and_route,
        'maze': links.close, 'loops': loops.remove, 'shorten': pns.shorten, 'tune': tuning.match_pair}


def unwrapped(fn):
    """The pass under its telemetry decorator, whose own signature takes anything."""
    inner = getattr(fn, '__wrapped__', None)
    if inner is None and fn.__closure__:
        inner = inspect.getclosurevars(fn).nonlocals.get('fn')
    return inner or fn

def pads(ref, x, nets):
    rows = ''.join('    (pad "%d" smd rect (at 0 %s) (size 0.3 0.3) (layers "F.Cu") (net "%s"))\n' % (i + 1, i, net)
                   for i, net in enumerate(nets))
    return '  (footprint "C" (at %s 0) (property "Reference" "%s")\n%s  )\n' % (x, ref, rows)


NETS = ('A+', 'A-', 'B+', 'B-', 'OTHER')
HEAD = ('(kicad_pcb (version 20240108) (generator "t")\n  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n'
        + pads('J1', -50, NETS) + pads('J2', 90, NETS))
OTHER = '  (segment (start 30 30) (end 40 30) (width 0.2) (layer "F.Cu") (net "OTHER") (uuid "o1"))\n'


def seg(net, a, b, uuid, layer='F.Cu', width=0.2):
    return ('  (segment (start %s %s) (end %s %s) (width %s) (layer "%s") (net "%s") (uuid "%s"))\n'
            % (a[0], a[1], b[0], b[1], width, layer, net, uuid))


def board_text(*segments):
    return HEAD + ''.join(segments) + OTHER + ')'


PAIR = (seg('A+', (0, 0), (20, 0), 'p1'), seg('A-', (0, 0.45), (20, 0.45), 'n1'))


class ProfileTests(unittest.TestCase):
    def load(self, profile):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'p.json'
            path.write_text(json.dumps(profile), encoding='utf-8')
            return campaign.load_profile(path, chain=True)

    def test_the_pair_keys_are_known_and_a_typo_is_not(self):
        self.load({'diff_pairs': {'nets': ['A+']}, 'length_match': {'max_skew_mm': 0.1}, 'protected_nets': ['X']})
        with self.assertRaisesRegex(AutorouteError, 'unknown routing-profile keys: diff_pair'):
            self.load({'diff_pair': {'nets': ['A+']}})

    def test_an_empty_profile_plans_nothing(self):
        self.assertEqual(pipeline.plan({}), {'pairs': [], 'jobs': None, 'match': None, 'protected': []})

    def test_a_good_profile_names_each_pair_once(self):
        todo = pipeline.plan({'diff_pairs': {'nets': ['A+', 'LINK_DN1'], 'jobs': 2},
                              'length_match': {'max_skew_mm': 0.1, 'max_coupled_span_mm': 4}})
        self.assertEqual(todo['pairs'], [('A+', 'A-'), ('LINK_DN1', 'LINK_DP1')])
        self.assertEqual((todo['jobs'], todo['match']['max_skew_mm']), (2, 0.1))

    def test_bad_combinations_stop_before_any_step(self):
        bad = [{'length_match': {}},                                         # no skew limit
               {'length_match': {'max_skew_mm': 0}, 'diff_pairs': {'nets': ['A+']}},
               {'length_match': {'max_skew_mm': True}, 'diff_pairs': {'nets': ['A+']}},
               {'length_match': {'max_skew_mm': 0.1}},                       # nothing to match
               {'length_match': {'max_skew_mm': 0.1}, 'protected_nets': ['A+']},   # half a pair
               {'length_match': {'max_skew_mm': 0.1, 'skew': 1}, 'diff_pairs': {'nets': ['A+']}},
               {'length_match': {'max_skew_mm': 0.1, 'max_coupled_span_mm': -1}, 'diff_pairs': {'nets': ['A+']}},
               {'diff_pairs': {'nets': ['GND']}},                             # no partner by name
               {'diff_pairs': {'nets': ['A+', 'A-']}},                        # one pair named twice
               {'diff_pairs': {'net': ['A+']}},                               # unknown sub-key
               {'diff_pairs': {'nets': ['A+']}, 'protect_existing': False},
               {'protected_nets': ['X'], 'protect_existing': False},
               {'protected_nets': [1]},
               {'protected_nets': 'USB_D+'},                                 # a string, not a list
               {'protected_nets': ['']},
               {'diff_pairs': {'nets': ['A+']}, 'protected_nets': ['A-']}]   # one pair, two owners
        for profile in bad:
            with self.assertRaises(AutorouteError, msg=profile):
                pipeline.plan(profile)

    def test_a_net_the_board_does_not_have_is_refused_not_ignored(self):
        todo = pipeline.plan({'diff_pairs': {'nets': ['A+']}, 'protected_nets': ['OTHER']})
        pipeline.check_nets(todo, {'A+': [], 'A-': [], 'OTHER': []})
        with self.assertRaisesRegex(AutorouteError, 'does not have: A-'):
            pipeline.check_nets(todo, {'A+': [], 'OTHER': []})        # the partner is missing
        misspelt = pipeline.plan({'protected_nets': ['OTHR']})
        with self.assertRaisesRegex(AutorouteError, 'OTHR'):
            pipeline.check_nets(misspelt, {'OTHER': []})

    def test_only_the_chain_may_load_the_pair_keys(self):
        for key, value in (('diff_pairs', {'nets': ['A+']}), ('protected_nets', ['X']),
                           ('length_match', {'max_skew_mm': 0.1})):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'p.json'
                path.write_text(json.dumps({key: value}), encoding='utf-8')
                campaign.load_profile(path, chain=True)
                with self.assertRaisesRegex(AutorouteError, 'only route-board honours'):
                    campaign.load_profile(path)

    def test_both_nets_of_a_pair_in_protected_nets_is_a_pair_to_match(self):
        self.assertEqual(pipeline.protected_pairs(['A-', 'X', 'A+', 'B+']), [('A-', 'A+')])
        pipeline.plan({'length_match': {'max_skew_mm': 0.1}, 'protected_nets': ['A+', 'A-']})


class SameCopperTests(unittest.TestCase):
    def copper(self, *segments):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'b.kicad_pcb'
            path.write_text(board_text(*segments), encoding='utf-8')
            return pipeline.protected_copper(path, {'A+', 'A-'})

    def setUp(self):
        self.base = self.copper(*PAIR)

    def test_only_protected_nets_are_read(self):
        self.assertEqual({o['net'] for o in self.base}, {'A+', 'A-'})

    def test_new_uuids_and_a_different_cut_are_the_same_copper(self):
        recut = self.copper(seg('A+', (0, 0), (7, 0), 'x1'), seg('A+', (7, 0), (20, 0), 'x2'),
                            seg('A-', (20, 0.45), (0, 0.45), 'x3'))
        self.assertTrue(pipeline.same_copper(self.base, recut))

    def test_a_shift_within_the_round_trip_tolerance_is_the_same(self):
        shifted = self.copper(seg('A+', (0, 0.0004), (20, 0.0004), 'p1'), PAIR[1])
        self.assertTrue(pipeline.same_copper(self.base, shifted))

    def test_every_real_change_is_seen(self):
        changes = {
            'moved 5 um': (seg('A+', (0, 0.005), (20, 0.005), 'p1'), PAIR[1]),
            'shortened': (seg('A+', (0, 0), (15, 0), 'p1'), PAIR[1]),
            'a net gone': (PAIR[1],),
            'extra stub': PAIR + (seg('A+', (20, 0), (20, 3), 'p2'),),
            'other layer': (seg('A+', (0, 0), (20, 0), 'p1', layer='B.Cu'), PAIR[1]),
            'other width': (seg('A+', (0, 0), (20, 0), 'p1', width=0.3), PAIR[1]),
            'detoured, same ends': (seg('A+', (0, 0), (10, -2), 'p1'), seg('A+', (10, -2), (20, 0), 'p2'), PAIR[1]),
        }
        for name, segments in changes.items():
            self.assertFalse(pipeline.same_copper(self.base, self.copper(*segments)), name)
            self.assertFalse(pipeline.same_copper(self.copper(*segments), self.base), name + ' (reversed)')

    def test_a_width_change_on_one_segment_is_seen_although_both_widths_occur(self):
        two = lambda w1, w2: self.copper(seg('A+', (0, 0), (10, 0), 'a', width=w1),
                                         seg('A+', (10, 0), (20, 0), 'b', width=w2), PAIR[1])
        self.assertTrue(pipeline.same_copper(two(0.2, 0.4), two(0.2, 0.4)))
        self.assertFalse(pipeline.same_copper(two(0.2, 0.4), two(0.4, 0.2)))     # swapped
        self.assertFalse(pipeline.same_copper(two(0.2, 0.4), two(0.2, 0.2)))     # one widened away

    def test_a_piece_missing_from_the_middle_is_seen(self):
        gap = self.copper(seg('A+', (0, 0), (9.9, 0), 'a'), seg('A+', (10.1, 0), (20, 0), 'b'), PAIR[1])
        self.assertFalse(pipeline.same_copper(self.base, gap))

    def test_vias_pair_off_by_position_size_drill_and_layer(self):
        def via(x=1.0, drill=0.3, layers=('F.Cu', 'B.Cu')):
            text = HEAD + ('  (via (at %s 0) (size 0.6) (drill %s) (layers %s) (net "A+") (uuid "v"))\n'
                           % (x, drill, ' '.join('"%s"' % layer for layer in layers))) + ')'
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'b.kicad_pcb'
                path.write_text(text, encoding='utf-8')
                return pipeline.protected_copper(path, {'A+'})       # through the real reader
        self.assertEqual(len(via()), 2)                               # one row per layer it spans
        self.assertTrue(pipeline.same_copper(via(), via(x=1.0004)))
        self.assertFalse(pipeline.same_copper(via(), via(x=1.01)))
        self.assertFalse(pipeline.same_copper(via(), via(drill=0.1)))
        self.assertFalse(pipeline.same_copper(via(), via(layers=('F.Cu', 'In1.Cu'))))
        self.assertFalse(pipeline.same_copper(via(), []))


class FilterTests(unittest.TestCase):
    def test_excluded_nets_leave_the_bundle_selection(self):
        pads = {n: [('J1', '1', 0, 0), ('J2', '1', 9, 9)] for n in ('A+', 'A-', 'B', 'C', 'D', 'E')}
        left = bundle.without_nets(pads, ['A+', 'A-'])
        self.assertEqual(sorted(left), ['B', 'C', 'D', 'E'])       # six with a pair: four stay a group
        self.assertEqual(bundle.without_nets(pads, ()), pads)

    def test_a_protected_net_is_never_the_general_routers_to_route(self):
        keep = campaign.stage_keep(None, {'A+', 'A-'})
        self.assertEqual([keep(n) for n in ('A+', 'A-', 'B')], [False, False, True])
        staged = campaign.stage_keep([r'A.', 'B'], {'A+'})
        self.assertEqual([staged(n) for n in ('A+', 'A-', 'B', 'C')], [False, True, True, False])
        self.assertTrue(campaign.stage_keep(None)('A+'))            # nothing protected: as before

    def test_the_cleanup_keeps_protected_copper_by_the_candidates_own_uuids(self):
        objects = [{'kind': 'wire', 'net': 'A+', 'uuid': 'new1'}, {'kind': 'via', 'net': 'A-', 'uuid': 'new2'},
                   {'kind': 'wire', 'net': 'B', 'uuid': 'new3'}, {'kind': 'pad', 'net': 'A+', 'uuid': 'pad'}]
        self.assertEqual(campaign.protected_uuids(objects, {'A+', 'A-'}), {'new1', 'new2'})

    def test_the_router_never_shoves_a_protected_net(self):
        tracked = ['A+', 'A-', 'B', 'C', 'GND']
        self.assertEqual(pns.movable_nets(tracked, {'GND'}, 'B', {'A+', 'A-'}), ['C'])
        self.assertEqual(pns.movable_nets(tracked, {'GND'}, 'B'), ['A+', 'A-', 'C'])

    def test_the_shortener_leaves_protected_detours_and_keeps_the_order(self):
        detours = [{'net': 'A+'}, {'net': 'C'}, {'net': 'B'}, {'net': 'C'}]
        self.assertEqual(pns.shorten_targets(detours, None, {'A+'}), ['C', 'B'])
        self.assertEqual(pns.shorten_targets(detours), ['A+', 'C', 'B'])
        self.assertEqual(pns.shorten_targets(detours, ['B', 'A+'], {'A+'}), ['B'])

    def test_loops_on_protected_nets_are_not_cut(self):
        found = [{'net': 'A+'}, {'net': 'B'}, {'net': 'B'}]
        self.assertEqual(loops.loop_nets(found, {'A+'}), ['B'])
        self.assertEqual(loops.loop_nets(found), ['A+', 'B'])

    def test_a_protected_net_is_refused_before_anything_is_deleted(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pns.boards, '_run_worker') as worker:
            board = Path(tmp) / 'b.kicad_pcb'             # the pass decorator hashes its input
            board.write_text(board_text(*PAIR), encoding='utf-8')
            with self.assertRaisesRegex(AutorouteError, 'protected'):
                pns.rip_and_route(board, Path(tmp) / 'w', Path(tmp) / 'o.kicad_pcb', {}, 'A+', protected=['A+'])
            with self.assertRaisesRegex(AutorouteError, 'protected'):
                pns.shorten_with_ripup(board, Path(tmp) / 'w2', Path(tmp) / 'o2.kicad_pcb', {}, 'A+',
                                       protected=['A+'])
            worker.assert_not_called()
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ['b.kicad_pcb'])   # nothing written


class ExitCodeTests(unittest.TestCase):
    def test_a_chain_without_pairs_is_judged_by_opens_as_before(self):
        self.assertEqual(pipeline.exit_code({'opens': 0}), 0)
        self.assertEqual(pipeline.exit_code({'opens': 2}), 5)

    def test_pairs_and_matches_are_part_of_the_verdict(self):
        coupled = {'status': 'coupled'}
        cases = [(0, [coupled], [{'status': 'matched'}], 0),
                 (0, [{'status': 'not_coupled'}], [], 5),
                 (0, [coupled], [{'status': 'not_matched'}], 5),
                 (0, [coupled], [{'status': 'pair_open'}], 5),
                 (0, [coupled], [{'status': 'not_verified'}], 6),
                 (3, [coupled], [{'status': 'not_verified'}], 6),            # 6 is not folded into 5
                 (0, [dict(coupled, unverified=True)], [{'status': 'matched'}], 6),   # routed, a clause unchecked
                 (0, [{'status': 'failed'}], [], 2),
                 (3, [coupled], [{'status': 'failed'}, {'status': 'not_verified'}], 2)]
        for opens, pairs, matches, want in cases:
            summary = {'opens': opens, 'pairs': pairs, 'length_match': matches}
            self.assertEqual(pipeline.exit_code(summary), want, summary)


class ChainTests(unittest.TestCase):
    """pipeline.run with every pass replaced by a recording stand-in."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = self.root / 'in' / 'b.kicad_pcb'
        self.board.parent.mkdir()
        self.board.write_text(board_text(), encoding='utf-8')
        self.calls = []
        self.opens = {'n': 4}

    def passing(self, name, text=None, verdict='improved', opens=None, code=0):
        """A pass that writes ``text`` (or its input) as its output board."""
        def fake(board, folder, out, *args, **kwargs):
            self.calls.append((name, args, kwargs))
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(text if text is not None else Path(board).read_text(encoding='utf-8'),
                                 encoding='utf-8')
            if opens is not None:
                self.opens['n'] = opens
            return code, {'verdict': verdict, 'output': {'path': str(out)}}
        return fake

    def refusing(self, name, verdict='refused', code=5):
        def fake(board, folder, out, *args, **kwargs):
            self.calls.append((name, args, kwargs))
            return code, {'verdict': verdict}
        return fake

    def run_chain(self, profile, fakes):
        def carry(previous, produced, folder):
            Path(folder).mkdir(parents=True, exist_ok=True)
            target = Path(folder) / Path(previous).name
            shutil.copyfile(produced, target)
            return target
        defaults = {'pair': self.refusing('pair'), 'bundle': self.refusing('bundle'),
                    'freerouting': self.refusing('freerouting'), 'stitch': self.refusing('stitch'),
                    'native-links': self.passing('native-links', opens=0),
                    'loops': self.refusing('loops'), 'shorten': self.refusing('shorten'),
                    'tune': self.refusing('tune', verdict='no_candidate_passed')}
        defaults.update({'ripup': self.refusing('ripup'), 'maze': self.refusing('maze')})
        open_nets = fakes.pop('open_nets', [])
        defaults.update(fakes)

        def fake_drc(board, report_path, **kwargs):
            rows = [{'items': [{'description': 'Pad 1 [%s] of J1' % net},
                               {'description': 'Pad 1 [%s] of J2' % net}]} for net in open_nets]
            Path(report_path).write_text(json.dumps({'unconnected_items': rows}), encoding='utf-8')
            return 5, '', ''
        with contextlib.ExitStack() as stack:
            enter = lambda target, **kw: stack.enter_context(mock.patch(target, **kw))
            enter('kicad_fusion.fab.gate.run_drc', side_effect=fake_drc)
            enter('kicad_fusion.autoroute.pipeline.pns.rip_and_route', side_effect=defaults['ripup'])
            enter('kicad_fusion.autoroute.links.close', side_effect=defaults['maze'])
            enter('kicad_fusion.autoroute.pipeline._carry', side_effect=carry)
            enter('kicad_fusion.autoroute.pipeline.boards.unconnected_count',
                  side_effect=lambda board: self.opens['n'])
            enter('kicad_fusion.autoroute.pipeline.boards.net_clusters',
                  return_value={'A+': 1, 'A-': 1, 'B+': 2, 'B-': 1})
            enter('kicad_fusion.autoroute.stack.ground_nets', return_value=['GND'])
            enter('kicad_fusion.autoroute.pipeline._route_pair', side_effect=defaults['pair'])
            enter('kicad_fusion.autoroute.bundle.route', side_effect=defaults['bundle'])
            enter('kicad_fusion.autoroute.pipeline.campaign.route', side_effect=defaults['freerouting'])
            enter('kicad_fusion.autoroute.pipeline.contact_via.stitch', side_effect=defaults['stitch'])
            enter('kicad_fusion.autoroute.pipeline.pns.close', side_effect=defaults['native-links'])
            enter('kicad_fusion.autoroute.pipeline.loops.remove', side_effect=defaults['loops'])
            enter('kicad_fusion.autoroute.pipeline.pns.shorten', side_effect=defaults['shorten'])
            enter('kicad_fusion.autoroute.tuning.match_pair', side_effect=defaults['tune'])
            return pipeline.run(self.board, self.root / 'work', profile, log=lambda line: None)

    def names(self):
        return [c[0] for c in self.calls]

    def test_without_pair_keys_every_pass_is_called_as_before(self):
        profile = {'note': 'plain'}
        summary = self.run_chain(profile, {})
        distro = {'distro': pns.DEFAULT_DISTRO}
        # the exact calls of the chain before pairs existed: same passes, same
        # positional arguments, same keywords, nothing added
        self.assertEqual(self.calls, [('bundle', (profile,), {}),
                                      ('freerouting', ({'note': 'plain', 'passes': 8},), {}),
                                      ('stitch', (), {'net': 'GND'}),
                                      ('native-links', (profile,), distro),
                                      ('loops', (), {}),
                                      ('shorten', (profile,), distro)])
        self.assertNotIn('pairs', summary)
        self.assertNotIn('length_match', summary)
        self.assertEqual([s['step'] for s in summary['steps']],
                         ['bundle', 'freerouting-8', 'stitch', 'native-links', 'remove-loops', 'shorten'])

    def test_pairs_go_first_and_matching_goes_last(self):
        profile = {'diff_pairs': {'nets': ['A+']}, 'length_match': {'max_skew_mm': 0.1, 'max_coupled_span_mm': 4}}
        summary = self.run_chain(profile, {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                          'tune': self.passing('tune', verdict='matched')})
        self.assertEqual(self.names(), ['pair', 'bundle', 'freerouting', 'stitch', 'native-links',
                                        'loops', 'shorten', 'tune'])
        tune = self.calls[-1]
        self.assertEqual(tune[1], (0.1,))
        self.assertEqual((tune[2]['net'], tune[2]['max_coupled_span_mm']), ('A+', 4))
        self.assertEqual(summary['pairs'], [{'net': 'A+', 'partner': 'A-', 'verdict': 'routed', 'status': 'coupled'}])
        self.assertEqual(summary['length_match'][0]['status'], 'matched')
        self.assertEqual(pipeline.exit_code(summary), 0)

    def test_an_accepted_pair_is_handed_to_every_later_pass(self):
        self.run_chain({'diff_pairs': {'nets': ['A+']}},
                       {'pair': self.passing('pair', board_text(*PAIR), 'routed')})
        got = {name: kwargs for name, _args, kwargs in self.calls}
        self.assertEqual(got['bundle']['exclude'], ['A+', 'A-'])
        for name in ('freerouting', 'native-links', 'loops', 'shorten'):
            self.assertEqual(got[name]['protected'], ['A+', 'A-'], name)

    def test_a_refused_pair_is_not_protected_and_is_a_finding(self):
        summary = self.run_chain({'diff_pairs': {'nets': ['A+']}}, {})
        for name, _args, kwargs in self.calls[1:]:
            self.assertNotIn('protected', kwargs, name)
        self.assertEqual(summary['pairs'][0]['status'], 'not_coupled')
        self.assertEqual(pipeline.exit_code(summary), 5)

    def test_a_pair_step_that_fails_as_tooling_is_exit_2(self):
        def crash(*a, **k):
            raise AutorouteError('the adapter failed')
        summary = self.run_chain({'diff_pairs': {'nets': ['A+']}}, {'pair': crash})
        self.assertEqual(summary['pairs'][0]['status'], 'failed')
        self.assertEqual(pipeline.exit_code(summary), 2)

    def test_a_pass_that_moved_protected_copper_is_not_carried(self):
        moved = board_text(seg('A+', (0, 0.005), (20, 0.005), 'p1'), PAIR[1])
        summary = self.run_chain({'diff_pairs': {'nets': ['A+']}},
                                 {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                  'native-links': self.passing('native-links', moved, opens=0)})
        step = next(s for s in summary['steps'] if s['step'] == 'native-links')
        self.assertEqual((step['verdict'], step['accepted']), ('protected_copper_changed', False))
        self.assertIn('pair', summary['output'])                 # the pair board is still the result
        self.assertNotIn('0.005', Path(summary['output']).read_text(encoding='utf-8'))

    def test_a_round_trip_sized_shift_is_carried(self):
        nudged = board_text(seg('A+', (0, 0.0004), (20, 0.0004), 'x9'), PAIR[1])
        summary = self.run_chain({'diff_pairs': {'nets': ['A+']}},
                                 {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                  'native-links': self.passing('native-links', nudged, opens=0)})
        step = next(s for s in summary['steps'] if s['step'] == 'native-links')
        self.assertTrue(step['accepted'])

    def test_already_matched_counts_although_nothing_is_written(self):
        profile = {'diff_pairs': {'nets': ['A+']}, 'length_match': {'max_skew_mm': 0.1}}
        summary = self.run_chain(profile, {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                          'tune': self.refusing('tune', 'already_matched', code=0)})
        self.assertEqual(summary['length_match'][0]['status'], 'matched')
        self.assertEqual(pipeline.exit_code(summary), 0)

    def test_an_unconfirmed_length_is_exit_6(self):
        profile = {'diff_pairs': {'nets': ['A+']}, 'length_match': {'max_skew_mm': 0.1}}
        summary = self.run_chain(profile, {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                          'tune': self.refusing('tune', 'not_verified', code=6)})
        self.assertEqual(pipeline.exit_code(summary), 6)

    def test_an_open_pair_is_not_tuned_and_is_a_finding(self):
        profile = {'length_match': {'max_skew_mm': 0.1}, 'protected_nets': ['B+', 'B-']}
        self.board.write_text(board_text(seg('B+', (0, 5), (9, 5), 'b1'), seg('B-', (0, 5.45), (20, 5.45), 'b2')),
                              encoding='utf-8')
        summary = self.run_chain(profile, {})
        self.assertNotIn('tune', self.names())
        self.assertEqual(summary['length_match'], [{'pair': ['B+', 'B-'], 'status': 'pair_open'}])
        self.assertEqual(pipeline.exit_code(summary), 5)

    def test_every_keyword_the_chain_sends_is_one_the_real_pass_takes(self):
        profile = {'diff_pairs': {'nets': ['A+'], 'jobs': 2},
                   'length_match': {'max_skew_mm': 0.1, 'max_coupled_span_mm': 4}}
        self.run_chain(profile, {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                 'native-links': self.refusing('native-links'),
                                 'tune': self.passing('tune', verdict='matched'), 'open_nets': ['OTHER']})
        self.run_chain(profile, {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                                 'native-links': self.refusing('native-links'), 'open_nets': ['A+']})
        self.assertEqual(set(self.names()), set(REAL))                # every pass was reached
        for name, args, kwargs in self.calls:
            try:
                inspect.signature(unwrapped(REAL[name])).bind('board', 'work', 'out', *args, **kwargs)
            except TypeError as error:
                self.fail('%s would not accept the chain\'s call: %s' % (name, error))

    def test_the_rip_up_never_gets_a_protected_net_and_is_told_which_are(self):
        self.run_chain({'diff_pairs': {'nets': ['A+']}},
                       {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                        'native-links': self.refusing('native-links'), 'open_nets': ['A+', 'OTHER', 'A-']})
        rips = [(args, kwargs) for name, args, kwargs in self.calls if name == 'ripup']
        self.assertEqual([args[1] for args, _k in rips], ['OTHER'])   # the open pair nets are not ripped
        self.assertEqual(rips[0][1]['protected'], ['A+', 'A-'])
        self.assertNotIn('maze', self.names())

    def test_when_only_protected_nets_are_open_the_maze_closer_is_told_to_skip_them(self):
        self.run_chain({'diff_pairs': {'nets': ['A+']}},
                       {'pair': self.passing('pair', board_text(*PAIR), 'routed'),
                        'native-links': self.refusing('native-links'), 'open_nets': ['A+']})
        self.assertNotIn('ripup', self.names())
        maze = next(kwargs for name, _a, kwargs in self.calls if name == 'maze')
        self.assertEqual(maze['protected'], ['A+', 'A-'])

    def test_pair_and_tuning_steps_have_a_report_the_review_can_publish(self):
        from kicad_fusion.review import playground
        self.assertIn('diffpair.json', playground.PASS_REPORTS)
        self.assertIn('tuning.json', playground.PASS_REPORTS)

    def test_a_page_that_cannot_be_updated_is_said_and_does_not_end_the_chain(self):
        with mock.patch('kicad_fusion.review.playground.promote', side_effect=ValueError('No pass report')), \
                mock.patch.object(self, 'run_chain', wraps=self.run_chain):
            real_run = pipeline.run
            with mock.patch.object(pipeline, 'run', side_effect=lambda b, w, p, **kw: real_run(
                    b, w, p, publish_root=self.root / 'page', **kw)):
                summary = self.run_chain({'diff_pairs': {'nets': ['A+']}},
                                         {'pair': self.passing('pair', board_text(*PAIR), 'routed')})
        pair_step = summary['steps'][0]
        self.assertTrue(pair_step['accepted'])
        self.assertIn('No pass report', pair_step['publish_error'])
        self.assertIn('shorten', [s['step'] for s in summary['steps']])    # the chain went on to its end

    def test_a_misspelt_net_stops_the_chain_before_any_pass(self):
        with self.assertRaisesRegex(AutorouteError, 'does not have: OTHR'):
            self.run_chain({'protected_nets': ['OTHR']}, {})
        self.assertEqual(self.calls, [])

    def test_bad_pair_keys_stop_the_chain_before_any_pass(self):
        with self.assertRaises(AutorouteError):
            self.run_chain({'length_match': {}}, {})
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
