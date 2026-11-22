"""Fiducials for assembly on invented boards: both sides, both forms, each clause with a control.

The numbers a test requires are the test's own (``RULES``): no manufacturer's
figure is written here or in the module under test.
"""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import fiducials

from tests import feature_boards as fb

SOURCE = 'invented for this test'


def rules(required=3, copper=1.0, mask=2.0, clear=1.0):
    return fiducials.rules_from(required, copper, mask, clear, SOURCE)


def three(side, form=fb.fiducial_graphic, prefix='F', **options):
    """Three fiducials of one side that are not on one line."""
    return [form(prefix + str(n), x, y, side, **options)
            for n, (x, y) in enumerate(((3, 3), (37, 3), (3, 17)), 1)]


class FiducialCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def board(self, *items):
        path = self.dir / 'board.kicad_pcb'
        path.write_text(fb.board(*items), encoding='utf-8')
        return path

    def kinds(self, report, side=None):
        return sorted(f['kind'] for f in report['findings'] if side is None or f['side'] == side)

    def statuses(self, report):
        return report['sides']['top']['status'], report['sides']['bottom']['status']


class RecognitionTests(FiducialCase):

    def test_copper_graphics_with_a_mask_opening_pass_on_both_sides(self):
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('top'), *three('bottom', prefix='G'))
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, report['verdict'], self.statuses(report)), (0, 'pass', ('pass', 'pass')))
        for side in ('top', 'bottom'):
            rows = report['sides'][side]['fiducials']
            self.assertEqual({row['recognised_by'] for row in rows},
                             {'copper graphic with mask opening'})
            self.assertEqual({(row['copper_diameter_mm'], row['mask_opening_mm']) for row in rows},
                             {(1.0, 2.0)})
        self.assertEqual({row['reference'] for row in report['sides']['bottom']['fiducials']},
                         {'G1', 'G2', 'G3'})

    def test_pads_of_a_fiducial_footprint_pass_on_both_sides(self):
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('top', fb.fiducial_pad), *three('bottom', fb.fiducial_pad, 'G'))
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.statuses(report)), (0, ('pass', 'pass')))
        row = report['sides']['top']['fiducials'][0]
        self.assertEqual((row['recognised_by'], row['copper_diameter_mm'], row['mask_opening_mm']),
                         ('fiducial footprint pad', 1.0, 2.0))

    def test_a_copper_circle_without_a_mask_opening_is_not_a_fiducial(self):
        board = self.board(fb.part('R1', 20, 10), *three('top', mask=0))
        code, report = fiducials.check(board, rules())
        self.assertEqual(report['sides']['top']['fiducials_found'], 0)
        self.assertEqual((code, self.kinds(report)), (5, ['too_few']))

    def test_a_side_without_placed_parts_needs_none(self):
        # top only: the bottom carries nothing, a through-hole part is not placed by the machine
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.through_part('J1', 30, 10),
                           *three('top'))
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.statuses(report)), (0, ('pass', 'not_required')))
        self.assertEqual(report['sides']['bottom']['placed_parts'], 0)

    def test_parts_that_are_not_placed_do_not_make_a_side_assembled(self):
        board = self.board(fb.part('R1', 20, 10, 'bottom', attr='smd dnp'),
                           fb.part('R2', 25, 10, 'bottom', attr='smd exclude_from_pos_files'))
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.statuses(report)), (0, ('not_required', 'not_required')))

    def test_a_footprint_named_fiducial_that_is_none_is_not_verified(self):
        named = fb.named_without_hole('FID9', 30, 15, name='FIDUCIAL_MARK')
        board = self.board(fb.part('R1', 20, 10), *three('top'), named)
        code, report = fiducials.check(board, rules())
        self.assertEqual(code, 6)
        self.assertEqual(report['not_verified'][0]['reference'], 'FID9')


