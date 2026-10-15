"""The working agreement must state the rules the repository actually depends on.

A rule kept only in a skill is a rule an agent may never read: ``AGENTS.md`` is read
first, skills are loaded on demand.  The commit rule was exactly that -- correct, written
down in ``concurrent-agent-repo-work``, and unread, so an agent committed work nobody had
asked it to commit.  The prose was never the problem; the prose being in the wrong file
was.

So this checks that the agreement *says* what it must say.  It cannot check that anyone
obeys it -- no test can -- but it can stop the statement from being quietly dropped, which
is how the rule became invisible in the first place.

Every rule here is one the repository would be wrong without, so the list is short and it
should stay short.  Adding to it is a claim that an agent who never reads the skills must
still be told this.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGREEMENT = ROOT / 'AGENTS.md'

# (name, pattern, why it cannot live only in a skill)
REQUIRED = [
    (
        'the commit rule',
        re.compile(r'[Dd]o not commit or push unless asked'),
        'an unasked commit is the failure this rule exists to prevent, and it was '
        'previously stated only in a skill',
    ),
    (
        'the exit-code contract',
        re.compile(r'`5` and `6` must never be collapsed'),
        'collapsing a finding into a pass is the one thing the gate exists to prevent',
    ),
    (
        'that a rule is not relaxed to pass',
        re.compile(r'[Dd]o not relax a rule to make a check pass'),
        'a relaxed rule converts a defect into a silence',
    ),
    (
        'that a clause is not edited to pass',
        re.compile(r'[Dd]o not satisfy a clause by editing the clause'),
        'editing the check to change the outcome is the same failure wearing a hat',
    ),
    (
        'that a waiver is a human decision',
        re.compile(r'human decision, not an agent'),
        'an agent granting itself a waiver is how a gate stops meaning anything',
    ),
    (
        'the prior-art rule',
        re.compile(r'[Rr]ead what is already here'),
        'an agent that never opens the existing tools re-derives work this repository '
        'has already done, measured and rejected -- which is how one of them spent a '
        'session rebuilding a tool whose own docstring held the answer',
    ),
    (
        'the doctrine-first rule',
        re.compile(r'[Rr]ead the doctrine\s+before you plan'),
        'the prior-art rule named scripts and docstrings and left out the knowledge '
        'layer, which is where a procedure normally lives -- an agent following it to '
        'the letter still re-derived two things `skills/` and `docs/findings.md` '
        'already stated, and then promoted its own versions into curated doctrine',
    ),
]


def missing(text):
    """Names of the rules ``text`` does not state."""
    return [name for name, pattern, _ in REQUIRED if not pattern.search(text)]


class WorkingAgreementTest(unittest.TestCase):

    def test_the_agreement_is_actually_read(self):
        # A guard that silently reads nothing is worse than no guard.
        text = AGREEMENT.read_text(encoding='utf-8', errors='replace')
        self.assertIn('# Working agreement', text)
        self.assertGreater(len(text), 1000, 'the agreement is too short to be one')

    def test_the_agreement_states_every_rule_it_must(self):
        text = AGREEMENT.read_text(encoding='utf-8', errors='replace')
        for name in missing(text):
            why = next(reason for rule, _, reason in REQUIRED if rule == name)
            self.fail(f'AGENTS.md no longer states {name} -- {why}. The rule is only '
                      f'useful where it is read, so restore it here.')

    def test_the_check_catches_an_agreement_that_drops_the_rules(self):
        # The guard is worth nothing if it cannot fail.  An agreement stating none of
        # them is reported in full, one rule absent is reported alone, and the decoy
        # proves the patterns are not matching everything.
        self.assertEqual(missing('# Working agreement\n'),
                         [name for name, _, _ in REQUIRED])
        self.assertEqual(
            missing('Do not commit or push unless asked.\n'),
            [name for name in ('the exit-code contract', 'that a rule is not relaxed to pass',
                               'that a clause is not edited to pass',
                               'that a waiver is a human decision',
                               'the prior-art rule',
                               'the doctrine-first rule')])


if __name__ == '__main__':
    unittest.main()
