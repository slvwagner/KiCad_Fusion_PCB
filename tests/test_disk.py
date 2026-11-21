"""Disk use of routing runs: rejected candidates keep reports only; a low disk stops the chain."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, disk, pipeline
from test_pipeline_pairs import ChainTests


class PruneTests(unittest.TestCase):
    def test_only_top_level_json_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp) / 'try-07'
            (trial / 'stitch' / 'try-00').mkdir(parents=True)
            (trial / 'run.json').write_text('{}')
            (trial / 'request.json').write_text('{}')
            (trial / 'candidate-b.kicad_pcb').write_text('x' * 100)
            (trial / 'b.kicad_pro').write_text('y' * 10)
            (trial / 'stitch' / 'try-00' / 'drc.json').write_text('z' * 5)  # nested: not a report of this trial
            freed = disk.prune_trial(trial)
            self.assertEqual(sorted(p.name for p in trial.iterdir()), ['request.json', 'run.json'])
            self.assertEqual(freed, 115)

    def test_a_missing_folder_frees_nothing(self):
        self.assertEqual(disk.prune_trial(Path(tempfile.gettempdir()) / 'no-such-trial-folder'), 0)


class SpaceTests(unittest.TestCase):
    def usage(self, free_gb):
        return mock.patch.object(disk.shutil, 'disk_usage', return_value=SimpleNamespace(free=free_gb * 1e9))

    def test_below_the_floor_stops_and_is_a_tooling_error(self):
        with self.usage(4.9), self.assertRaises(disk.DiskSpaceError) as caught:
            disk.require_space(tempfile.gettempdir(), 5)
        self.assertIsInstance(caught.exception, AutorouteError)
        with self.usage(5.1):
            self.assertAlmostEqual(disk.require_space(tempfile.gettempdir(), 5), 5.1)

    def test_a_folder_not_yet_made_is_measured_on_its_drive(self):
        with self.usage(9):
            self.assertAlmostEqual(disk.free_gb(Path(tempfile.gettempdir()) / 'a' / 'b' / 'c'), 9)

    def test_profile_keys(self):
        self.assertFalse(disk.keep_rejected({}))
        self.assertTrue(disk.keep_rejected({'search': {'keep_rejected_boards': True}}))
        self.assertEqual(disk.min_free({}), disk.MIN_FREE_GB)
        self.assertEqual(disk.min_free({'search': {'min_free_gb': 0}}), 0.0)   # 0 is a value, not "unset"


class ChainStopTests(unittest.TestCase):
    """The chain checks space before each step and stops cleanly when it runs low."""

    # the chain harness of test_pipeline_pairs, without re-running its tests
    setUp, passing, refusing = ChainTests.setUp, ChainTests.passing, ChainTests.refusing
    run_chain, names = ChainTests.run_chain, ChainTests.names

    def run_low_after(self, steps_with_space):
        checks = {'n': 0}

        def free(path):
            checks['n'] += 1
            return 100.0 if checks['n'] <= steps_with_space else 1.0
        with mock.patch.object(disk, 'free_gb', side_effect=free):
            return self.run_chain({'note': 'plain'}, {})

    def test_low_space_stops_the_chain_with_exit_2(self):
        summary = self.run_low_after(2)                 # bundle and freerouting run; stitch would not
        self.assertEqual(self.names(), ['bundle', 'freerouting'])
        verdicts = [(s['step'], s['verdict']) for s in summary['steps']]
        self.assertEqual(verdicts[2], ('stitch', 'stopped_disk_space'))
        self.assertTrue(all(v == 'skipped_disk_space' for _s, v in verdicts[3:]))
        self.assertEqual(summary['stopped']['reason'], 'disk_space')
        self.assertEqual(pipeline.exit_code(summary), 2)

    def test_a_pass_that_runs_out_mid_way_stops_the_chain_too(self):
        def full(*a, **k):
            raise disk.DiskSpaceError('only 1.00 GB free')
        summary = self.run_chain({'note': 'plain'}, {'stitch': full})
        self.assertEqual(self.names(), ['bundle', 'freerouting'])   # nothing after the stitch ran
        self.assertEqual(pipeline.exit_code(summary), 2)

    def test_enough_space_changes_nothing(self):
        summary = self.run_low_after(10 ** 6)
        self.assertNotIn('stopped', summary)
        self.assertEqual(pipeline.exit_code(summary), 0)


del ChainTests        # imported for its harness; its own tests run from their module

if __name__ == '__main__':
    unittest.main()
