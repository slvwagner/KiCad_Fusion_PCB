"""Tests and browser probes carry neutral fixtures, never a live project's data.

Two kinds of check, kept apart on purpose (Codex's review, 2026-11-27):

- **Structural, always run:** no test or probe names a path into a project folder or a
  user directory. A probe that defaults to writing into a real project folder, or a
  fixture read from one, fails here.
- **Local, optional:** a git-ignored list of the live projects' own names (product,
  board, part numbers, net names) supplied by ``KFR_PROJECT_TERMS_FILE`` or the
  legacy ``tests/local-project-terms.txt``, one term per
  line, is searched for in ``src/`` and ``tests/``. Live names cannot be written into
  the repository to deny them, so without that file this check is skipped and says so;
  it is a local safeguard, not reproducible CI coverage.
"""
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'
TERMS = Path(os.environ['KFR_PROJECT_TERMS_FILE']) if os.environ.get('KFR_PROJECT_TERMS_FILE') else TESTS / 'local-project-terms.txt'
SUFFIXES = ('.py', '.mjs', '.js')
# a drive or home path into project data or a user's folders; a program install path
# (the browser default, C:/Program Files/...) is a machine fact, not project data
#: Terms shorter than this must stand alone as a token to count as a hit.
SHORT_TERM = 4
PROJECT_PATH = re.compile(r'''[A-Za-z]:[\\/]+(?:Projects|Users)[\\/]|["'](?:/home|/Users)/''')
# test_doctrine_generic carries such a path deliberately, as the example its rule refuses
ALLOWED = {('test_doctrine_generic.py', 'runs from')}


def files(*folders):
    for folder in folders:
        for path in sorted(folder.rglob('*')):
            if path.suffix in SUFFIXES and '__pycache__' not in path.parts and path.name != Path(__file__).name:
                yield path


class NoProjectData(unittest.TestCase):
    def test_no_test_or_probe_points_into_a_project_or_user_folder(self):
        found = []
        for path in files(TESTS):
            for number, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                if PROJECT_PATH.search(line) and not any(path.name == n and marker in line for n, marker in ALLOWED):
                    found.append('%s:%d: %s' % (path.relative_to(ROOT), number, line.strip()[:120]))
        self.assertEqual(found, [], 'paths into project or user folders:\n' + '\n'.join(found))

    def test_the_local_list_of_live_project_terms_is_absent_from_src_and_tests(self):
        if not TERMS.is_file():
            if os.environ.get('KFR_PROJECT_TERMS_FILE'):
                self.fail('KFR_PROJECT_TERMS_FILE does not name an existing file')
            self.skipTest('no tests/local-project-terms.txt: the local live-name check did not run')
        terms = [t.strip() for t in TERMS.read_text(encoding='utf-8').splitlines()
                 if t.strip() and not t.startswith('#')]
        # a short term (a net such as ``S+``) would be found inside every longer word, so it
        # must stand alone; a longer term is found anywhere, as before
        short = {t: re.compile(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(t))
                 for t in terms if len(t) < SHORT_TERM}
        found = []
        for path in files(ROOT / 'src', TESTS):
            text = path.read_text(encoding='utf-8', errors='replace')
            found += ['%s: %s' % (path.relative_to(ROOT), term) for term in terms
                      if (short[term].search(text) if term in short else term in text)]
        self.assertEqual(found, [], 'live project names:\n' + '\n'.join(found))


if __name__ == '__main__':
    unittest.main()
