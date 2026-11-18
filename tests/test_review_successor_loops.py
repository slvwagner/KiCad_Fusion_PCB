"""A revived review must not close the successor chain into a loop.

Review ids are content hashes: a board that returns to an earlier findings set
revives an earlier review.  Measured 2026-11-05 on a playground store: A -> B,
B -> C, then C -> A was published while A -> B stood, and every later publish
failed with "Successor chain does not terminate".
"""
import sqlite3
import unittest
from contextlib import closing

from kicad_fusion.review.tasks import review_id
from tests.test_review_tasks import StoreTests, report


def _board(char):
    r = report(char * 64)
    r['review_id'] = review_id(r)
    return r


class SuccessorLoops(unittest.TestCase):
    setUp = StoreTests.__dict__['setUp']
    tearDown = StoreTests.__dict__['tearDown']

    def edges(self):
        with closing(sqlite3.connect(self.db)) as db:
            return dict(db.execute('SELECT previous_review, current_review FROM review_successors'))

    def test_reviving_an_earlier_review_drops_its_stale_forward_edge(self):
        a, b, c = self.report, _board('b'), _board('c')
        self.store.register_successor_from(a, b)
        self.store.register_successor_from(b, c)
        self.store.register_successor_from(c, a)          # the board came back to A
        self.assertEqual(self.edges(), {b['review_id']: c['review_id'],
                                        c['review_id']: a['review_id']})
        d = _board('d')
        self.store.register_successor_from(a, d)          # publishing still works
        self.assertEqual(self.edges()[a['review_id']], d['review_id'])

    def test_an_existing_loop_is_repaired_by_removing_the_revived_edge(self):
        a, b, c = self.report, _board('b'), _board('c')
        for r in (b, c):
            self.store.register(r)
        with closing(sqlite3.connect(self.db)) as db, db:   # the stored 3-Nov state
            db.executemany('INSERT INTO review_successors VALUES (?,?,?,?)', [
                (a['review_id'], b['review_id'], '{}', '2026-11-03T20:28:48'),
                (b['review_id'], c['review_id'], '{}', '2026-11-03T20:32:23'),
                (c['review_id'], a['review_id'], '{}', '2026-11-03T21:00:03')])
        removed = self.store.break_successor_cycles()
        self.assertEqual([(r['previous_review'], r['current_review']) for r in removed],
                         [(a['review_id'], b['review_id'])])
        self.assertEqual(self.store.break_successor_cycles(), [])
        d = _board('d')
        self.store.register_successor_from(a, d)
        self.assertEqual(self.edges()[a['review_id']], d['review_id'])


if __name__ == '__main__':
    unittest.main()
