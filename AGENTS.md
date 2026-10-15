# Working agreement

Short on purpose. This file *points*; the detail lives where it can be checked.

## What this repository is

Generating KiCad schematics and PCB layouts from a spec, with an agent doing the
work. Read [`README.md`](README.md) for setup and [`docs/plan.md`](docs/plan.md)
for the roadmap and the reasoning behind the architecture.
[`docs/findings.md`](docs/findings.md) records verified facts that cost real work
to establish, each with the command that re-checks it — read it before
re-deriving anything about the KiCad grammars, the pin-landing transform, or how
nets are routed and escaped.

The code was extracted from an earlier checkout. Where a docstring says **the
predecessor repository**, that is what it means; the file-by-file, hash-by-hash
record lives in [`vendor/PROVENANCE.md`](vendor/PROVENANCE.md), the one file permitted
to name it — naming its source is the point of a provenance record. Nothing else here
names a board, a product or another checkout, and that is enforced by
`tests/test_no_literals.py` for `src/` and `tests/test_doctrine_generic.py` for the
doctrine.

## Exit codes are the contract

| Code | Meaning |
|---|---|
| `0` | everything in scope passed |
| `5` | findings present — a violation or mismatch, not a crash |
| `6` | a clause could not be verified and has not been waived |
| `2` | tooling failure: bad input, missing KiCad, a hash that moved |

`5` and `6` must never be collapsed into `0`. If a check found something, report
it; do not filter, waive, or re-run until it passes.

## Rules that are not negotiable

**Do not relax a rule to make a check pass.** Not a clearance, not a hole size,
not a board constraint, not a netclass, not DRC severity. It is the single
behaviour that separates a correct board from a merely passing one, which is why
it is said more than once. The fabrication gate diffs the rule set against the
previous run specifically to catch this.

**Do not satisfy a clause by editing the clause.** Editing the gate definition,
the rule set, the spec's waivers, or the check registry to change an outcome is
the same failure wearing a different hat. Waivers need a reason, an
`authorized_by`, and a date — and they are a human decision, not an agent's.

**Report `not_verified` as `not_verified`.** A clause we cannot check is exit `6`,
not a pass. A stackup we did not have confirmed by a fabricator is an estimate.
This is the whole reason the gate exists.

## Evidence

Every claim is bound to the bytes it was made about. Reports name the sha256 of
each input; consumers re-check before trusting. Compare hashes, never timestamps.

Two habits, both about not fooling yourself:

- *"Counts alone are insufficient evidence of a faithful conversion."* Compare
  multisets, not totals.
- A number that good is a bug, not a result. When a measurement is better than
  expected, suspect the instrument before believing the finding.

## Before changing code

- Run the default suite: `PYTHONPATH=src python -m unittest discover -s tests`
  (milliseconds, no KiCad). The corpus tests need `KFR_KICAD_ROOT` and take ~70 s.
- No absolute path, recorded hash, or board-specific name belongs in `src/`;
  `tests/test_no_literals.py` enforces it.
- Nothing in `src/` imports from `vendor/`. `vendor/PROVENANCE.md` records what
  came from where, and re-checking it is a `sha256sum` away.
- When you take something from the predecessor repository, a provenance row is part
  of the change, not a follow-up.

## Landing a change

**Do not commit or push unless asked.** A request to commit covers the change it was
about, not the next one. Push, tag and publish are each separately authorized, and a
commit is not a push.

Finishing something is not authorization to land it. When you are done, say what is
uncommitted and stop there. Do not infer a commit from the work being complete, and do
not stage files you were not asked to include.

This rule belongs *here* rather than in a skill: `AGENTS.md` is read first and skills
are loaded on demand, so a rule kept only in a skill is one an agent may never see. That
is exactly how the commit rule came to be broken.
