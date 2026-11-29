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

## Read what is already here before you build

Before writing a tool, a script, a check or a one-off, **open the ones that already
exist** — `tools/`, the worktree's own scripts, and `docs/findings.md` — and read their
**docstrings**, not their names. A file named for your problem usually *is* your
problem: already solved, already rejected, or already measured.

The same is true of the **doctrine**, and it is the larger half. `skills/` is this
repository's knowledge layer — 25 procedures under `kicad-pcb/references/` alone — and it
holds the procedure you are about to invent more often than not. **Read the doctrine
before you plan**, not after you have built something: `skills/README.md` says which
skill is for what, and every reference there is board-independent by construction.

Measured twice in one session: a repeated-circuit placement procedure was re-derived from
scratch although `kicad-pcb/references/repeated-circuit-placement.md` already states it,
down to the sentence that settles the question — *"Pair the placement with a scoped
routing trial; component fit alone does not establish routing"* — and a DRC fact was
re-derived although `docs/findings.md` already carried it. Reading the scripts but not
the knowledge layer is the same defect at a larger scale, because the knowledge layer is
where a *procedure* lives, not just a tool.

The second half of that failure deserves naming: both re-derived items were then promoted
into curated doctrine by the agent that had re-derived them. `learnings-recorder` forbids
that, and gives the reason — a wrong line in a skill degrades every future session that
loads it, silently. Recording a learning and promoting one are different acts, and
promotion is not the recorder's.

The docstrings here record rejections and the numbers behind them; a name records
nothing. Measured example: a grid-search re-pack was rejected and its docstring says
why, in the sentence a later agent needed — *"a placement pass that also moves retained
parts and carries the fanout copper with each part"* — and that agent still re-derived
it, from scratch, over a session. **Re-deriving work this repository has already done
and written down is a defect, not diligence**, and the second version is usually the
weaker one.

Where a tree has no index, generate one before you read it:

```bash
python tools/inventory.py <directory>        # writes TOOLS.md beside the scripts
python tools/inventory.py <directory> --check  # exit 5 when the index is stale
```

It lists every script with the first line of its docstring and a status **inferred from
that docstring** — `reverted`, `legacy`, `experimental`, `active` — plus the sentence
that caused a non-active status. Rejected work is the most valuable row in it, which is
why the status is inferred rather than hand-kept: a maintained column drifts, and an
index that is believed while wrong is worse than no index.

## Test projects contain data, not tooling

The repository owns every runnable tool. External trial/test projects contain CAD,
configuration, models and generated evidence only; do not create or run local
Python, shell or JavaScript automation there. Generalize a missing capability in
`src/` and invoke it from this checkout. Preserve historical local scripts in a
hash-checked archive outside the test project before retiring them. Generated
review HTML is an output artifact, not an alternative source of tooling.

Keep the opposite boundary just as explicit: the repository owns reusable
operations, schemas, validators, UI, tests and generic documentation. The playground
owns actual component values, schematic notes, revision recipes, engineering
decisions, CAD files, project configuration, chat history, attachments and generated
reports. A reusable operation must receive these values as inputs, never embed them
as defaults or special cases for a particular project.

Tests may contain small synthetic fixtures, but use neutral example names and
values rather than copying a live project's decisions. In change summaries,
distinguish the reusable capability from the project data that invokes it. Adding
an operation such as "rewrite a hash-pinned note" belongs here; the recipe naming
the actual note and its replacement belongs in the playground.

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

## Software release generalisation review

Before preparing a software release tag or publication, complete
[the generalisation review](docs/generalisation-review.md) against the candidate
and its built distribution, and record the result under `docs/releases/`.
A passing unit suite does not replace this review. Unresolved findings block
release; missing required evidence remains `not_verified`. Project-specific audit
evidence stays in its playground. Commit, tag and publication still each require
explicit authorization.

## Reference review feature preservation

The selected reference review is a behavioral contract, not only a visual theme.
Preserve usable controls in their expected panels and port UI, backend, data and
tests together. Do not drop, relocate away, or simplify features without discussing
the change with the user. Keep unimplemented and unverified capabilities explicit
in the parity ledger; a matching button count does not establish parity. Fixture
boards contain data, while reusable behavior belongs in this shared library.
