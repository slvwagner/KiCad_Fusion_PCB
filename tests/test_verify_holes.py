"""The holes check on invented boards: every kind listed, each finding with its control."""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import holes

from tests import feature_boards as fb


class HolesCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def board(self, *items, **options):
        path = self.dir / 'board.kicad_pcb'
        path.write_text(fb.board(*items, **options), encoding='utf-8')
        return path

    def kinds(self, report):
        return sorted(finding['kind'] for finding in report['findings'])


class FeatureListTests(HolesCase):

    def test_every_kind_is_listed_with_diameter_layers_and_owner(self):
        board = self.board(fb.through_part('J1', 5, 5, drill=0.9),
                           fb.drilled_hole('H1', 12, 5, 3.2, name='HOLE_3.2MM'),
                           fb.cutout_hole('H2', 20, 5, 2.5, name='HOLE_2.5MM'),
                           fb.via(30, 5, drill=0.3), fb.board_circle(30, 14, 4.0))
        code, report = holes.check(board)
        rows = {(f['kind'], f['diameter_mm'], f['owner']['reference'] if f['owner'] else None)
                for f in report['features']}
        self.assertEqual(rows, {('plated_drill', 0.9, 'J1'), ('non_plated_drill', 3.2, 'H1'),
                                ('outline_cutout', 2.5, 'H2'), ('via', 0.3, None),
                                ('outline_cutout', 4.0, None)})
        self.assertEqual(report['counts'], {'plated_drill': 2, 'non_plated_drill': 1, 'via': 1,
                                            'outline_cutout': 2, 'in_drill_file': 4, 'total': 6})
        cutout = next(f for f in report['features'] if f['owner'] and f['owner']['reference'] == 'H2')
        self.assertEqual((cutout['layers'], cutout['in_drill_file'], cutout['at_mm']),
                         (['Edge.Cuts'], False, [20.0, 5.0]))
        self.assertEqual(cutout['owner']['footprint'], 'HOLE_2.5MM')
        self.assertEqual(report['board_sha256'], hashlib.sha256(board.read_bytes()).hexdigest())

    def test_a_round_board_is_an_outline_and_not_a_cutout(self):
        board = self.board(fb.through_part('J1', 5, 5), outline=fb.board_circle(5, 5, 30))
        code, report = holes.check(board)
        self.assertEqual(report['counts']['outline_cutout'], 0)
        self.assertEqual(code, 0)

    def test_a_board_without_holes_passes_with_an_empty_list(self):
        code, report = holes.check(self.board(fb.part('R1', 10, 10)))
        self.assertEqual((code, report['verdict'], report['features'], report['findings']),
                         (0, 'pass', [], []))


