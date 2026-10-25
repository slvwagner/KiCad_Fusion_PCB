---
name: hardware-release
description: Releasing a board for quotation, fabrication and assembly - the seven gates and the evidence each demands, the immutable prepared version with a separate pointer that advances, one identity driving every filename and mark, and the failure modes that let a release look finished while its bytes are wrong. Use when preparing, reviewing, packaging or ordering a manufacturing release of a board.
---

# Hardware release

What has to be true, and provable, before a board's bytes reach a fabricator or an assembly
house — and how a release is tracked so that "what did we order" is answered from a record
rather than from a recollection.

Board-independent.

## What this is not

The fabrication gate answers *is this board fit to fabricate*: resolution, netlist parity, ERC,
DRC, zones, exports, outline, drill, placement, notes. It runs against a board and reports
clauses.

This answers a different question: **may these particular bytes be ordered, and can you show
why.** The gate's clauses are inputs to that, never a substitute. A board that passes every fab
clause has not therefore been reviewed by the person who has to sign the order, and ordering is
still a human act — see the last rule below.

## The four rules the rest follows from

**A gate records evidence for particular bytes.** It does not pass because a script exited zero,
because a checklist is green, or because the CAD editor imported a file. Every gate's output is
one or more files with their hashes, attached to one revision of one design.

**Nothing advances because a tool succeeded.** Import success is recorded as import success. Page
generation is recorded as page generation. The completed review checklist is evidence *that a
review happened*, not a waiver of anything found later.

**The prepared version is frozen, and a separate pointer advances.** Corrections do not edit a
prepared version — they allocate the next revision. What moves forward over time is a mutable
pointer and a set of outside-the-folder records. This one rule is what makes "what did we hand
over, and what came back" answerable a year later.

**One identity drives everything, and it is not a filename.** A single allocated identity
determines the folder name, the file names, the library name, the printed board mark and the
machine-readable mark printed beside it. Renaming an outer archive is not establishing an
identity.

## Where a rule lives

| The question | The file |
|---|---|
| What are the gates, and what does each one demand | [release gates](references/release-gates.md) |
| What is frozen, what moves, how a release is identified | [release artifacts and identity](references/release-artifacts.md) |
| A gate looks green — what could still be wrong | [release failure modes](references/release-traps.md) |
| The mechanism this doctrine describes, as code | the `review` package (`src/kicad_fusion/review/`, CLI `kfr review`) |

Each release also has its own record set on disk. Two files are the entry points and both are
machine-read: the *prepared candidate* record, which is the authoritative statement of what was
handed over and what is still expected, and the *current pointer*, which selects the active
candidate. Read those before describing the state of a release, and never infer the state from
the newest timestamp in a directory — an intake folder commonly holds an older upload beside a
newer return.

## The one thing that cannot be automated

Ordering. Approval to order is a user act, recorded against exact bytes, and no script, checklist
or template may grant it. Whether a release is *quotation-ready* and whether it is *approved to
build* are different states, and a record may legitimately be one and not the other; say which
one you mean, and never let a green artifact imply the second.

Adapted from a working implementation on another design. The mechanism transferred; the values,
names and thresholds did not, and are deliberately absent here.
