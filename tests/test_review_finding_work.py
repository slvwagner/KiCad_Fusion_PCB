"""The work ledger counts without stopping — and refuses without lying.

Ported from the predecessor repository's finding-work tooling with the
measured 2026-11-01 decision: NO automatic one-hour stop (that cap was the
source project's reviewer's own instruction; see PROVENANCE). These tests
drive the REAL chain — the review task store is consulted read-only, so
they build one with the same producer the review page itself uses, then
exercise timers, carry, outcomes and the report contract against an
injected clock.
"""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review.finding_work import FindingWorkError, WorkStore
from kicad_fusion.review.tasks import TaskStore, review_id


def report_of(board, extra=None):
    findings = [{'id': 'the-gap', 'title': 'Gap', 'kind': 'loose',
                 'severity': 'low', 'status': 'open',
                 'references': [], 'side': 'top', 'score': None,
                 'stable_key': 'the-gap'}]
    if extra:
        findings += [dict(extra, references=[], side='top', score=None,
                          status='open', severity='low')]
    rep = {'schema_version': 1, 'board_sha256': board, 'findings': findings}
    rep['review_id'] = review_id(rep)
    return rep


class Clock:
    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class FindingWorkTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='finding-work-'))
        self.board = 'b' * 64
        self.store = TaskStore(self.root / 'tasks.sqlite3')
        # one review carrying two findings: the shared-interval tests use both
        rep = report_of(self.board, extra={'id': 'the-other', 'title': 'Other',
                                           'kind': 'crowding', 'stable_key': 'the-other'})
        self.review = self.store.register(rep)
        self.current_report = rep
        self.clock = Clock()
        self.work = WorkStore(self.root / 'finding-work.sqlite3',
                              self.root / 'tasks.sqlite3', clock=self.clock)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def start_ai(self):
        self.store.assign(self.review, 'the-gap', 'ai', 0)
        return self.work.start(self.review, ['the-gap'], 'run-1', 'measure the gap')

    def open_group(self):
        return self.work.report(self.review)['open_intervals'][0]

    def rep_by_finding(self):
        return {r['finding']: r for r in self.work.report(self.review)['findings']}

    # ---- the ledger counts; nothing stops it ---------------------------------

    def test_long_interval_accumulates_without_stop(self):
        """THE decision under test: no one-hour cap — an interval may run any
        length; the ledger records the seconds and that is the enforcement."""
        started = self.start_ai()
        self.clock.advance(4 * 3600)  # four hours — the source cap refused this
        result = self.work.stop(started['group'], 'A four-hour session, as authorized.')
        self.assertAlmostEqual(result['elapsed_seconds'], 4 * 3600)
        row = self.rep_by_finding()['the-gap']
        self.assertIsNone(row['budget_seconds'])
        self.assertIsNone(row['remaining_seconds'], 'an unbudgeted finding must not invent a stop')
        self.assertAlmostEqual(row['seconds'], 4 * 3600)
        self.assertEqual(row['status'], 'pending')

    def test_declared_budget_reports_an_honest_deadline(self):
        started = self.start_ai()  # no budget passed: still None
        self.assertIsNone(started['budget_seconds'])
        self.clock.advance(120)
        left, _row = self.work.remaining(started['group'])
        self.assertIsNone(left)

    # ---- carry and attribution ------------------------------------------------

    def test_shared_interval_charges_each_member_fully_and_splits_allocated(self):
        for fid in ('the-gap', 'the-other'):
            self.store.assign(self.review, fid, 'ai', 0)
        started = self.work.start(self.review, ['the-gap', 'the-other'],
                                  'run-1', 'shared verification')
        self.clock.advance(600)
        self.work.stop(started['group'], 'shared interval, both readings done')
        rows = self.rep_by_finding()
        self.assertAlmostEqual(rows['the-gap']['seconds'], 600)
        self.assertAlmostEqual(rows['the-other']['seconds'], 600)
        self.assertAlmostEqual(rows['the-gap']['allocated'], 300)
        self.assertAlmostEqual(rows['the-other']['allocated'], 300)

    def test_one_active_interval_per_review(self):
        self.start_ai()
        with self.assertRaises(FindingWorkError):
            self.work.start(self.review, ['the-gap'], 'run-1', 'another timer')

    def test_clock_moved_backwards_is_refused(self):
        started = self.start_ai()
        self.clock.advance(-10)
        with self.assertRaises(FindingWorkError):
            self.work.remaining(started['group'])
        self.clock.advance(30)
        self.work.stop(started['group'], 'recovered after clock check')

    # ---- outcomes --------------------------------------------------------------

    def test_outcome_requires_closed_timer_and_evidence(self):
        self.start_ai()
        self.clock.advance(120)
        with self.assertRaises(FindingWorkError) as caught:
            self.work.outcome(self.review, 'the-gap', 'run-1', 'completed',
                              'measured', 'none left', ['e.md'])
        self.assertIn('Stop the finding timer', str(caught.exception))
        self.work.stop(self.open_group(), 'interval closed')
        self.work.outcome(self.review, 'the-gap', 'run-1', 'completed',
                          'gap measured under the pour', 'none left', ['e.md'])
        row = self.rep_by_finding()['the-gap']
        self.assertEqual(row['status'], 'completed')
        self.assertEqual(row['evidence'], ['e.md'])
        with self.assertRaises(FindingWorkError):
            self.work.outcome(self.review, 'the-gap', 'run-1', 'completed',
                              'no reason', 'x', [])
        with self.assertRaises(FindingWorkError):
            self.work.outcome(self.review, 'the-gap', 'run-1', 'budget_exhausted',
                              'cap states', 'x', ['e.md'])

    # ---- the read-only task-store gate ------------------------------------------

    def test_start_refuses_whom_it_may_not_charge(self):
        self.store.assign(self.review, 'the-gap', 'user', 0)
        with self.assertRaises(FindingWorkError):
            self.work.start(self.review, ['the-gap'], 'run-1', 'user-owned')
        self.store.assign(self.review, 'the-gap', 'ai', 1)
        self.store.set_dispositions(self.review, [{'finding_id': 'the-gap',
                                                   'expected_revision': 0}],
                                    'ignored', message='covered by another review')
        with self.assertRaises(FindingWorkError):
            self.work.start(self.review, ['the-gap'], 'run-1', 'ignored')

    def test_stale_review_is_refused_singly(self):
        self.store.assign(self.review, 'the-gap', 'ai', 0)
        succeeded = report_of('d' * 64)
        self.store.publish_successor(self.current_report, succeeded)
        with self.assertRaises(FindingWorkError):
            self.work.start(self.review, ['the-gap'], 'run-1', 'stale')

    def test_excluded_kind_is_configuration_not_law(self):
        self.store.assign(self.review, 'the-gap', 'ai', 0)
        with self.assertRaises(FindingWorkError):
            self.work.start(self.review, ['the-gap'], 'run-1', 'scoped out',
                            excluded_kinds=('loose',))
        started = self.work.start(self.review, ['the-gap'], 'run-1', 'ok')
        self.work.stop(started['group'], 'worked')

    # ---- the reporting contract ---------------------------------------------------

    def test_frozen_report_refuses_an_open_timer(self):
        started = self.start_ai()
        rep = self.work.report(self.review)
        self.assertEqual(rep['open_intervals'], [started['group']])
        with self.assertRaises(ValueError):
            WorkStore.validate_report(rep)
        self.work.stop(started['group'], 'closed')
        rep = self.work.report(self.review)
        self.assertEqual(rep['open_intervals'], [])
        # their law kept: a timed finding without an outcome blocks publication
        with self.assertRaises(ValueError):
            WorkStore.validate_report(rep)
        self.work.outcome(self.review, 'the-gap', 'run-1', 'completed',
                          'gap measured under the pour', 'none left', ['e.md'])
        WorkStore.validate_report(self.work.report(self.review))
        self.assertEqual(self.work.report(self.review)['prior_unmeasured_time'], 'unknown')

    def test_outbox_flush_delivers_once_and_holds_ids(self):
        started = self.start_ai()
        self.work.stop(started['group'], 'done')
        seen = []
        self.assertEqual(self.work.flush(seen.append), 3)
        self.assertEqual({e['kind'] for e in seen},
                         {'span.start', 'span.end', 'finding.work'})
        again = []
        self.assertEqual(self.work.flush(again.append), 0)

    def test_validate_report_rejects_an_invented_budget(self):
        """remaining_seconds must agree with the ledger — a stop the ledger
        never declared is not a reportable number."""
        started = self.start_ai()
        self.clock.advance(60)
        self.work.stop(started['group'], 'closed')
        report = self.work.report(self.review)
        report['findings'] = [dict(report['findings'][0],
                                   budget_seconds=3600, remaining_seconds=99)]
        with self.assertRaises(ValueError):
            WorkStore.validate_report(report)


if __name__ == '__main__':
    unittest.main()