"""Every module the KiCad worker runs as a script loads as a script.

Such a module starts itself under KiCad's Python with ``python -I <file> --worker ...``: there is
no parent package, so a package-relative import at module level fails before any work is done.
Measured (2026-11-28): ``review/board_revision.py`` carried ``from ..ir.sexpr import ...`` at the
top, and every board revision that reached the worker failed with an ImportError -- the default
suite never runs the worker, so nothing caught it.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / 'src'
# a module that passes its own file to an interpreter with a worker flag
LAUNCHES_ITSELF = re.compile(r"Path\(__file__\)\s*,\s*'--worker'")
MODULE_LEVEL_RELATIVE = re.compile(r'^from \.', re.M)


def worker_scripts():
    for path in sorted(SRC.rglob('*.py')):
        if '__pycache__' not in path.parts and LAUNCHES_ITSELF.search(path.read_text(encoding='utf-8')):
            yield path


class WorkerScriptsLoad(unittest.TestCase):
    def test_no_worker_script_has_a_module_level_relative_import(self):
        found = [str(p.relative_to(SRC)) for p in worker_scripts()
                 if MODULE_LEVEL_RELATIVE.search(p.read_text(encoding='utf-8'))]
        self.assertEqual(found, [], 'worker scripts with module-level relative imports: %s' % found)

    def test_each_worker_script_starts_as_a_script(self):
        scripts = list(worker_scripts())
        self.assertTrue(scripts, 'no worker script found; the pattern no longer matches')
        for path in scripts:
            result = subprocess.run([sys.executable, '-I', str(path), '--help'], capture_output=True, text=True,
                                    timeout=60)
            self.assertNotIn('ImportError', result.stderr, '%s: %s' % (path.name, result.stderr[-400:]))


if __name__ == '__main__':
    unittest.main()