class FindingTests(HolesCase):

    def test_a_hole_that_is_only_a_cutout_is_a_finding(self):
        code, report = holes.check(self.board(fb.cutout_hole('H1', 10, 10, 3.0, name='HOLE_3.0MM')))
        self.assertEqual((code, self.kinds(report)), (5, ['cutout_without_drill']))
        finding = report['findings'][0]
        self.assertEqual((finding['reference'], finding['cutout_diameters_mm']), ('H1', [3.0]))
        self.assertIn('no drill file', finding['statement'])

    def test_control_the_same_hole_as_a_real_drill_is_no_finding(self):
        code, report = holes.check(self.board(fb.drilled_hole('H1', 10, 10, 3.0, name='HOLE_3.0MM')))
        self.assertEqual((code, report['findings']), (0, []))

    def test_a_diameter_that_contradicts_the_name_reports_both_numbers(self):
        board = self.board(fb.drilled_hole('H1', 10, 10, 2.6, name='D3.0HOLE', value='3.0MM_HOLE'))
        code, report = holes.check(board)
        self.assertEqual((code, self.kinds(report)), (5, ['diameter_contradicts_name']))
        finding = report['findings'][0]
        self.assertEqual((finding['stated_mm'], finding['measured_mm']), (3.0, [2.6]))
        self.assertEqual({item['stated_in'] for item in finding['stated']},
                         {'footprint name', 'value'})
        self.assertIn('not decided here', finding['statement'])

    def test_a_cutout_with_a_wrong_name_raises_both_findings(self):
        code, report = holes.check(self.board(fb.cutout_hole('H1', 10, 10, 1.6, name='D1.8HOLE')))
        self.assertEqual((code, self.kinds(report)),
                         (5, ['cutout_without_drill', 'diameter_contradicts_name']))
        self.assertEqual([finding['id'] for finding in report['findings']], ['HOLE-01', 'HOLE-02'])

    def test_control_within_tolerance_agrees_and_the_tolerance_is_an_input(self):
        board = self.board(fb.drilled_hole('H1', 10, 10, 3.005, name='HOLE_3.0MM'))
        self.assertEqual(holes.check(board)[0], 0)
        code, report = holes.check(board, tolerance_mm=0.001)
        self.assertEqual((code, self.kinds(report)), (5, ['diameter_contradicts_name']))
        self.assertEqual(report['inputs']['tolerance_mm'], 0.001)

    def test_a_diameter_in_the_name_of_a_part_that_is_not_a_hole_is_not_compared(self):
        # a round part's body diameter is not the diameter of its pin drills
        code, report = holes.check(self.board(fb.through_part('D1', 10, 10, drill=0.9,
                                                              name='LAMP_D5.0mm')))
        self.assertEqual((code, report['findings']), (0, []))

    def test_a_thread_size_is_not_read_as_a_diameter(self):
        self.assertEqual(holes.stated_diameters('MountingHole_3.2mm_M3_Pad'), [3.2])
        self.assertEqual(holes.stated_diameters('D1.8HOLE'), [1.8])
        self.assertEqual(holes.stated_diameters('1.8MM_HOLE'), [1.8])
        self.assertEqual(holes.stated_diameters('HOLE_M3'), [])
        self.assertEqual(holes.stated_diameters('CHIP_2PAD'), [])

    def test_a_footprint_named_as_a_hole_without_any_hole_is_a_finding(self):
        code, report = holes.check(self.board(fb.named_without_hole('H1', 10, 10)))
        self.assertEqual((code, self.kinds(report)), (5, ['hole_footprint_without_hole']))

    def test_the_word_for_a_hole_is_an_input(self):
        board = self.board(fb.drilled_hole('H1', 10, 10, 2.6, name='BOHRUNG_3.0MM', value='B'))
        self.assertEqual(holes.check(board)[0], 0)
        self.assertEqual(holes.check(board, hole_name_pattern='bohrung')[0], 5)

    def test_an_outline_graphic_in_a_footprint_that_is_no_circle_is_not_verified(self):
        slot = ('(footprint "SLOT" (layer "F.Cu") (at 10 10) (property "Reference" "S1" (at 0 0 0) '
                '(layer "F.SilkS")) (property "Value" "S" (at 0 0 0) (layer "F.Fab")) '
                '(fp_rect (start -2 -0.5) (end 2 0.5) (stroke (width 0.05) (type solid)) (fill no) '
                '(layer "Edge.Cuts")))')
        code, report = holes.check(self.board(slot))
        self.assertEqual((code, report['verdict']), (6, 'not_verified'))
        self.assertEqual(report['not_verified'][0]['reference'], 'S1')


class CommandTests(HolesCase):

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = holes.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_the_board_is_never_changed_and_the_report_goes_where_it_is_sent(self):
        board = self.board(fb.cutout_hole('H1', 10, 10, 1.6, name='D1.8HOLE'))
        before = board.read_bytes()
        target = self.dir / 'holes.json'
        code, out, _err = self.run_main(board, '--out', target)
        self.assertEqual(code, 5)
        self.assertEqual(board.read_bytes(), before)
        report = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual((report['kind'], report['exit_code'], report['board_changed']),
                         ('holes_check', 5, False))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ['board.kicad_pcb', 'holes.json'])

    def test_the_report_may_not_overwrite_the_board(self):
        board = self.board(fb.part('R1', 10, 10))
        before = board.read_bytes()
        code, _out, err = self.run_main(board, '--out', board)
        self.assertEqual(code, 2)
        self.assertEqual(board.read_bytes(), before)
        self.assertIn('input', err)

    def test_bad_input_is_exit_two(self):
        self.assertEqual(self.run_main(self.dir / 'absent.kicad_pcb')[0], 2)
        other = self.dir / 'other.kicad_pcb'
        other.write_text('(kicad_sch)', encoding='utf-8')
        self.assertEqual(self.run_main(other)[0], 2)
        self.assertEqual(self.run_main(self.board(), '--hole-name-pattern', '(')[0], 2)


if __name__ == '__main__':
    unittest.main()
