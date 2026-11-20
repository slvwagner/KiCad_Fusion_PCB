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
