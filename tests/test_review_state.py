"""Tests for the review workflow fold (``review/state.py``).

Ported from the predecessor repository's workflow-state tests; gates are
policy data here, so the tests supply them, and the honesty invariants -- an
ignored or missing check cannot close a gate, an all-passed review still
issues no release -- remain the behavior under test.
"""
import unittest

from kicad_fusion.review.state import describe

GATES = [{'id': 'G0', 'title': 'Source'}, {'id': 'G1', 'title': 'Parts'}, {'id': 'G2', 'title': 'CAD'}]


class WorkflowStateTests(unittest.TestCase):
    def test_missing_and_ignored_checks_cannot_close_a_gate(self):
        r = describe({}, [dict(id='one', gate='G1', status='ignored')], GATES)
        self.assertEqual([g['id'] for g in r['gates']], ['G0', 'G1', 'G2'])
        self.assertEqual(r['gates'][0]['status'], 'pending')
        self.assertNotEqual(r['gates'][1]['status'], 'passed')
        self.assertFalse(r['manufacturing_approved'])

    def test_blocked_and_pending_fold_correctly(self):
        rows = [dict(id='a', gate='G0', status='passed'),
                dict(id='b', gate='G1', status='blocked'),
                dict(id='c', gate='G1', status='passed'),
                dict(id='d', gate='G2', status='pending'),
                dict(id='e', gate='G2', status='passed')]
        r = describe({}, rows, GATES)
        self.assertEqual(r['gates'][0]['status'], 'passed')
        self.assertEqual(r['gates'][1]['status'], 'blocked')
        self.assertEqual(r['gates'][2]['status'], 'pending')
        self.assertEqual(r['gates'][2]['open_checks'], ['d'])
        self.assertEqual(r['next_gate'], 'G1')

    def test_partial_when_failed_without_blocked_or_pending(self):
        r = describe({}, [dict(id='a', gate='G0', status='failed'),
                          dict(id='b', gate='G0', status='passed')], GATES[:1])
        self.assertEqual(r['gates'][0]['status'], 'partial')

    def test_all_preparation_checks_passed_still_does_not_issue_a_release(self):
        r = describe({}, [dict(id=g['id'], gate=g['id'], status='passed') for g in GATES], GATES)
        self.assertIsNone(r['next_gate'])
        self.assertFalse(r['release_built'])
        self.assertIsNone(r['release_id'])
        self.assertFalse(r['manufacturing_approved'])
        self.assertEqual(r['purpose'], 'preparation_only')

    def test_issued_release_cannot_be_presented_as_preparation(self):
        with self.assertRaises(ValueError):
            describe({'release_id': 'R001'}, [], GATES)
        with self.assertRaises(ValueError):
            describe({'manufacturing_approved': True}, [], GATES)

    def test_source_hashes_and_automation_come_from_context(self):
        ctx = {'id': 'trial', 'inputs': {'board': {'sha256': 'b'}, 'schematic': {'sha256': 's'}},
               'automation': {'review_build': 'implemented'}}
        r = describe(ctx, [], GATES)
        self.assertEqual(r['source_hashes'], {'board': 'b', 'schematic': 's'})
        self.assertEqual(r['automation']['review_build'], 'implemented')
        self.assertEqual(r['remaining_integration'], [])


if __name__ == '__main__':
    unittest.main()
