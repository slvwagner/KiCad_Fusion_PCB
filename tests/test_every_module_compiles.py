"""Every module under ``src/`` compiles, including the ones no other test imports.

Measured (2026-11-28): a syntax error in ``review/truth_regenerate.py`` passed the whole default
suite, because no test imported that module; only a direct check caught it.
"""
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / 'src'


class EveryModuleCompiles(unittest.TestCase):
    def test_every_source_file_compiles(self):
        broken = []
        for path in sorted(SRC.rglob('*.py')):
            if '__pycache__' in path.parts:
                continue
            try:
                compile(path.read_text(encoding='utf-8'), str(path), 'exec')
            except SyntaxError as error:
                broken.append('%s:%s %s' % (path.relative_to(SRC), error.lineno, error.msg))
        self.assertEqual(broken, [], 'modules that do not compile:\n' + '\n'.join(broken))


if __name__ == '__main__':
    unittest.main()
