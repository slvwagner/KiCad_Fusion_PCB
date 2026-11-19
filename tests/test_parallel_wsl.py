"""Parallel router candidates: a bounded batch, and WSL launches that queue and retry."""

import threading
import time
import unittest
from unittest import mock

from kicad_fusion.autoroute import pns


class ParallelJobsTests(unittest.TestCase):
    def test_the_profile_sets_the_batch_else_half_the_cores_at_most_8(self):
        self.assertEqual(pns.parallel_jobs({'search': {'jobs': 3}}), 3)
        with mock.patch('os.cpu_count', return_value=32):
            self.assertEqual(pns.parallel_jobs({}), 8)
        with mock.patch('os.cpu_count', return_value=4):
            self.assertEqual(pns.parallel_jobs({}), 2)


class WslRetryTests(unittest.TestCase):
    def run_result(self, code, text=''):
        return mock.Mock(returncode=code, stdout=text.encode('utf-16-le'), stderr=b'')

    def test_a_transient_service_error_is_retried(self):
        runs = [self.run_result(4294967295, 'Catastrophic failure'), self.run_result(0, 'ok')]
        with mock.patch.object(pns.subprocess, 'run', side_effect=runs) as run, \
                mock.patch.object(pns.time, 'sleep'):
            code, _out, _err = pns._wsl('D', 'echo ok', 10)
        self.assertEqual((code, run.call_count), (0, 2))

    def test_an_ordinary_failure_is_not_retried(self):
        with mock.patch.object(pns.subprocess, 'run', return_value=self.run_result(1, 'no such file')) as run:
            code, _out, _err = pns._wsl('D', 'false', 10)
        self.assertEqual((code, run.call_count), (1, 1))


class WslSlotTests(unittest.TestCase):
    def test_no_more_than_the_slot_count_run_at_once(self):
        active, peak, lock = [0], [0], threading.Lock()

        def fake_run(*_a, **_k):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return mock.Mock(returncode=0, stdout=b'ok', stderr=b'')

        with mock.patch.object(pns.subprocess, 'run', side_effect=fake_run):
            threads = [threading.Thread(target=pns._wsl, args=('D', 'echo', 10)) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertLessEqual(peak[0], pns.WSL_SLOTS)
        self.assertGreaterEqual(peak[0], 1)


if __name__ == '__main__':
    unittest.main()
