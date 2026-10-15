"""Every skill's entry point must name the references that skill holds.

A reference is only doctrine if a reader can find it.  ``SKILL.md`` is the entry point --
it is what an agent loads -- so a reference its own index never names is a file on disk
and nothing else: committed, reviewed, and invisible to the agent it was written for.

That is not hypothetical.  The predecessor repository accumulated 21 reference files and
never wrote a ``SKILL.md`` at all, so the whole set was reachable only by someone who
already knew it was there.  And the first run of this guard found two more, both in skills
carried into this repository: an index that was 9 of its 10 files complete, and a handover
contract that only a prose section paraphrased.

Nothing fails when this happens.  The file is present, the suite is green, and the
knowledge is simply unreachable -- which is why this is a test rather than a convention.

Scope is ``references/`` alone.  A script or a template is found by browsing the skill
directory; a reference is found by being pointed at.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / 'skills'
INDEX = 'SKILL.md'
REFERENCES = 'references'


def skills():
    """Every skill directory, in a stable order."""
    return sorted(path for path in SKILLS.iterdir() if path.is_dir())


def unnamed(text, names):
    """The ``names`` that ``text`` never mentions.  The whole check, as a function.

    Split out so the check can be tested against a case it must fail, rather than only
    ever being run against a tree that happens to be correct today.
    """
    return sorted(name for name in names if name not in text)


def unnamed_references(skill):
    """Reference filenames that ``skill``'s own index never names."""
    index = skill / INDEX
    if not index.exists():
        return []
    text = index.read_text(encoding='utf-8', errors='replace')
    return unnamed(text, [path.name for path in (skill / REFERENCES).glob('*.md')])


class SkillIndexTest(unittest.TestCase):

    def test_the_scan_actually_reads_the_skills(self):
        # A guard that silently scans nothing is worse than no guard.
        found = skills()
        self.assertGreater(len(found), 5, 'did not find the skill tree')
        text = ''.join((skill / INDEX).read_text(encoding='utf-8', errors='replace')
                       for skill in found if (skill / INDEX).exists())
        self.assertIn('via-geometry-and-masks.md', text)

    def test_every_reference_is_named_by_its_own_index(self):
        for skill in skills():
            for name in unnamed_references(skill):
                self.fail(
                    f'{skill.relative_to(ROOT).as_posix()}/{REFERENCES}/{name} is not named '
                    f'in {skill.name}/{INDEX} -- an agent loading this skill is never told '
                    f'the file exists. Link it from the index, or delete it.')

    def test_references_without_an_index_are_a_failure(self):
        # The predecessor's exact disease, and the reason the test above is not enough:
        # a skill with no SKILL.md at all reports nothing unnamed, because there is no
        # index to check against.
        for skill in skills():
            held = list((skill / REFERENCES).glob('*.md'))
            if held:
                self.assertTrue(
                    (skill / INDEX).exists(),
                    f'{skill.relative_to(ROOT).as_posix()} holds {len(held)} reference(s) '
                    f'but no {INDEX} to reach them from')

    def test_the_check_catches_an_unnamed_reference(self):
        # The guard is worth nothing if it cannot fail.  A named reference passes, an
        # unnamed one is reported, and the report names exactly the file that is missing.
        index = 'see [ground return](references/ground-return.md)'
        self.assertEqual(unnamed(index, ['ground-return.md']), [])
        self.assertEqual(unnamed(index, ['ground-return.md', 'thermal-vias.md']),
                         ['thermal-vias.md'])


if __name__ == '__main__':
    unittest.main()
