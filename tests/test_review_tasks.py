"""Tests for the review task store (``review/tasks.py``).

Ported from the predecessor repository's store tests (``vendor/PROVENANCE.md``);
the HTTP-facing half lands with ``test_review_server.py``, which needs the
server module.  Every test uses a temporary database -- nothing here needs
KiCad or a browser.
"""
import tempfile, unittest
from pathlib import Path

from kicad_fusion.review.tasks import TaskStore, Conflict, review_id


def report(board='a' * 64):
    r = {'schema_version': 1, 'board_sha256': board, 'findings': [
        {'id': 'crowding-C110', 'title': 'C110 / U48 / U46', 'kind': 'crowding', 'status': 'open',
         'references': ['C110', 'U48', 'U46'], 'side': 'bottom', 'severity': 'suggestion', 'score': 66.3},
        {'id': 'body-A-B', 'title': 'A / B', 'kind': 'body_overlap', 'status': 'open',
         'references': ['A', 'B'], 'side': 'top'},
        {'id': 'resolved-old', 'title': 'C80 / U34', 'kind': 'body_overlap', 'status': 'resolved',
         'references': ['C80', 'U34'], 'side': 'top'},
    ]}
    r['review_id'] = review_id(r)
    return r


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'tasks.sqlite3'
        self.store = TaskStore(self.db)
        self.report = report()
        self.key = self.store.register(self.report)

    def tearDown(self):
        self.tmp.cleanup()

    def test_assignment_survives_restart(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        fresh = TaskStore(self.db)
        t = fresh.list(self.key, 'ai')['tasks']
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]['revision'], 1)

    def test_stale_concurrent_write_cannot_overwrite(self):
        self.store.assign(self.key, 'crowding-C110', 'user', 0)
        with self.assertRaises(Conflict):
            self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.assertEqual(self.store.list(self.key, 'user')['tasks'][0]['owner'], 'user')

    def test_other_board_does_not_inherit_owner(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        other = self.store.register(report('b' * 64))
        self.assertEqual(self.store.list(other, 'ai')['tasks'], [])

    def test_unknown_and_corrected_findings_rejected(self):
        for f in ('unknown', 'resolved-old'):
            with self.assertRaises(ValueError):
                self.store.assign(self.key, f, 'ai', 0)

    def test_invalid_fingerprint_rejected(self):
        r = report()
        r['board_sha256'] = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            self.store.register(r)

    def test_unassign_and_history(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.store.assign(self.key, 'crowding-C110', 'unassigned', 1)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM assignment_events').fetchone()[0], 2)
        self.assertEqual(self.store.list(self.key, 'ai')['tasks'], [])

    def test_invalid_owner_or_revision_rejected(self):
        for owner, rev in [('executor', 0), ('ai', True), ('ai', -1)]:
            with self.assertRaises(ValueError):
                self.store.assign(self.key, 'crowding-C110', owner, rev)

    def test_bulk_assignment_is_atomic(self):
        items = [{'finding_id': 'crowding-C110', 'expected_revision': 0},
                 {'finding_id': 'body-A-B', 'expected_revision': 0}]
        self.assertEqual(len(self.store.assign_many(self.key, items, 'ai')), 2)
        self.assertEqual(len(self.store.list(self.key, 'ai')['tasks']), 2)

    def test_one_stale_item_leaves_whole_batch_unchanged(self):
        self.store.assign(self.key, 'body-A-B', 'user', 0)
        with self.assertRaises(Conflict):
            self.store.assign_many(self.key, [{'finding_id': 'crowding-C110', 'expected_revision': 0},
                                              {'finding_id': 'body-A-B', 'expected_revision': 0}], 'ai')
        self.assertEqual(self.store.list(self.key, 'ai')['tasks'], [])
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM assignment_events').fetchone()[0], 1)

    def test_duplicate_bulk_ids_rejected(self):
        with self.assertRaises(ValueError):
            self.store.assign_many(self.key, [{'finding_id': 'crowding-C110', 'expected_revision': 0}] * 2, 'ai')


class DispositionTests(unittest.TestCase):
    setUp = StoreTests.__dict__['setUp']
    tearDown = StoreTests.__dict__['tearDown']

    def rows(self, store=None, key=None):
        return {t['id']: t for t in (store or self.store).list(key or self.key)['tasks']}

    def batch(self, revision=0):
        return [dict(finding_id=k, expected_revision=revision) for k in ('crowding-C110', 'body-A-B')]

    def test_ignore_restore_persistence_and_owner_are_independent(self):
        self.store.assign(self.key, 'crowding-C110', 'ai', 0)
        self.store.set_dispositions(self.key, self.batch(), 'ignored', 'Reviewed test reason')
        fresh = TaskStore(self.db)
        rows = self.rows(fresh)
        self.assertEqual(rows['crowding-C110']['owner'], 'ai')
        self.assertEqual(rows['crowding-C110']['revision'], 1)
        self.assertEqual(rows['crowding-C110']['status'], 'open')
        self.assertEqual(rows['crowding-C110']['disposition'], 'ignored')
        fresh.set_dispositions(self.key, self.batch(1), 'active')
        self.assertEqual(self.rows(fresh)['crowding-C110']['disposition_revision'], 2)
        self.assertEqual(self.rows(fresh)['crowding-C110']['owner'], 'ai')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM disposition_events').fetchone()[0], 4)

    def test_one_conflict_rolls_back_entire_batch(self):
        self.store.set_dispositions(self.key, [self.batch()[1]], 'ignored', 'Reviewed test reason')
        with self.assertRaises(Conflict):
            self.store.set_dispositions(self.key, self.batch(), 'ignored', 'Reviewed test reason')
        self.assertEqual(self.rows()['crowding-C110']['disposition'], 'active')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM disposition_events').fetchone()[0], 1)

    def test_malformed_unknown_and_resolved_rejected_without_write(self):
        for items, state in [(self.batch(), 'approved'), (self.batch(), []), ([], 'ignored'),
                             (self.batch() * 2, 'ignored'),
                             ([dict(finding_id='resolved-old', expected_revision=0)], 'ignored'),
                             ([dict(finding_id='unknown', expected_revision=0)], 'ignored'),
                             ([dict(finding_id='body-A-B', expected_revision=True)], 'ignored'),
                             ([dict(finding_id='body-A-B', expected_revision=-1)], 'ignored')]:
            with self.assertRaises(ValueError):
                self.store.set_dispositions(self.key, items, state)
        self.assertTrue(all(t['disposition'] == 'active' for t in self.rows().values()))

    def test_idempotent_save_has_no_false_history(self):
        self.store.set_dispositions(self.key, self.batch(), 'active')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM disposition_events').fetchone()[0], 0)

    def test_migration_preserves_existing_assignments(self):
        self.store.assign(self.key, 'crowding-C110', 'user', 0)
        with self.store.connect() as db:
            db.execute('DROP TABLE finding_dispositions')
            db.execute('DROP TABLE disposition_events')
        fresh = TaskStore(self.db)
        row = self.rows(fresh)['crowding-C110']
        self.assertEqual(row['owner'], 'user')
        self.assertEqual(row['disposition'], 'active')

    def test_carry_only_identical_finding_on_exact_board(self):
        import copy
        self.store.set_dispositions(self.key, self.batch(), 'ignored', 'Reviewed test reason')
        same = copy.deepcopy(self.report)
        same['viewer_revision'] = 2
        same['review_id'] = review_id(same)
        self.store.carry_unchanged_owners(self.report, same)
        self.assertEqual(self.rows(key=same['review_id'])['body-A-B']['disposition'], 'ignored')
        changed = copy.deepcopy(same)
        changed['findings'][1]['title'] = 'Different finding'
        changed['review_id'] = review_id(changed)
        self.store.carry_unchanged_owners(self.report, changed)
        self.assertEqual(self.rows(key=changed['review_id'])['body-A-B']['disposition'], 'active')
        other = report('b' * 64)
        self.store.register(other)
        self.store.carry_unchanged_owners(self.report, other)
        self.assertTrue(all(t['disposition'] == 'active' for t in self.rows(key=other['review_id']).values()))

    def test_ignore_requires_nonblank_bounded_message(self):
        for note in (None, '', '  \n\t', 12, 'x' * 2001):
            with self.assertRaises(ValueError):
                self.store.set_dispositions(self.key, self.batch(), 'ignored', note)
        self.assertTrue(all(t['disposition'] == 'active' for t in self.rows().values()))

    def test_shared_note_edit_and_history_preserved_on_restore(self):
        self.store.set_dispositions(self.key, self.batch(), 'ignored', '  First rationale  ')
        rows = self.rows()
        self.assertEqual(rows['body-A-B']['ignore_message'], 'First rationale')
        self.assertEqual(rows['body-A-B']['ignore_batch_id'], rows['crowding-C110']['ignore_batch_id'])
        self.store.set_dispositions(self.key, self.batch(1), 'ignored', 'Revised rationale')
        self.assertEqual(self.rows()['body-A-B']['disposition_revision'], 2)
        self.store.set_dispositions(self.key, self.batch(2), 'active')
        self.assertEqual(self.rows()['body-A-B']['ignore_message'], 'Revised rationale')
        with self.store.connect() as db:
            notes = [r[0] for r in db.execute("SELECT message FROM disposition_events WHERE finding_id='body-A-B' ORDER BY id")]
        self.assertEqual(notes, ['First rationale', 'Revised rationale', 'Revised rationale'])

    def test_stale_message_edit_is_atomic(self):
        self.store.set_dispositions(self.key, self.batch(), 'ignored', 'Initial')
        self.store.set_dispositions(self.key, [self.batch(1)[1]], 'ignored', 'Other reviewer')
        with self.assertRaises(Conflict):
            self.store.set_dispositions(self.key, self.batch(1), 'ignored', 'Stale editor')
        self.assertEqual(self.rows()['crowding-C110']['ignore_message'], 'Initial')

    def test_legacy_ignored_rows_have_no_invented_note(self):
        with self.store.connect() as db:
            db.execute('DROP TABLE finding_dispositions')
            db.execute('DROP TABLE disposition_events')
            db.execute('CREATE TABLE finding_dispositions(review_id TEXT,finding_id TEXT,disposition TEXT,revision INTEGER,updated_at TEXT,PRIMARY KEY(review_id,finding_id))')
            db.execute('INSERT INTO finding_dispositions VALUES (?,?,?,?,?)', (self.key, 'body-A-B', 'ignored', 1, 'earlier'))
        fresh = TaskStore(self.db)
        row = self.rows(fresh)['body-A-B']
        self.assertEqual(row['disposition'], 'ignored')
        self.assertEqual(row['ignore_message'], '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
