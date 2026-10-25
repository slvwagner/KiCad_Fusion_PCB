"""Tests for the successor-review transfer (``review/transfer.py``).

Ported from the predecessor repository's transfer tests; the report-side
``equivalence_rules`` / ``equivalent_defaults`` fields replace the source
project's hardcoded kind-upgrading rules, and the tests carry them explicitly.
"""
import copy, unittest

from kicad_fusion.review.tasks import TaskStore, Conflict, review_id
from kicad_fusion.review.transfer import mapping
from tests.test_review_tasks import StoreTests, report


class TransferTests(unittest.TestCase):
    setUp = StoreTests.__dict__['setUp']
    tearDown = StoreTests.__dict__['tearDown']

    def successor(self, changed=False, removed=False):
        r = report('b' * 64)
        if changed:
            r['findings'][0]['score'] = 59.5
        if removed:
            r['findings'] = [f for f in r['findings'] if f['id'] != 'body-A-B']
        r['review_id'] = review_id(r)
        return r

    def row(self, key, f):
        return next(t for t in self.store.list(key)['tasks'] if t['id'] == f)

    def test_body_gap_to_model_review_preserves_owner_but_not_outdated_ignore(self):
        old = report()
        old['findings'][0] = dict(id='body_proximity-C52-U11', kind='body_proximity',
                                  references=['C52', 'U11'], status='open', title='C52 / U11')
        old['review_id'] = review_id(old)
        key = self.store.register(old)
        self.store.assign(key, 'body_proximity-C52-U11', 'ai', 0)
        self.store.set_dispositions(key, [dict(finding_id='body_proximity-C52-U11', expected_revision=0)],
                                    'ignored', 'Old model spacing')
        new = copy.deepcopy(old)
        new['findings'][0].update(kind='body_model_review', source_finding_kind='body_proximity', gap_mm=.8)
        new['review_id'] = review_id(new)
        self.store.publish_successor(old, new)
        t = self.row(new['review_id'], 'body_proximity-C52-U11')
        self.assertEqual(t['owner'], 'ai')
        self.assertEqual(t['disposition'], 'active')
        self.assertEqual(t['ignore_message'], 'Old model spacing')

    def test_equivalent_outline_metadata_keeps_ignore_message(self):
        self.store.set_dispositions(self.key, [dict(finding_id='body-A-B', expected_revision=0)],
                                    'ignored', 'Physical check retained')
        target = self.successor()
        f = next(f for f in target['findings'] if f['id'] == 'body-A-B')
        f.update(source_finding_kind='body_overlap', gap_basis='source_documentation_outline',
                 documentation_gap_mm=None)
        target['equivalence_rules'] = {'gap_basis': 'source_documentation_outline',
                                       'documentation_gap_mm': None}
        target['review_id'] = review_id(target)
        self.store.publish_successor(self.report, target)
        t = self.row(target['review_id'], 'body-A-B')
        self.assertEqual(t['disposition'], 'ignored')
        self.assertEqual(t['ignore_message'], 'Physical check retained')

    def test_stable_key_identity_beats_kind_fallbacks(self):
        target = self.successor()
        old_f = self.report['findings'][1]
        new_f = copy.deepcopy(old_f)
        new_f['id'] = 'body-A-B-v2'
        new_f['title'] = 'Different prose for the same geometry'
        new_f['stable_key'] = old_f.get('stable_key') or 'pair:A:B'
        target['findings'] = [f if f['id'] != 'body-A-B' else dict(new_f) for f in target['findings']]
        self.report['findings'][1]['stable_key'] = 'pair:A:B'
        self.report['review_id'] = review_id(self.report)
        key = self.store.register(self.report)
        self.store.assign(key, 'body-A-B', 'user', 0)
        target['review_id'] = review_id(target)
        self.store.publish_successor(self.report, target)
        t = self.row(target['review_id'], 'body-A-B-v2')
        self.assertEqual(t['owner'], 'user')

    def test_latest_assignment_and_unchanged_ignore_are_preserved(self):
        target = self.successor()
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.store.assign(self.key, 'crowding-C110', 'user', 1)
        self.store.set_dispositions(self.key, [dict(finding_id='body-A-B', expected_revision=0)],
                                    'ignored', 'Checked real 3D data')
        self.store.publish_successor(self.report, target)
        self.assertEqual(self.row(target['review_id'], 'crowding-C110')['owner'], 'user')
        t = self.row(target['review_id'], 'body-A-B')
        self.assertEqual(t['disposition'], 'ignored')
        self.assertEqual(t['ignore_message'], 'Checked real 3D data')

    def test_changed_ignore_reopens_and_keeps_message(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.store.set_dispositions(self.key, [dict(finding_id='crowding-C110', expected_revision=0)],
                                    'ignored', 'Old spacing accepted')
        target = self.successor(changed=True)
        self.store.publish_successor(self.report, target)
        t = self.row(target['review_id'], 'crowding-C110')
        self.assertEqual(t['owner'], 'ai')
        self.assertEqual(t['disposition'], 'active')
        self.assertEqual(t['ignore_message'], 'Old spacing accepted')
        self.assertIn('Changed evidence',
                      self.store.list(target['review_id'])['previous_review_choices']['tasks'][0]['current_status'])

    def test_disappeared_finding_keeps_history(self):
        self.store.assign(self.key, 'body-A-B', 'user', 0)
        target = self.successor(removed=True)
        self.store.publish_successor(self.report, target)
        h = self.store.list(target['review_id'])['previous_review_choices']
        self.assertEqual(h['tasks'][0]['owner'], 'user')
        self.assertIsNone(h['tasks'][0]['current_id'])

    def test_stale_tab_writes_cannot_miss_the_transfer(self):
        target = self.successor()
        self.store.publish_successor(self.report, target)
        with self.assertRaises(Conflict):
            self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        with self.assertRaises(Conflict):
            self.store.set_dispositions(self.key, [dict(finding_id='body-A-B', expected_revision=0)],
                                        'ignored', 'Stale')

    def test_failed_publication_rolls_back_and_original_remains_writable(self):
        target = self.successor()
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)

        def fail():
            raise OSError('Synthetic publication failure')
        with self.assertRaises(OSError):
            self.store.publish_successor(self.report, target, fail)
        self.store.assign(self.key, 'crowding-C110', 'user', 1)
        self.assertEqual(self.row(target['review_id'], 'crowding-C110')['owner'], 'unassigned')

    def test_recovery_is_idempotent_and_never_resets_newer_choices(self):
        target = self.successor()
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.store.publish_successor(self.report, target)
        self.store.assign(target['review_id'], 'crowding-C110', 'user', 1)
        TaskStore(self.db).publish_successor(self.report, target)
        self.assertEqual(self.row(target['review_id'], 'crowding-C110')['owner'], 'user')

    def test_ambiguous_changed_routes_are_not_broadcast(self):
        old = {'findings': [dict(id='old', kind='routing_detour', routing={'net': 'ENABLE'})]}
        new = {'findings': [dict(id=x, kind='routing_detour', routing={'net': 'ENABLE'}) for x in ('a', 'b')]}
        self.assertEqual(mapping(old, new)[2], {})

    def test_matching_board_without_explicit_successor_still_inherits_nothing(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        target = self.successor()
        self.store.register(target)
        self.assertEqual(self.row(target['review_id'], 'crowding-C110')['owner'], 'unassigned')


if __name__ == '__main__':
    unittest.main()
