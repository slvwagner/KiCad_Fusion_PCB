"""Prove that ``src/`` contains no absolute path, hash, or project-specific name.

The source project's central liability was 297 scripts with module-level
constants -- an absolute KiCad path, a board name, a board's dimensions -- that
made them impossible to reuse on anything else.  This test is the guard against
repeating that, and it is a test rather than a convention because a convention
does not fail a build.
"""
import re
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion'

# Rules are (name, compiled pattern, why).  Each must have no false positives
# on legitimate code: we are banning a class of literal, not a word.
RULES = [
    (
        'absolute windows path',
        re.compile(r'[A-Za-z]:[\\/](?![\\/])'),
        'paths must come from kicad_fusion.env, never be written down',
    ),
    (
        'posix absolute path in a string',
        re.compile(r'''["']/(?:home|Users|mnt|opt|usr/local)/'''),
        'paths must come from kicad_fusion.env, never be written down',
    ),
    (
        'a recorded sha256',
        re.compile(r'\b[0-9a-f]{64}\b'),
        'hashes are computed at run time; a recorded one silently goes stale',
    ),
    (
        'source-project name',
        re.compile(r'wagniusMotion|MotionController|RT1062|teensy_4\.1', re.IGNORECASE),
        'this package must not know which board it came from',
    ),
    (
        'a hardcoded project identity',
        # An assignment of a *literal* to a project-identity constant.  Merely
        # naming the constant is fine: `converter.PROJECT_NAME = project_name` is
        # the parameterization we want, while `PROJECT_NAME = 'someboard'` is the
        # liability this rule exists to stop.
        re.compile(r'''\b(?:PROJECT_NAME|KICAD10)\s*=\s*['"]'''),
        'project identity belongs in the spec, not in the code',
    ),
]


class NoLiteralsTest(unittest.TestCase):

    def test_source_tree_exists(self):
        self.assertTrue(SOURCE.is_dir(), f'expected package at {SOURCE}')

    def test_no_banned_literals_in_source(self):
        files = sorted(SOURCE.rglob('*.py'))
        self.assertGreater(len(files), 3, 'did not find the package sources')
        for rule_name, pattern, why in RULES:
            for path in files:
                for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                    if pattern.search(line):
                        self.fail(
                            f'{path.relative_to(SOURCE.parent.parent)}:{number} contains a '
                            f'{rule_name}: {line.strip()!r} -- {why}')

    def test_the_scan_actually_reads_the_modules(self):
        # A guard that silently scans nothing is worse than no guard.
        text = ''.join(p.read_text(encoding='utf-8') for p in SOURCE.rglob('*.py'))
        self.assertIn('def kicad_cli', text)

    def test_no_banned_literals_in_review_assets(self):
        # The review page's client modules (js/html/css) carry the same
        # liability and the same near-miss history: an adopted module once
        # printed the source project's board-family name onto another
        # platform's page.  The vendored three.js runtime under viewer3d/ is
        # excluded -- third-party code with its own SOURCES.json pinning.
        files = [p for p in sorted((SOURCE / 'review' / 'assets').rglob('*'))
                 if p.suffix in ('.js', '.html', '.css') and (p.parent.name != 'viewer3d' or p.name in ('viewer3d.js', 'loader.js'))]
        self.assertGreater(len(files), 8, 'did not find the review asset modules')
        # URL schemes trigger the drive-letter rule; strip them before scanning.
        scheme = re.compile(r'(?i)(?:https?|file|data):(?=//|;)')
        for rule_name, pattern, why in RULES:
            for path in files:
                for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                    if pattern.search(scheme.sub('x', line)):
                        self.fail(
                            f'{path.relative_to(SOURCE.parent.parent)}:{number} contains a '
                            f'{rule_name}: {line.strip()!r} -- {why}')


if __name__ == '__main__':
    unittest.main()