class ClauseTests(FiducialCase):

    def test_missing_fiducials_are_a_finding_per_side_that_says_how_many(self):
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('top'), *three('bottom', prefix='G')[:1])
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.statuses(report)), (5, ('pass', 'finding')))
        self.assertEqual((self.kinds(report, 'bottom'), report['sides']['bottom']['missing']),
                         (['too_few'], 2))
        self.assertIn('2 missing', report['findings'][0]['statement'])
        self.assertIn(SOURCE, report['findings'][0]['statement'])

    def test_the_top_side_fails_alone_too(self):
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('bottom', prefix='G'))
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.statuses(report)), (5, ('finding', 'pass')))
        self.assertEqual(report['sides']['top']['missing'], 3)

    def test_copper_too_small_and_mask_too_small_are_findings_with_both_numbers(self):
        board = self.board(fb.part('R1', 20, 10), *three('top', copper=0.8, mask=1.5))
        code, report = fiducials.check(board, rules())
        self.assertEqual(code, 5)
        self.assertEqual(self.kinds(report), ['copper_diameter'] * 3 + ['mask_opening'] * 3 + ['too_few'])
        self.assertIn('0.8 mm', report['findings'][0]['statement'])
        self.assertIn('at least 1 mm', report['findings'][0]['statement'])
        # control: the same board against smaller stated numbers passes
        self.assertEqual(fiducials.check(board, rules(copper=0.8, mask=1.5))[0], 0)

    def test_copper_inside_the_keep_clear_is_a_finding_and_names_what(self):
        near = fb.track(3.9, 0.5, 3.9, 6)      # 0.9 mm from the centre, 0.3 mm from the dot's edge
        board = self.board(fb.part('R1', 20, 10), *three('top'), near)
        code, report = fiducials.check(board, rules(clear=0.5))
        self.assertEqual((code, self.kinds(report)), (5, ['keep_clear', 'too_few']))
        row = next(r for r in report['sides']['top']['fiducials'] if r['reference'] == 'F1')
        self.assertAlmostEqual(row['nearest_copper']['distance_mm'], 0.3, places=6)
        self.assertIn('track', row['nearest_copper']['what'])
        # control: the same track on the other side is not in the way
        board = self.board(fb.part('R1', 20, 10), *three('top'), fb.track(3.9, 0.5, 3.9, 6, 'B.Cu'))
        self.assertEqual(fiducials.check(board, rules(clear=0.5))[0], 0)

    def test_a_via_and_a_pad_count_as_other_copper(self):
        board = self.board(fb.part('R1', 20, 10), *three('top'), fb.via(3, 4.2, size=0.6))
        code, report = fiducials.check(board, rules(clear=0.5))
        row = next(r for r in report['sides']['top']['fiducials'] if r['reference'] == 'F1')
        self.assertAlmostEqual(row['nearest_copper']['distance_mm'], 0.4, places=6)
        self.assertIn('via', row['nearest_copper']['what'])
        self.assertEqual(code, 5)

    def test_a_fiducial_under_a_part_is_a_finding_only_on_the_same_side(self):
        board = self.board(fb.part('R1', 3, 3, 'top'), *three('top'))
        code, report = fiducials.check(board, rules(clear=0))
        self.assertIn('under_part', self.kinds(report))
        row = next(r for r in report['sides']['top']['fiducials'] if r['reference'] == 'F1')
        self.assertEqual(row['under'], [{'reference': 'R1', 'basis': 'courtyard'}])
        # control: the part on the other side does not cover it
        board = self.board(fb.part('R9', 20, 10), fb.part('R1', 3, 3, 'bottom'), *three('top'),
                           *three('bottom', prefix='G'))
        code, report = fiducials.check(board, rules(clear=0))
        self.assertNotIn('under_part', self.kinds(report, 'top'))
        self.assertIn('under_part', self.kinds(report, 'bottom'))

    def test_paste_on_a_fiducial_is_a_finding(self):
        board = self.board(fb.part('R1', 20, 10), *three('top', fb.fiducial_pad, paste=True))
        code, report = fiducials.check(board, rules())
        self.assertEqual(self.kinds(report), ['paste'] * 3 + ['too_few'])

    def test_three_fiducials_on_one_line_are_a_finding(self):
        line = [fb.fiducial_graphic('F%d' % n, x, 3) for n, x in enumerate((3, 20, 37), 1)]
        board = self.board(fb.part('R1', 20, 10), *line)
        code, report = fiducials.check(board, rules())
        self.assertEqual((code, self.kinds(report)), (5, ['collinear']))


