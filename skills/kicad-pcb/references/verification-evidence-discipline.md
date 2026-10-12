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

Related: **a capped report is not a total.** A truncated unconnected-items list that stays
constant while connections change is unusable as a per-net delta. Use an independent measure —
filled-connectivity group counts — for that.

## Compare multisets, not totals

Equal counts do not prove a faithful conversion. Compare the *multiset*: which items, of which
types. An aggregate can hide a swap.

## Fix the design, not the rule

When geometry blocks a route, the answer is a placement, fanout, or pin-assignment change.
Relaxing a clearance, a netclass, a hole size or a DRC severity changes the thing under test.
Report the blocked condition; never edit the check.

The same applies to the evidence itself: bind every reported number to the bytes it was made
about, name the command that produced it, and never present a planned change as a measured one.
