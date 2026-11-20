"""The native ops wrapper: fills compared as multisets, nothing trusted unchecked."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, native_ops

BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (zone (net 1) (net_name "GND") (layer "F.Cu") (uuid "z1")
    (polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
    (filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 9 0) (xy 9 9)))
    (filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 9 0) (xy 9 9))))
  (zone (net 2) (net_name "+5V") (layer "B.Cu") (uuid "z2")
    (polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
    (filled_polygon (layer "B.Cu") (pts (xy 1 1) (xy 8 1) (xy 8 8))))
)'''


class FillComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.board = Path(tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def test_polygons_are_a_multiset_by_net_layer_and_points(self):
        polys = native_ops.filled_polygons(self.board)
        self.assertEqual(sum(polys.values()), 3)
        key = ('z1', 'GND', 'F.Cu', False, (('0', '0'), ('9', '0'), ('9', '9')))
        self.assertEqual(polys[key], 2)               # a duplicate counts twice

    def test_the_island_flag_and_zone_identity_are_compared(self):
        other = self.board.with_name('o.kicad_pcb')
        other.write_text(BOARD.replace('(filled_polygon (layer "B.Cu")', '(filled_polygon (layer "B.Cu") (island yes)'),
                         encoding='utf-8')
        self.assertNotEqual(native_ops.filled_polygons(self.board), native_ops.filled_polygons(other))
        other.write_text(BOARD.replace('"z2"', '"z3"'), encoding='utf-8')
        self.assertNotEqual(native_ops.filled_polygons(self.board), native_ops.filled_polygons(other))

    def test_one_moved_point_differs(self):
        other = self.board.with_name('o.kicad_pcb')
        other.write_text(BOARD.replace('(xy 8 8)', '(xy 8 8.0001)'), encoding='utf-8')
        self.assertNotEqual(native_ops.filled_polygons(self.board), native_ops.filled_polygons(other))

    def test_strip_removes_every_fill_and_keeps_the_outline(self):
        self.assertEqual(native_ops.strip_fills(self.board), 3)
        self.assertEqual(sum(native_ops.filled_polygons(self.board).values()), 0)
        text = self.board.read_text(encoding='utf-8')
        self.assertIn('polygon', text)
        self.assertIn('z2', text)


class JudgeTests(unittest.TestCase):
    """An equivalence run never agrees on nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cli = self.root / 'cli.kicad_pcb'
        self.native = self.root / 'native.kicad_pcb'
        self.cli.write_text(BOARD, encoding='utf-8')
        self.native.write_text(BOARD, encoding='utf-8')

    def result(self, cli_exit=5, cli_sha='filled', stripped='stripped'):
        return {'kicad_cli': {'exit': cli_exit, 'sha256': cli_sha},
                'input': {'stripped_sha256': stripped}}

    def test_same_fills_agree(self):
        self.assertEqual(native_ops.judge(self.result(), self.cli, self.native, 0)['status'], 'agrees')

    def test_a_kicad_cli_failure_is_not_verified(self):
        verdict = native_ops.judge(self.result(cli_exit=3), self.cli, self.native, 0)
        self.assertEqual(verdict['status'], 'not_verified')

    def test_an_unsaved_kicad_cli_board_is_not_verified(self):
        verdict = native_ops.judge(self.result(cli_sha='same', stripped='same'), self.cli, self.native, 0)
        self.assertEqual(verdict['status'], 'not_verified')

    def test_nothing_filled_on_either_side_is_not_verified(self):
        native_ops.strip_fills(self.cli)
        native_ops.strip_fills(self.native)
        verdict = native_ops.judge(self.result(), self.cli, self.native, 0)
        self.assertEqual((verdict['status'], verdict['reason']),
                         ('not_verified', 'no filled polygon on either side'))

    def test_different_fills_differ(self):
        self.native.write_text(BOARD.replace('(xy 8 8)', '(xy 8 7)'), encoding='utf-8')
        verdict = native_ops.judge(self.result(), self.cli, self.native, 0)
        self.assertEqual((verdict['status'], verdict['only_cli'], verdict['only_native']), ('differs', 1, 1))

    def test_the_work_folder_may_not_touch_the_project(self):
        project = self.root / 'proj'
        project.mkdir()
        board = project / 'b.kicad_pcb'
        board.write_text(BOARD, encoding='utf-8')
        for work in (project, self.root, project / 'inside'):
            with self.assertRaisesRegex(AutorouteError, 'must not be'):
                native_ops.fill_equivalence(board, work)
        self.assertTrue(board.is_file())

    def test_a_foreign_work_folder_is_not_deleted(self):
        board = self.root / 'proj' / 'b.kicad_pcb'
        board.parent.mkdir()
        board.write_text(BOARD, encoding='utf-8')
        work = self.root / 'other'
        work.mkdir()
        (work / 'keep.txt').write_text('mine', encoding='utf-8')
        with self.assertRaisesRegex(AutorouteError, 'not empty'):
            native_ops.fill_equivalence(board, work)
        self.assertTrue((work / 'keep.txt').is_file())

    def test_main_maps_outcomes_to_the_exit_contract(self):
        for status, code in (('agrees', 0), ('differs', 5), ('not_verified', 6)):
            with mock.patch.object(native_ops, 'fill_equivalence', return_value={'status': status}):
                self.assertEqual(native_ops.main(['fill-equivalence', 'b', 'w']), code)
        with mock.patch.object(native_ops, 'fill_equivalence', side_effect=OSError('disk')):
            self.assertEqual(native_ops.main(['fill-equivalence', 'b', 'w']), 2)