class InputTests(FiducialCase):

    def test_without_the_stated_numbers_nothing_is_passed(self):
        board = self.board(fb.part('R1', 20, 10), *three('top'))
        code, report = fiducials.check(board)
        self.assertEqual((code, report['verdict'], self.statuses(report)),
                         (6, 'not_verified', ('not_verified', 'not_required')))
        self.assertEqual({row['clause'] for row in report['not_verified']},
                         {'required_per_side', 'copper_diameter', 'mask_opening', 'keep_clear'})

    def test_one_missing_number_leaves_only_its_clause_open(self):
        board = self.board(fb.part('R1', 20, 10), *three('top'))
        stated = fiducials.rules_from(3, 1.0, 2.0, None, SOURCE)
        code, report = fiducials.check(board, stated)
        self.assertEqual((code, [row['clause'] for row in report['not_verified']]), (6, ['keep_clear']))
        self.assertEqual(report['sides']['top']['fiducials'][0]['checks']['keep_clear'], 'not_verified')

    def test_a_number_without_its_source_is_refused(self):
        with self.assertRaisesRegex(fiducials.FiducialsError, 'source'):
            fiducials.rules_from(3, 1.0, 2.0, 1.0, None)
        with self.assertRaisesRegex(fiducials.FiducialsError, 'whole number'):
            fiducials.rules_from(2.5, None, None, None, SOURCE)

    def test_rules_may_come_from_a_file_and_the_command_line_wins(self):
        path = self.dir / 'rules.json'
        path.write_text(json.dumps({'required_per_side': 3, 'min_copper_diameter_mm': 1.0,
                                    'min_mask_opening_mm': 2.0, 'keep_clear_mm': 1.0,
                                    'source': 'a file'}), encoding='utf-8')
        stated = fiducials.rules_from(rules_file=path, required=4)
        self.assertEqual((stated['required_per_side'], stated['min_mask_opening_mm'], stated['source']),
                         (4, 2.0, 'a file'))
        path.write_text(json.dumps({'required': 3, 'source': 'x'}), encoding='utf-8')
        with self.assertRaisesRegex(fiducials.FiducialsError, 'unknown keys'):
            fiducials.rules_from(rules_file=path)

    def test_no_manufacturer_number_is_written_in_the_module(self):
        source = Path(fiducials.__file__).read_text(encoding='utf-8')
        code = source.split('"""', 2)[2]
        for key in fiducials.RULE_KEYS:
            self.assertNotRegex(code, r"%s['\"]?\s*[:=]\s*[0-9]" % key)


