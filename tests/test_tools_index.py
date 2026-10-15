"""The tools index must be regenerated, not remembered.

Reading the index only helps if it is current, and an index that is believed while
wrong is worse than none. So this regenerates it and fails when it differs — a test
rather than a step in a document, because a documented step is one that gets skipped.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SPEC = importlib.util.spec_from_file_location('inventory', ROOT / 'tools' / 'inventory.py')
inventory = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(inventory)


class ToolsIndexTest(unittest.TestCase):

    def test_the_index_exists(self):
        self.assertTrue((ROOT / 'tools' / 'TOOLS.md').exists(),
                        'run: python tools/inventory.py tools')

    def test_the_index_is_current(self):
        self.assertFalse(
            inventory.stale(ROOT / 'tools', ROOT / 'tools' / 'TOOLS.md'),
            'tools/TOOLS.md is out of date: rerun '
            '`python tools/inventory.py tools` and commit the result')

    def test_the_check_can_actually_fail(self):
        # the guard is worth nothing if it cannot fail
        self.assertTrue(inventory.stale(ROOT / 'tools', ROOT / 'tools' / 'eventlog.py'))


if __name__ == '__main__':
    unittest.main()
