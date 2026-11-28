"""Board check reports on the EPDP page: the tool's report, or a refusal -- never a guess.

The reports are written by the check tools themselves on invented boards; the
page model repeats them.  No KiCad, no browser.
"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import board_checks, workbench
from kicad_fusion.verify import fiducials, holes

from tests import feature_boards as fb
from tests.test_review_workbench import blob_of
from tests.test_review_workbench_inputs import Inputs

SOURCE = 'invented for this test'


class ReaderTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.board = self.dir / 'board.kicad_pcb'
        self.board.write_text(fb.board(
            fb.part('R1', 20, 10, 'top'), fb.part('R2', 20, 10, 'bottom'),
            *[fb.fiducial_graphic('F%d' % n, x, y) for n, (x, y) in enumerate(((3, 3), (37, 3), (3, 17)), 1)],
            fb.cutout_hole('H1', 30, 15, 1.6, name='D1.8HOLE')), encoding='utf-8')
        self.sha = hashlib.sha256(self.board.read_bytes()).hexdigest()
        self.rules = fiducials.rules_from(3, 1.0, 2.0, 0.5, SOURCE)

    def fiducial_report(self, exception=None):
        return fiducials.check(self.board, self.rules, exception)[1]

    def read(self, report, **options):
        return board_checks.read(json.dumps(report), 'report.json', **options)

    def test_the_fiducial_report_is_repeated_per_side_with_its_findings(self):
        model = self.read(self.fiducial_report(), board_sha256=self.sha)
        self.assertEqual((model['kind'], model['title'], model['verdict'], model['exit_code']),
                         ('fiducials_check', 'Fiducials for assembly', 'findings', 5))
        self.assertEqual([(row['label'], row['state']) for row in model['status']],
                         [('top', 'pass'), ('bottom', 'finding')])
        self.assertEqual(model['status'][0]['references'], ['F1', 'F3', 'F2'])
        self.assertEqual([(f['kind'], f['side']) for f in model['findings']], [('too_few', 'bottom')])
        self.assertEqual((model['rules_source'], model['rules']['required_per_side']), (SOURCE, 3))
        self.assertIsNone(model['exception'])

    def test_a_waived_side_is_shown_with_who_and_when(self):
        record = self.dir / 'exception.json'
        fiducials.write_exception(self.board, record, 'A. Owner', '2026-01-15', 'too narrow',
                                  ['bottom'])
        model = self.read(self.fiducial_report(record), board_sha256=self.sha)
        self.assertEqual((model['verdict'], model['exit_code']), ('waived', 0))
        bottom = model['status'][1]
        self.assertEqual(bottom['state'], 'waived')
        for text in ('waived by owner: fiducials on the panel', 'A. Owner', '2026-01-15'):
            self.assertIn(text, bottom['text'])
        self.assertEqual((model['exception']['authorized_by'], model['exception']['date'],
                          model['exception']['counts']), ('A. Owner', '2026-01-15', True))

    def test_a_waived_side_without_a_counting_exception_is_refused(self):
        record = self.dir / 'exception.json'
        fiducials.write_exception(self.board, record, 'A. Owner', '2026-01-15', 'too narrow')
        report = self.fiducial_report(record)
        for change in ({'exception': None}, {'exception': dict(report['exception'], counts=False)},
                       {'exception': dict(report['exception'], authorized_by=None)}):
            with self.assertRaisesRegex(ValueError, 'waived side without a counting exception'):
                self.read(dict(report, **change))

    def test_the_holes_report_lists_every_feature_and_finding(self):
        report = holes.check(self.board)[1]
        model = self.read(report, board_sha256=self.sha)
        self.assertEqual((model['title'], model['verdict']), ('Holes', 'findings'))
        self.assertEqual(model['counts']['outline_cutout'], 1)
        self.assertEqual([(f['kind'], f['diameter_mm'], f['reference'], f['in_drill_file'])
                          for f in model['features']], [('outline_cutout', 1.6, 'H1', False)])
        self.assertEqual([f['kind'] for f in model['findings']],
                         ['cutout_without_drill', 'diameter_contradicts_name'])
        self.assertIn('1.8 mm', model['findings'][1]['detail'])
        self.assertIn('1.6 mm', model['findings'][1]['detail'])

    def test_a_report_for_another_board_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'made for another board'):
            self.read(self.fiducial_report(), board_sha256='0' * 64)

    def test_a_report_that_contradicts_itself_is_refused(self):
        report = holes.check(self.board)[1]
        for change, message in (({'verdict': 'pass'}, 'contradicts its content'),
                                ({'exit_code': 0}, 'contradicts its verdict'),
                                ({'findings': []}, 'does not follow'),
                                ({'kind': 'something'}, 'this page knows'),
                                ({'findings': None}, 'lists no findings')):
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, message):
                    self.read(dict(report, **change))
        with self.assertRaisesRegex(ValueError, 'not a readable'):
            board_checks.read('{', 'report.json')

    def test_the_review_status_is_the_exit_code_in_the_review_s_words(self):
        fid, hole = self.fiducial_report(), holes.check(self.board)[1]
        self.assertEqual((fid['exit_code'], fid['status'], hole['exit_code'], hole['status']),
                         (5, 'failed', 5, 'failed'))
        model = self.read(hole, board_sha256=self.sha)
        self.assertEqual((model['review_status'], model['review_finding']),
                         ('failed', hole['finding']))
        for change, message in (({'status': 'passed'}, 'contradicts its exit code'),
                                ({'status': 'not_verified'}, 'contradicts its exit code'),
                                ({'finding': '  '}, 'without a finding sentence')):
            with self.subTest(change=change):
                with self.assertRaisesRegex(ValueError, message):
                    self.read(dict(hole, **change))
        # a report from before the tools stated it is shown, and says it states none
        old = {key: value for key, value in hole.items() if key not in ('status', 'finding')}
        self.assertIsNone(self.read(old)['review_status'])

    def test_a_report_bound_in_the_other_role_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'bound where a fiducials_check report belongs'):
            self.read(holes.check(self.board)[1], kind=board_checks.FIDUCIALS)


class PageTests(Inputs):

    def test_bound_reports_reach_the_page_blob_with_their_hashes(self):
        self.prepare()
        report = self.bind_all()['bound']
        self.assertEqual(set(report['holes_check']) >= {'verdict', 'exit_code', 'findings', 'summary'}, True)
        blob, prep = self.blob()
        checks = {check['kind']: check for check in blob['board_checks']}
        self.assertEqual(set(checks), {'fiducials_check', 'holes_check'})
        for name, kind in (('fiducials.json', 'fiducials_check'), ('holes.json', 'holes_check')):
            written = json.loads((self.root / 'spec' / name).read_text(encoding='utf-8'))
            self.assertTrue(checks[kind]['bound'])
            self.assertEqual((checks[kind]['verdict'], checks[kind]['exit_code'], checks[kind]['summary']),
                             (written['verdict'], written['exit_code'], written['summary']))
            self.assertEqual(len(checks[kind]['findings']), len(written['findings']))
        self.assertEqual(blob['hashes']['holes_check'],
                         hashlib.sha256((self.root / 'spec/holes.json').read_bytes()).hexdigest())
        html = (prep / workbench.PAGE_NAME).read_text(encoding='utf-8')
        self.assertIn('function buildBoardChecks()', html)

    def test_without_a_report_the_page_says_not_checked(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        blob, _prep = self.blob()
        self.assertEqual([(c['kind'], c['bound'], c['no_check']) for c in blob['board_checks']],
                         [('fiducials_check', False, board_checks.NO_CHECK),
                          ('holes_check', False, board_checks.NO_CHECK)])
        self.assertEqual((blob['hashes']['fiducial_check'], blob['hashes']['holes_check']), ('', ''))

    def test_a_report_made_for_another_board_is_refused_at_bind_and_at_build(self):
        self.prepare()
        self.bind_all()
        stale = json.loads((self.root / 'spec/holes.json').read_text(encoding='utf-8'))
        stale['board_sha256'] = '1' * 64
        (self.root / 'spec/holes.json').write_text(json.dumps(stale), encoding='utf-8')
        before = self.files()
        code, _out, err = self.run_main('--holes-check', 'spec/holes.json')
        self.assertEqual(code, 2)
        self.assertIn('made for another board', err)
        self.assertEqual(self.files(), before)
        # the edited file is a changed input: the build stops like for any other
        with self.assertRaises(ValueError):
            self.build()

    def test_the_command_binds_both_reports(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        code, out, _err = self.run_main('--fiducial-check', 'spec/fiducials.json',
                                        '--holes-check', 'spec/holes.json')
        self.assertEqual(code, 0)
        bound = json.loads(out)['bound']
        self.assertEqual((bound['fiducial_check']['role'], bound['holes_check']['role']),
                         ('fiducial_check', 'holes_check'))
        policy = self.policy()['page']
        self.assertEqual((policy['fiducial_check_role'], policy['holes_check_role']),
                         ('fiducial_check', 'holes_check'))


class GateCheckTests(Inputs):
    """A bound report is shown; registered with --gate-checks it also counts in the status."""

    ARGV = ('--fiducial-check', 'spec/fiducials.json', '--holes-check', 'spec/holes.json',
            '--gate-checks')

    def gate_status(self):
        prep = self.build()
        return {row['id']: row for row in json.loads((prep / 'gate-status.json').read_bytes())}

    def write_holes_with_a_finding(self):
        """The holes tool's own report of the bound board, with one finding stated in it."""
        report = holes.check(self.board_path())[1]
        report['findings'] = [{'id': 'HOLE-01', 'kind': 'cutout_without_drill', 'reference': 'H1',
                               'title': 'H1: the hole is a cut-out', 'statement': 'no drill'}]
        report.update(verdict='findings', exit_code=5, status='failed',
                      finding=report['summary'].replace('0 finding(s)', '1 finding(s)'))
        (self.root / 'spec/holes.json').write_text(json.dumps(report), encoding='utf-8')
        return report

    def test_without_the_option_a_bound_report_is_no_review_check(self):
        self.prepare()
        before = self.policy()['checks']
        result = self.bind_all()
        self.assertNotIn('checks_registered', result)
        self.assertEqual(self.policy()['checks'], before)
        self.assertEqual([g['id'] for g in self.policy()['gates']], ['G0', 'G2'])
        self.assertFalse([name for name in self.gate_status() if name.startswith('board_')])

    def test_the_option_registers_both_reports_and_their_result_reaches_the_status(self):
        self.prepare()
        self.write_holes_with_a_finding()
        workbench.bind(self.root, 'spec/spec.yaml')
        code, out, _err = self.run_main(*self.ARGV)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual([(row['id'], row['gate'], row['role'], row['added'], row['status'])
                          for row in result['checks_registered']],
                         [('board_fiducial-check', 'B0', 'fiducial_check', True, 'not_verified'),
                          ('board_holes-check', 'B0', 'holes_check', True, 'failed')])
        self.assertTrue(result['gate_added'])
        policy = self.policy()
        self.assertIn(board_checks.GATE, policy['gates'])
        self.assertEqual([(c['id'], c['mode'], c['role']) for c in policy['checks'][-2:]],
                         [('board_fiducial-check', 'reuse_evidence', 'fiducial_check'),
                          ('board_holes-check', 'reuse_evidence', 'holes_check')])
        # the check that was there before is still there, untouched
        self.assertEqual(policy['checks'][0]['id'], 'c1')
        rows = self.gate_status()
        self.assertEqual((rows['board_fiducial-check']['status'], rows['board_holes-check']['status']),
                         ('not_verified', 'failed'))
        self.assertIn('1 finding(s)', rows['board_holes-check']['finding'])
        self.assertIn('Not verified:', rows['board_fiducial-check']['finding'])

    def test_registering_twice_adds_nothing_twice(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        self.run_main(*self.ARGV)
        first = self.policy()
        code, out, _err = self.run_main(*self.ARGV)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual([row['added'] for row in result['checks_registered']], [False, False])
        self.assertFalse(result['gate_added'])
        self.assertEqual(self.policy(), first)

    def test_one_named_report_registers_one_check(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        code, out, _err = self.run_main('--holes-check', 'spec/holes.json', '--gate-checks')
        self.assertEqual(code, 0)
        self.assertEqual([row['id'] for row in json.loads(out)['checks_registered']],
                         ['board_holes-check'])
        self.assertEqual([c['id'] for c in self.policy()['checks']], ['c1', 'board_holes-check'])

    def test_refusals_exit_2_and_write_nothing(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        before = self.files()
        # the option names no report of its own
        code, _out, err = self.run_main('--decision-sheet', 'spec/sheet.md', '--gate-checks')
        self.assertEqual(code, 2)
        self.assertIn('--fiducial-check or --holes-check', err)
        self.assertEqual(self.files(), before)
        # a report written before the tools stated a review status
        old = json.loads((self.root / 'spec/holes.json').read_text(encoding='utf-8'))
        del old['status'], old['finding']
        (self.root / 'spec/holes.json').write_text(json.dumps(old), encoding='utf-8')
        code, _out, err = self.run_main('--holes-check', 'spec/holes.json', '--gate-checks')
        self.assertEqual(code, 2)
        self.assertIn('run the check again', err)
        self.assertEqual(self.files(), before)
        # ... which can still be bound to be shown
        self.assertEqual(self.run_main('--holes-check', 'spec/holes.json')[0], 0)

    def test_a_status_that_contradicts_the_report_is_refused(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        report = self.write_holes_with_a_finding()
        before = self.files()
        for change, message in (({'status': 'passed'}, 'contradicts its exit code'),
                                ({'finding': ''}, 'without a finding sentence')):
            with self.subTest(change=change):
                (self.root / 'spec/holes.json').write_text(json.dumps(dict(report, **change)),
                                                           encoding='utf-8')
                code, _out, err = self.run_main('--holes-check', 'spec/holes.json', '--gate-checks')
                self.assertEqual(code, 2)
                self.assertIn(message, err)
                self.assertEqual(self.files(), before)

    def test_a_registered_report_edited_to_pass_stops_the_build(self):
        self.prepare()
        report = self.write_holes_with_a_finding()
        workbench.bind(self.root, 'spec/spec.yaml', holes_check='spec/holes.json', gate_checks=True)
        (self.root / 'spec/holes.json').write_text(json.dumps(dict(report, status='passed')),
                                                   encoding='utf-8')
        # a changed input: the build stops, it does not show a pass
        with self.assertRaises(ValueError):
            self.build()


class PageAssetTests(unittest.TestCase):

    ASSETS = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review' / 'assets'

    def test_the_chat_pane_says_when_an_agent_is_not_connected(self):
        # The placeholder was replaced by the live chat (agent_chat.js); an agent the
        # server does not offer must still be labelled as not connected, never hidden.
        html = (self.ASSETS / 'agent_chat.html').read_text(encoding='utf-8')     # the shared chat panel
        script = (self.ASSETS / 'agent_chat.js').read_text(encoding='utf-8')
        self.assertIn('Claude (not connected)', html)
        self.assertIn('<div id="wb-chat-status" role="status">Connecting…</div>', html)
        self.assertIn("' (not connected)'", script)
        self.assertIn("'This provider is not connected'", script)

    def test_the_page_asks_the_schematic_viewer_for_a_readable_first_view(self):
        html = (self.ASSETS / 'workbench.html').read_text(encoding='utf-8')
        option = "<script>window.SCHEMATIC_REVIEW_OPTIONS={firstView:'read'};</script>"
        self.assertEqual(html.count(option), 1)
        self.assertLess(html.index(option), html.index('/*__WB_SCHEMATIC_LINE__*/'))
        viewer = (self.ASSETS / 'schematic_review.js').read_text(encoding='utf-8')
        # the viewer owns the logic: a remembered view wins, then the option, else the whole sheet
        self.assertIn("window.SCHEMATIC_REVIEW_OPTIONS?.firstView==='read'", viewer)
        self.assertIn('if(savedView){box=[...savedView.box];viewMode=savedView.viewMode;update();}\n'
                      '  else firstView();', viewer)
        self.assertIn('if(!firstRead){fit();return;}', viewer)
        review = (self.ASSETS / 'release_review.html').read_text(encoding='utf-8')
        self.assertNotIn('SCHEMATIC_REVIEW_OPTIONS', review)

    def test_a_waived_check_is_marked_as_the_owner_s(self):
        script = (self.ASSETS / 'workbench.js').read_text(encoding='utf-8')
        self.assertIn("waived:['owner','waived by owner']", script)
        self.assertIn("'confirmed by '+e.authorized_by+', '+e.date", script)


if __name__ == '__main__':
    unittest.main()