class CheckComparisonTests(unittest.TestCase):
    """The native candidate check against the gates' three engine calls."""

    def drc(self, *rows):
        violations = [{'type': t, 'severity': 'error', 'description': d,
                       'items': [{'description': i, 'pos': {'x': x, 'y': 0.0}} for i in items]}
                      for t, d, items, x in rows if t != 'unconnected_items']
        opens = [{'type': t, 'severity': 'error', 'description': d,
                  'items': [{'description': i, 'pos': {'x': x, 'y': 0.0}} for i in items]}
                 for t, d, items, x in rows if t == 'unconnected_items']
        return {'date': 'different every run', 'source': 'b.kicad_pcb',
                'violations': violations, 'unconnected_items': opens}

    ROWS = (('clearance', 'Clearance violation', ['Track [A]', 'Pad 1 [B]'], 1.0),
            ('clearance', 'Clearance violation', ['Track [A]', 'Pad 1 [B]'], 1.0),      # a real duplicate
            ('unconnected_items', 'Missing connection', ['Pad 1 [C]', 'Pad 2 [C]'], 5.0))

    def side(self, rows=None, unconnected=1, clusters=None):
        return {'unconnected': unconnected, 'clusters': clusters or {'A': 1, 'B': 1, 'C': 2},
                'drc': self.drc(*(self.ROWS if rows is None else rows))}

    def test_rows_are_a_multiset_and_ignore_date_and_order(self):
        rows = native_ops.drc_rows(self.side()['drc'])
        self.assertEqual(sum(rows.values()), 2)                       # violations; opens are compared by net
        self.assertEqual(max(rows.values()), 2)                       # the duplicate counts twice
        reordered = self.drc(*reversed(self.ROWS))
        reordered['date'] = 'another'
        self.assertEqual(native_ops.drc_rows(reordered), rows)
        self.assertEqual(sum(native_ops.drc_rows(None).values()), 0)

    def test_identical_answers_agree(self):
        verdict = native_ops.compare_checks(self.side(), self.side())
        self.assertEqual((verdict['status'], verdict['drc_rows'], verdict['open_rows']), ('agrees', [2, 2], [1, 1]))

    def test_which_items_an_open_row_names_does_not_matter_its_net_does(self):
        # KiCad names a different, equivalent item pair from run to run
        renamed = self.ROWS[:2] + (('unconnected_items', 'Missing connection',
                                    ['Track [C] on F.Cu, length 0.3 mm', 'Pad 2 [C]'], 7.5),)
        self.assertEqual(native_ops.compare_checks(self.side(), self.side(rows=renamed))['status'], 'agrees')
        self.assertEqual(native_ops.open_nets(self.side()['drc']), {('C',): 1})

    def test_each_answer_can_differ_alone(self):
        moved = (('clearance', 'Clearance violation', ['Track [A]', 'Pad 1 [B]'], 1.001),) + self.ROWS[1:]
        other_net = self.ROWS[:2] + (('unconnected_items', 'Missing connection', ['Pad 1 [B]', 'Pad 2 [B]'], 5.0),)
        cases = {'unconnected': self.side(unconnected=2),
                 'clusters': self.side(clusters={'A': 1, 'B': 1, 'C': 1}),
                 'drc': self.side(rows=moved),
                 'open_nets': self.side(rows=other_net)}
        for answer, other in cases.items():
            verdict = native_ops.compare_checks(self.side(), other)
            self.assertEqual(verdict['status'], 'differs', answer)
            self.assertEqual([k for k, same in verdict['same'].items() if not same], [answer])

    def test_one_duplicate_fewer_is_a_difference_although_the_types_match(self):
        verdict = native_ops.compare_checks(self.side(), self.side(rows=self.ROWS[1:]))
        self.assertEqual(verdict['status'], 'differs')
        self.assertEqual(verdict['only_reference'], {'clearance': 1})
        self.assertEqual(verdict['only_native'], {})

    def test_a_check_that_did_not_run_raises(self):
        with mock.patch.object(native_ops, 'run', return_value=(2, {'error': 'Board load failed'}, None)):
            with self.assertRaisesRegex(AutorouteError, 'Board load failed'):
                native_ops.check('b.kicad_pcb', 'out')
        with mock.patch.object(native_ops, 'run', return_value=(0, {'drc': {'path': 'no-such-file.json'}}, None)):
            with self.assertRaisesRegex(AutorouteError, 'native judge failed'):
                native_ops.check('b.kicad_pcb', 'out')

    def test_the_corpus_never_counts_a_failed_comparison_as_agreement(self):
        agrees = {'status': 'agrees', 'same': {}, 'unconnected': [1, 1], 'drc_rows': [3, 3],
                  'reference': {'seconds': 9.0}, 'native': {'seconds': 4.0}, 'input': {'sha256': 'x'}}
        differs = dict(agrees, status='differs', only_native={'clearance': 1})

        def fake(board, work, timeout, root):
            if board == 'broken':
                raise AutorouteError('native judge failed')
            return differs if board == 'odd' else agrees
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(native_ops, 'judge_equivalence', side_effect=fake):
            result = native_ops.judge_corpus(['a', 'broken', 'b'], Path(tmp) / 'w')
            self.assertEqual((result['boards'], result['agree'], result['differ'], result['failed']), (3, 2, 0, 1))
            self.assertEqual((result['reference_s'], result['native_s']), (18.0, 8.0))
            self.assertEqual(native_ops.main(['judge-corpus', str(Path(tmp) / 'w1'), 'a', 'b']), 0)
            self.assertEqual(native_ops.main(['judge-corpus', str(Path(tmp) / 'w2'), 'a', 'broken']), 6)
            self.assertEqual(native_ops.main(['judge-corpus', str(Path(tmp) / 'w3'), 'a', 'odd', 'broken']), 5)


class BinaryTests(unittest.TestCase):
    def test_a_changed_ops_binary_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp) / 'build' / 'qa' / 'tools'
            (build / 'pns').mkdir(parents=True)
            (build / 'pcbnew_tools').mkdir(parents=True)
            router = build / 'pns' / 'pns_route_probe.exe'
            router.write_bytes(b'r')
            (build / 'pcbnew_tools' / 'kfr_native_ops.exe').write_bytes(b'not the recorded build')
            with mock.patch('kicad_fusion.autoroute.pns_windows.native_binary',
                            return_value=(router, [])):
                with self.assertRaisesRegex(AutorouteError, 'changed since it was recorded'):
                    native_ops.binary()

    def test_existing_outputs_are_refused_before_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'in' / 'b.kicad_pcb'
            board.parent.mkdir()
            board.write_text(BOARD, encoding='utf-8')
            out = Path(tmp) / 'out'
            out.mkdir()
            (out / 'report.json').write_text('{}', encoding='utf-8')
            with mock.patch.object(native_ops, 'binary') as binary:
                with self.assertRaisesRegex(AutorouteError, 'output exists'):
                    native_ops.fill(board, out)
                binary.assert_not_called()


if __name__ == '__main__':
    unittest.main()
