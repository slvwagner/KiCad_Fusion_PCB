"""Parallel candidates read their starting board once, not once each."""

import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from kicad_fusion.autoroute import pns


class OncePerBoardTests(unittest.TestCase):
    def test_eight_threads_cause_one_read_per_board(self):
        calls, running, overlap = [], [0], [0]
        guard = threading.Lock()

        def read(board):
            with guard:
                running[0] += 1
                overlap[0] = max(overlap[0], running[0])
            time.sleep(0.05)                      # long enough for the others to arrive
            calls.append(board)
            with guard:
                running[0] -= 1
            return {'board': board}

        once = pns.OncePerBoard(read)
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(once, ['a'] * 8))
        self.assertEqual(calls, ['a'])
        self.assertEqual(got, [{'board': 'a'}] * 8)
        self.assertEqual(overlap[0], 1)           # never two engine reads at once
        once('b')
        once('a')
        self.assertEqual(calls, ['a', 'b'])       # a new board is read; a known one is not


if __name__ == '__main__':
    unittest.main()
