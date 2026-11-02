# Verification and evidence discipline

How to make a routing, placement or gate result trustworthy: how a finding is named, what a
permanent failure means, and what a waiver may and may not do. Board-independent.

Written after three parallel workstreams hit the same failure classes independently.

## Name every failure, and bind the name to a runnable detector

A finding with no name is invisible. A name with no detector is an assertion. Keep a registry
of failure modes in which every entry carries:

- `id` — the stable name used in reports;
- `detector` — the *runnable* predicate or script that produces it;
- `match` — the exact value that detector emits;
- `clause` — the check that owns it.

**Enforce the binding with a test, not a convention.** An entry naming a detector that does not
exist, and a finding with no registry entry, are both bugs — make both fail the build. That is
what makes "nothing was silently dropped" checkable rather than merely claimed.

## A check that can never pass is a bug in the check

Found here: an export check required *all* of several mutually exclusive artefacts (a `.csv`
**and** a `.pos`, an `.ipcd356` **and** a `.net`) instead of any one of them. It could never
pass, and it reported a permanent failure that read like a design defect.

**Before trusting a permanent failure, prove the check can succeed.** A negative result that no
input could ever satisfy is an instrument fault, not a finding. Use a positive control: run the
predicate against a case you already know is good, and show it returns true.

This applies directly to routing and placement feasibility probes. A predicate reporting "no
legal via anywhere", "no opening move", or "no path" must be shown to return *true* on a
known-good case before its zeros may be believed. Several hundred measured zeros are only
evidence if the instrument can say yes. Measured in a sibling workstream: a legality gate
rejected a **zero-displacement** move — a move of (0,0) cannot be illegal — and a maze router
failed to route its own control net, which meant every `no_grid_path` verdict it had produced
was worthless until it was fixed.

## Soft clauses must never flip a hard verdict

Separate clauses that are *measured* from clauses that are *estimated*:

- **Hard clauses** — netlist parity, ERC, DRC, exports, geometry. They fail the design. They do
  not take waivers.
- **Estimate clauses** — impedance, ampacity, thermal, assembly DFM, mechanical fit. Until a
  fabricator or a measurement makes them hard they are `not_verified`, and they stay visible.

A waiver may only ever touch an estimate clause. **Assert that waiving every estimate still
cannot turn a failing design green** — otherwise the waiver mechanism is a way to launder a
failure into a pass. Implemented here: waiving all five estimates still exits 6, because the
board clauses are hard and unwaivable.

## A waiver needs a reason, an authorizer and a date

Refuse a malformed waiver, and refuse one aimed at a hard clause. A waiver is a **human
decision**: surface it and stop. An agent does not grant itself one.

## Absence of evidence is a result, not a gap — say which

"Every candidate failed before a board was produced, so there is no DRC delta" is a **result**.
"I did not get as far as running DRC" is a **gap**. Report them differently; collapsing the two
throws away the value of the first.

## Suspect the instrument first

When a measurement disagrees with expectation, or with someone else's, check the measuring tool
before believing the exception. Measured here: a count reported 38 where the true value was 30,
because it counted the file's own explanatory comments and entries sharing a detector. The
instrument was wrong, not the number.

The same applies to a **model**, not only to a counter. Measured here: one clearance checker held two
representations of the same object — the copper already on the board, and the pads of the part being
moved — and modelled a plated through-hole pad on *every* copper layer in the first and on *one* layer
in the second. Every "clear" verdict it returned for a moving part was therefore silent about the
layers it had never looked at. **When a checker accepts a position, ask what it modelled**, and compare
its own two representations of one object against each other before believing either.

State the limit honestly: on the board in hand no such collision was realised at the current
positions, so that is a defect in the model rather than a measured failure — and it is worth recording
anyway, because a checker that cannot see a layer will accept a position on it.

Related: **a capped report is not a total.** A truncated unconnected-items list that stays
constant while connections change is unusable as a per-net delta. Use an independent measure —
filled-connectivity group counts — for that.

## Compare multisets, not totals

Equal counts do not prove a faithful conversion. Compare the *multiset*: which items, of which
types. An aggregate can hide a swap.

## A finding count carries its engine

A DRC count belongs to the version that produced it, so a baseline is only a baseline on the
engine it was measured with. Measured on one unchanged board: **412 findings under one engine
version, 450 under the next.** The 38 extra were 36 `silk_over_copper` and 2 `hole_clearance` —
and 15 `silk_overlap` items kept their count while their message changed from "Silkscreen
overlap" to "Silkscreen clearance", which no comparison of counts by type can see.

**Re-measure the baseline on the engine you are asserting against.** A *delta* is not portable
either: one rearrangement of one board measured **+151** on the older engine and **+217** on the
newer, because the added findings were not confined to a class the two engines disagree on — it
also reported 5 more `shorting_items`, which is not a cosmetic difference.

So name the engine with every count, the way a hash is named with every file. And when a change
is measured, re-baseline rather than reuse: a delta carried across versions has two errors in it.

**Keep the pinned engine installed**, because a baseline outlives its engine only as a quotation.
Measured here: the older engine was uninstalled the same day the numbers above were taken, and the
412 baseline became underivable in a single step — checkable only against stored reports, never
again against the tool. A number whose instrument is gone is a number nobody can check.

## Fix the design, not the rule

When geometry blocks a route, the answer is a placement, fanout, or pin-assignment change.
Relaxing a clearance, a netclass, a hole size or a DRC severity changes the thing under test.
Report the blocked condition; never edit the check.

The same applies to the evidence itself: bind every reported number to the bytes it was made
about, name the command that produced it, and never present a planned change as a measured one.

## A production check closes only on its production artifact

Where a design's truth lives in another tool's output (the Fusion CAM, a
fab's drill report), the check that closes it must ingest **that**
artifact and verify against the saved design — a KiCad-side export, a
browser checkbox or a report the pipeline produced itself can keep a gate
open at most; it can never be the evidence that closes it. Measured in the
sibling's USB-slot release work (2026-11-02): the gate stayed explicitly
open ("keep native Fusion USB production verification explicitly open")
until the actual Fusion CAM ZIP was ingested and compared — a drill-file
assertion or a checkbox would have closed it falsely. Same law the
one-shot/referee rules obey: an unverified clause reports `not_verified`,
never a pass.
