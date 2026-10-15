"""The index must be inferrable, deterministic, and able to say it is out of date.

The value of the index is that a rejected script is marked as rejected. That means the
status cannot be hand-maintained -- it has to come from the docstring, or it drifts away
from the code it describes. And regeneration has to be byte-comparable, or ``--check``
can never fire; a timestamp in the output would defeat that, which is why there is none.
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path

# Loaded by path, not imported as a package: the repository's documented test command
# is `PYTHONPATH=src python -m unittest discover -s tests`, and a test that needs a
# different invocation is a test that breaks the suite for everyone else.
_SPEC = importlib.util.spec_from_file_location(
    'inventory', Path(__file__).resolve().parents[1] / 'tools' / 'inventory.py')
inventory = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(inventory)

first_line = inventory.first_line
render = inventory.render
scan = inventory.scan
stale = inventory.stale
status = inventory.status

REVERTED = '''"""Re-arrange the groups into compact cells.

REVERTED -- it moved parts onto retained copper and produced 103 new DRC findings.
Kept as evidence that the pass must also move retained parts.
"""
'''
PLAIN = '''"""Route the supply fanouts with a clearance model.

Nothing here is rejected; it is the current pass.
"""
'''
EXPERIMENTAL = '''"""Write the archive back.

Not qualified: no round trip has been run.
"""
'''
NO_DOC = 'x = 1\n'


def _tree():
    directory = Path(tempfile.mkdtemp())
    (directory / 'b_reverted.py').write_text(REVERTED, encoding='utf-8')
    (directory / 'a_plain.py').write_text(PLAIN, encoding='utf-8')
    (directory / 'c_experimental.py').write_text(EXPERIMENTAL, encoding='utf-8')
    (directory / 'd_nodoc.py').write_text(NO_DOC, encoding='utf-8')
    return directory


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.dir = _tree()

    def test_the_first_line_is_the_summary(self):
        self.assertEqual(first_line(REVERTED.split('"""')[1]),
                         'Re-arrange the groups into compact cells.')

    def test_status_comes_from_the_docstring(self):
        self.assertEqual(status(REVERTED.split('"""')[1]), 'reverted')
        self.assertEqual(status(PLAIN.split('"""')[1]), 'active')
        self.assertEqual(status(EXPERIMENTAL.split('"""')[1]), 'experimental')
        self.assertEqual(status(None), 'unknown')

    def test_a_reverted_script_is_reported_as_reverted(self):
        rows = {r['file']: r for r in scan(self.dir)}
        self.assertEqual(rows['b_reverted.py']['status'], 'reverted')
        self.assertIn('Re-arrange the groups', rows['b_reverted.py']['summary'])
        self.assertIn('103 new DRC findings', rows['b_reverted.py']['summary'],
                      'the reason must be in the index, not left on a later line')
        self.assertNotIn('kept as evidence', rows['a_plain.py']['summary'],
                         'an active script carries no rejection sentence')

    def test_a_script_with_no_docstring_is_unknown_not_silent(self):
        rows = {r['file']: r for r in scan(self.dir)}
        self.assertEqual(rows['d_nodoc.py']['status'], 'unknown')
        self.assertEqual(rows['d_nodoc.py']['summary'], '(no module docstring)')

    def test_rows_are_sorted_and_output_is_stable(self):
        first = render(scan(self.dir), 'T')
        second = render(scan(self.dir), 'T')
        self.assertEqual(first, second, 'regeneration is not byte-identical')
        self.assertLess(first.index('a_plain.py'), first.index('b_reverted.py'))

    def test_the_check_fires_on_a_stale_index(self):
        index = self.dir / 'TOOLS.md'
        self.assertTrue(stale(self.dir, index, 'T'), 'a missing index is stale')
        index.write_text(render(scan(self.dir), 'T'), encoding='utf-8')
        self.assertFalse(stale(self.dir, index, 'T'))
        index.write_text(render(scan(self.dir), 'T') + '| extra |\n', encoding='utf-8')
        self.assertTrue(stale(self.dir, index, 'T'))

    def test_the_check_reads_the_title_back_from_the_file(self):
        # A validation that fails because the caller forgot an argument is one nobody
        # runs. The check compares content, so it reads the heading from the index.
        index = self.dir / 'TOOLS.md'
        index.write_text(render(scan(self.dir), 'A custom heading'), encoding='utf-8')
        self.assertFalse(stale(self.dir, index),
                         'a correctly generated index was called stale')
        index.write_text(render(scan(self.dir), 'A custom heading') + 'x', encoding='utf-8')
        self.assertTrue(stale(self.dir, index))

    def test_pipes_in_a_summary_do_not_break_the_table(self):
        (self.dir / 'piped.py').write_text(
            '"""A summary with a | pipe in it."""\n', encoding='utf-8')
        table = render(scan(self.dir), 'T')
        row = next(r for r in table.splitlines() if r.startswith('| `piped.py`'))
        self.assertEqual(row.count('|') - row.count('\\|'), 4,
                         'the row gained a column')


if __name__ == '__main__':
    unittest.main()