class ExceptionTests(FiducialCase):

    def bare(self):
        """Parts on both sides and no fiducial at all."""
        return self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'))

    def record(self, board, /, **changes):
        record = {'schema_version': 1, 'kind': fiducials.EXCEPTION_KIND,
                  'statement': 'Fiducials are provided on the production panel instead of on the board.',
                  'reason': 'the board is too narrow', 'authorized_by': 'A. Owner',
                  'date': '2026-01-15', 'sides': ['top', 'bottom'],
                  'board': {'file': board.name, 'sha256': hashlib.sha256(board.read_bytes()).hexdigest()}}
        record.update(changes)
        path = self.dir / 'exception.json'
        path.write_text(json.dumps(record), encoding='utf-8')
        return path

    def test_without_an_exception_the_bare_board_is_a_finding_on_both_sides(self):
        code, report = fiducials.check(self.bare(), rules())
        self.assertEqual((code, self.statuses(report), self.kinds(report)),
                         (5, ('finding', 'finding'), ['too_few', 'too_few']))

    def test_a_valid_record_waives_both_sides_and_always_says_who(self):
        board = self.bare()
        code, report = fiducials.check(board, rules(), self.record(board))
        self.assertEqual((code, report['verdict'], self.statuses(report)),
                         (0, 'waived', ('waived', 'waived')))
        for side in ('top', 'bottom'):
            statement = report['sides'][side]['statement']
            self.assertIn('waived by owner: fiducials on the panel', statement)
            self.assertIn('A. Owner', statement)
            self.assertIn('2026-01-15', statement)
            self.assertEqual([f['kind'] for f in report['sides'][side]['observations_not_counted']],
                             ['too_few'])
        self.assertIn('A. Owner', report['summary'])
        self.assertEqual((report['exception']['counts'], report['exception']['authorized_by']),
                         (True, 'A. Owner'))

    def test_a_side_that_passes_on_its_own_is_not_called_waived(self):
        # top has its three fiducials, bottom has none; the record covers both
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('top'))
        code, report = fiducials.check(board, rules(), self.record(board))
        self.assertEqual((code, report['verdict'], self.statuses(report)),
                         (0, 'waived', ('pass', 'waived')))
        self.assertNotIn('statement', report['sides']['top'])
        self.assertNotIn('observations_not_counted', report['sides']['top'])
        self.assertIn('top: pass (3 of 3 fiducials); bottom: waived (0 of 3 fiducials)',
                      report['summary'])
        # both sides in place: the record is there and nothing is waived
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
                           *three('top'), *three('bottom', prefix='G'))
        code, report = fiducials.check(board, rules(), self.record(board))
        self.assertEqual((code, report['verdict'], self.statuses(report)),
                         (0, 'pass', ('pass', 'pass')))
        self.assertNotIn('waived', report['summary'])
        self.assertTrue(report['exception']['counts'])

    def test_the_review_status_never_reads_passed_for_a_finding_or_an_open_clause(self):
        bare = self.bare()
        code, report = fiducials.check(bare, rules())
        self.assertEqual((code, report['status']), (5, 'failed'))
        self.assertEqual(report['finding'], report['summary'])
        code, report = fiducials.check(bare)
        self.assertEqual((code, report['status']), (6, 'not_verified'))
        self.assertIn('Not verified: the number of fiducials required', report['finding'])
        # a waiver is exit 0, and its sentence starts with the waiver, who and when
        code, report = fiducials.check(bare, rules(), self.record(bare))
        self.assertEqual((code, report['status']), (0, 'passed'))
        self.assertTrue(report['finding'].startswith(
            'Waived by owner: fiducials on the panel (A. Owner, 2026-01-15) '
            'for the top and bottom side'), report['finding'])
        # a record that does not count leaves the status failed
        code, report = fiducials.check(bare, rules(), self.record(bare, authorized_by=''))
        self.assertEqual((code, report['status']), (5, 'failed'))

    def test_a_record_for_one_side_leaves_the_other_side_failing(self):
        board = self.bare()
        code, report = fiducials.check(board, rules(), self.record(board, sides=['top']))
        self.assertEqual((code, self.statuses(report)), (5, ('waived', 'finding')))

    def test_a_record_without_a_person_a_date_or_a_reason_does_not_count(self):
        board = self.bare()
        for change in ({'authorized_by': ''}, {'authorized_by': '   '}, {'date': ''},
                       {'date': '2026-02-30'}, {'date': 'yesterday'}, {'reason': ''},
                       {'kind': 'something_else'}, {'board': {}}):
            with self.subTest(change=change):
                code, report = fiducials.check(board, rules(), self.record(board, **change))
                # the board is judged as if there were no record: its findings stand
                self.assertEqual((code, self.statuses(report)), (5, ('finding', 'finding')))
                self.assertFalse(report['exception']['counts'])
                self.assertTrue(report['exception']['gaps'])
                self.assertEqual([row['clause'] for row in report['not_verified']], ['exception'])

    def test_a_gap_in_the_record_is_not_verified_when_nothing_else_is_found(self):
        board = self.board(fb.part('R1', 20, 10), *three('top'))
        code, report = fiducials.check(board, rules(), self.record(board, authorized_by=''))
        self.assertEqual((code, report['verdict'], self.statuses(report)),
                         (6, 'not_verified', ('pass', 'not_required')))

    def test_a_record_for_other_board_bytes_is_a_finding(self):
        board = self.bare()
        record = self.record(board)
        board.write_text(board.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        code, report = fiducials.check(board, rules(), record)
        self.assertEqual((code, self.statuses(report)), (5, ('finding', 'finding')))
        self.assertIn('exception_for_other_board', self.kinds(report))
        self.assertFalse(report['exception']['counts'])

    def test_an_unreadable_record_is_a_tooling_failure(self):
        board = self.bare()
        path = self.dir / 'exception.json'
        path.write_text('{not json', encoding='utf-8')
        with self.assertRaises(fiducials.FiducialsError):
            fiducials.check(board, rules(), path)
        with self.assertRaises(fiducials.FiducialsError):
            fiducials.check(board, rules(), self.dir / 'absent.json')


class CommandTests(FiducialCase):

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fiducials.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_the_record_is_written_only_with_a_person_a_date_and_a_reason(self):
        board = self.board(fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'))
        target = self.dir / 'exception.json'
        full = ['--authorized-by', 'A. Owner', '--date', '2026-01-15', '--reason', 'too narrow']
        for drop in range(0, 6, 2):
            argv = full[:drop] + full[drop + 2:]
            code, _out, err = self.run_main('waive', board, '--out', target, *argv)
            self.assertEqual(code, 2, argv)
            self.assertFalse(target.exists())
        self.assertEqual(self.run_main('waive', board, '--out', target, '--authorized-by', 'A. Owner',
                                       '--date', '2026-13-01', '--reason', 'x')[0], 2)
        self.assertFalse(target.exists())
        code, _out, _err = self.run_main('waive', board, '--out', target, *full)
        self.assertEqual(code, 0)
        record = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual((record['kind'], record['authorized_by'], record['date'], record['sides']),
                         (fiducials.EXCEPTION_KIND, 'A. Owner', '2026-01-15', ['top', 'bottom']))
        self.assertEqual(record['board']['sha256'], hashlib.sha256(board.read_bytes()).hexdigest())
        # the record it wrote is the record the check accepts
        code, out, _err = self.run_main('check', board, '--required', 3, '--min-copper-mm', 1,
                                        '--min-mask-mm', 2, '--keep-clear-mm', 1, '--source', SOURCE,
                                        '--exception', target)
        self.assertEqual((code, json.loads(out)['verdict']), (0, 'waived'))
        # and it is never overwritten
        self.assertEqual(self.run_main('waive', board, '--out', target, *full)[0], 2)

    def test_the_check_changes_no_board_and_writes_only_its_report(self):
        board = self.board(fb.part('R1', 20, 10), *three('top'))
        before = board.read_bytes()
        target = self.dir / 'fiducials.json'
        code, _out, _err = self.run_main('check', board, '--required', 3, '--min-copper-mm', 1,
                                         '--min-mask-mm', 2, '--keep-clear-mm', 1, '--source', SOURCE,
                                         '--out', target)
        self.assertEqual((code, board.read_bytes()), (0, before))
        report = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual((report['kind'], report['exit_code'], report['inputs']['rules']['source']),
                         ('fiducials_check', 0, SOURCE))
        self.assertEqual(self.run_main('check', board, '--out', board)[0], 2)
        self.assertEqual(board.read_bytes(), before)

    def test_bad_input_is_exit_two(self):
        self.assertEqual(self.run_main('check', self.dir / 'absent.kicad_pcb')[0], 2)
        board = self.board(fb.part('R1', 20, 10))
        self.assertEqual(self.run_main('check', board, '--required', 3)[0], 2)   # no source


if __name__ == '__main__':
    unittest.main()
