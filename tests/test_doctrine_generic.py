"""Prove the doctrine layer names no board, no product and no other checkout.

The engine is kept generic by ``test_no_literals.py``.  Its *doctrine* -- the skills,
the findings, the working agreement -- had no such guard, and drifted: it claimed to
be board-independent while carrying one board's names and measurements throughout.

This is the same kind of guard as ``test_no_literals.py`` and for the same reason: a
test rather than a convention, because a convention does not fail a build.  Each rule
bans a *class* of token, not a word, so ordinary prose is never caught.

Two deliberate escapes:

``vendor/`` is not scanned at all.  It is a quarantined provenance vault -- frozen,
hash-bound by ``vendor/PROVENANCE.md``, and naming its source is the entire purpose
of that file.  Nothing outside ``vendor/`` may carry those names.

A line may license a banned token with ``provenance: predecessor``.  Doctrine is
allowed to say a rule was measured somewhere; it is not allowed to name the board it
was measured on in place of stating the rule.  The marker makes that choice explicit
and greppable instead of silent -- and it is tested, so it cannot rot into a comment
nobody dares use.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Scanned wholesale.  vendor/ is deliberately absent -- see the module docstring.
TREES = ('skills', 'docs', 'tools')
FILES = ('README.md', 'AGENTS.md')
SUFFIXES = ('.md', '.py', '.html', '.sql', '.txt', '.yaml', '.yml', '.cfg')

# A line carrying this is licensed to name the predecessor.
ESCAPE = 'provenance: predecessor'

RULES = [
    (
        'source-project name',
        re.compile(r'wagniusMotion|MotionController|teensy', re.IGNORECASE),
        'doctrine must not know which project it came from',
    ),
    (
        'board or part name',
        re.compile(r'RT1062|MIMXRT1062|IO16C|DI16DO8|IO16|flex16|bank-4', re.IGNORECASE),
        'state the rule, not the board it was measured on',
    ),
    (
        'board net name',
        re.compile(r'VIO_REF\d|VIO_SELECTED\d|VIN24|MCU_SPARE|BISS_DATA|IO16_EN'),
        'a net name from one design is evidence, not doctrine',
    ),
    (
        'absolute path into another checkout',
        re.compile(r'[A-Za-z]:[\\/]Projects[\\/]'),
        'a rule that only runs from one checkout is not a rule',
    ),
    (
        'workspace directory name',
        # The guard cannot mechanically tell an *illustration* of a Windows path form --
        # which a skill about MSYS paths legitimately needs -- from a *reference* to a
        # particular checkout.  So this rule is narrow: the drive-letter form above, plus
        # this one directory name, which is where a reference kept surviving after the
        # prefix was genericised.
        re.compile(r'_routing-par'),
        'doctrine may show a path form, but not point at a workspace',
    ),
    (
        'hardcoded eventlog database name',
        re.compile(r'wagnius_engineering_events'),
        'a tool that only works for one project is not a tool',
    ),
]


def _files():
    """Every file of the doctrine layer, in a stable order."""
    found = []
    for tree in TREES:
        found.extend(path for path in (ROOT / tree).rglob('*')
                     if path.is_file() and path.suffix.lower() in SUFFIXES)
    found.extend(ROOT / name for name in FILES)
    return sorted(found)


def offences(text):
    """``(line number, rule name, line)`` for each banned literal not licensed."""
    for number, line in enumerate(text.splitlines(), 1):
        if ESCAPE in line:
            continue
        for rule_name, pattern, _ in RULES:
            if pattern.search(line):
                yield number, rule_name, line
                break


class DoctrineGenericTest(unittest.TestCase):

    def test_the_scan_actually_reads_the_doctrine(self):
        # A guard that silently scans nothing is worse than no guard.
        files = _files()
        self.assertGreater(len(files), 20, 'did not find the doctrine layer')
        text = ''.join(path.read_text(encoding='utf-8', errors='replace')
                       for path in files)
        self.assertIn('## Exit codes are the contract', text)
        self.assertTrue(RULES, 'a guard with no rules enforces nothing')

    def test_no_banned_literals_in_the_doctrine(self):
        for path in _files():
            text = path.read_text(encoding='utf-8', errors='replace')
            for number, rule_name, line in offences(text):
                self.fail(
                    f'{path.relative_to(ROOT)}:{number} carries a {rule_name}: '
                    f'{line.strip()!r} -- this rule bans it. Genericise the line, or '
                    f'license it with {ESCAPE!r} if it is genuinely provenance.')

    def test_every_rule_matches_its_own_positive(self):
        # A rule that matches nothing enforces nothing, and would pass every scan
        # above for the wrong reason.
        samples = {
            'source-project name': 'measured on MotionController_teensy_4.1',
            'board or part name': 'the RT1062 fanout came back unroutable',
            'board net name': 'net VIO_REF4 never closed',
            'absolute path into another checkout': r'runs from D:\Projects\x\y.py',
            'workspace directory name': r'the script at C:\work\_routing-par\v.py',
            'hardcoded eventlog database name':
                "database='wagnius_engineering_events'",
        }
        for rule_name, pattern, _ in RULES:
            with self.subTest(rule=rule_name):
                self.assertTrue(pattern.search(samples[rule_name]),
                                f'rule {rule_name!r} does not match its own sample')

    def test_the_escape_hatch_licenses_a_line(self):
        # The escape is part of the contract, so it is tested, not trusted.
        banned = 'a rule measured on RT1062'
        self.assertTrue(list(offences(banned)), 'the escape test needs a banned line')
        self.assertFalse(list(offences(f'{banned}  <!-- {ESCAPE} -->')),
                         'the escape marker did not license its own line')


class BoundaryTest(unittest.TestCase):
    """``src/`` reaches ``vendor/`` through one named adapter, and no other module.

    Stated three ways in the repository and previously untrue: the package root and
    the README said flatly that nothing in ``src/`` imports from ``vendor/``, while
    ``emit/legacy_sch.py`` does exactly that, by design, to serve ``kfr convert``.
    A rule that is false is worse than no rule, so here it is scoped and enforced.
    """

    ADAPTER = 'emit/legacy_sch.py'

    # A quoted path segment, or the vendored module's own name.  Docstring prose that
    # merely says "import from vendor/" is not a reach and is not matched.
    REACHES = re.compile(r"""['"]vendor['"]|kicad_schematic_export""")

    def test_only_the_adapter_reaches_the_vendored_code(self):
        source = ROOT / 'src' / 'kicad_fusion'
        offenders = []
        for path in sorted(source.rglob('*.py')):
            relative = path.relative_to(source).as_posix()
            if relative == self.ADAPTER:
                continue
            for number, line in enumerate(
                    path.read_text(encoding='utf-8').splitlines(), 1):
                if self.REACHES.search(line):
                    offenders.append(f'{relative}:{number}: {line.strip()}')
        self.assertEqual(
            offenders, [],
            f'only {self.ADAPTER} may reach vendor/; these do not go through it:\n'
            + '\n'.join(offenders))

    def test_the_adapter_really_does_reach_it(self):
        # Without this, the test above passes if the adapter is renamed or removed,
        # and the boundary would be guarding nothing.
        adapter = (ROOT / 'src' / 'kicad_fusion' / self.ADAPTER).read_text(encoding='utf-8')
        self.assertTrue(self.REACHES.search(adapter),
                        f'{self.ADAPTER} no longer reaches vendor/ -- is it still the adapter?')


if __name__ == '__main__':
    unittest.main()
