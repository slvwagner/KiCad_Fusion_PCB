# Staged BGA escape strategy

Use this when local dogbones fit but some balls remain trapped, underside capacitors
block the via field, or a dense outer via ring prevents continuation. The reusable result
is the staged method and its checks. The dimensions and component moves recorded in any
one run belong to the board they were measured on, not to every BGA.

## Work in stages with a retained checkpoint

1. **Inventory and pin the baseline.** Bind the matching schematic, PCB, library
   and rules by hash. Expand grouped symbol pins into individual physical balls.
   Identify permitted spare signals, required no-connects and local exceptions.
   Freeze any borrowed routing adapter instead of importing another agent's
   changing implementation. Separate user copper from generated trial copper.

2. **Solve local access and decoupling together.** Start with a regular via
   candidate grid and the actual pad geometry on both faces. Keep drill/annulus
   obstacles through every traversed layer. Relocate obstructing bypass parts
   within the authorized scope, retaining their values and required local loops.
   Reserve clock, case-ground, power and other constrained connections before
   general signal escape. A regular grid preserves channels; arbitrary
   fine-offset legal vias can form barriers for neighboring balls, so **treat
   grid regularity as a routability property, not merely via legality**.

3. **Prove a local seed before extending it.** Account for every non-NC ball;
   connect short local support circuits and both terminals of moved capacitors.
   Keep the central decoupling that the part needs. A complete seed is a useful
   checkpoint, but is not proof of exterior access.

4. **Route signals to exterior corridors.** Use bounded multilayer searches to
   actual via/pad centres. Retain the intended routing directions and permitted
   layer use. Reserve space between exterior vias for subsequent tracks, rather
   than optimizing only minimum via spacing. For equal round vias, a straight
   channel needs centre spacing of at least `via diameter + trace width +
   2 × clearance`, plus practical margin. Check the real staggered arrangement;
   this formula alone proves no route.

5. **Repair the blocking neighborhood.** If a few balls remain trapped, inspect
   their obstacle corridors. Rip up only the related generated branches back
   to the local checkpoint, change the routing order, and retry within a time
   bound. Resetting a bounded set of interacting generated nets is the
   intervention that clears the last failed escapes. The successful ordering is
   recorded in the experiment report; it is **not a universal preferred order**.
   Preserve protected user routes.

6. **Verify actual power and ground fills.** Refill in the native checking CAD.
   Audit every package ball group on each rail, its local bypass returns and its
   circuit anchor. Antipads and minimum pour width can split an apparently
   continuous plane. Repair disconnected islands and refill again. A board can
   still need explicit rail joins and a case-ground return correction despite
   earlier successful signal escape. Record manufacturer-specific local exceptions.

7. **Add spare test access from connected copper.** Give each usable spare its
   own net and schematic symbol. Extend from a via demonstrably connected to
   that ball, placing an exposed probe land outside the package/body obstacles.
   Some branches need an additional layer transition to reach a clear pad site;
   **reserve the future pad's via clearance during that search**. Inspect
   schematic labels and title blocks; a valid netlist can still have unreadable
   or overlapping annotations.

8. **Clean, validate and freeze.** Remove redundant generated inner vias, duplicate
   segments and dead stubs without deleting exterior access. Materialize shared
   vertices and mid-trace via/pad contacts for the destination CAD. Check exact
   terminal centres separately from electrical connectivity. Refill and run
   DRC after geometry changes, then issue a source-bound per-ball audit. Freeze
   the checked route for deterministic replay into matching native documents.

Keep named checkpoints at the baseline, complete local seed, exterior escapes,
filled-rail repair and final access/cleanup stages. Each accepted checkpoint
needs source hashes and its applicable verification. Retain failed settings and
outcomes as experiments; **do not label them accepted snapshots**. Package the
latest checked state with its matching schematic, board, library and previews,
preserving the previous review. More track segments or fewer airwires are not
acceptance.

## Acceptance evidence and regression traps

- The per-ball audit follows each ball's **connected component**. Finding any
  same-net exterior via or test pad elsewhere in the file does not establish
  access. Include negative tests with disconnected same-net vias and pads.
- Building that audit is itself a place to fool yourself. On one 196-ball package,
  three constructions gave three wrong answers before the fourth was believable:
  joining coincident track ends but **not the two ends of the same track** (120 of 196
  balls read as "outside"); **ignoring filled pours**, so 20 GND balls read as lost;
  and counting the **pour node**, which has no position, as a node outside the package,
  which made every ball "connected". Model pours per layer, join a track's own ends,
  and keep the pour node out of the exterior test — then require the audit to report a
  known-good ball correctly before quoting its zeroes. A gate that returns a plausible
  number is not evidence until its construction has been checked against a case it
  must win.
- Bind filled geometry and native checks to the exact source/check-board hashes,
  and test rejection of changed source files and changed fill files.
- Distinguish signal escape, local circuit connection, exposed test access and
  required NC. Use explicit copper to prove signal access; use actual fills
  when evaluating the supply/ground distribution.
- Check all terminal assignments and exact route endpoints as well as DRC.
  A capped unconnected report is not a complete remaining-join count. Inspect
  reported new item pairs even when aggregate error counts do not increase.
- A local fanout acceptance does not accept the full board. Differential-pair
  geometry, return paths, decoupling impedance and power/current capacity need
  their own checks. Plan coupled high-speed escapes early where required; a
  high-speed pair still needs that engineering despite both pins being connected.
- Converted KiCad checks and archive readback do not prove a successful live
  Fusion import or a synchronized 3D board. Record those states independently.
- Package-specific no-connect recommendations are checked against the
  manufacturer's no-connect and ball tables for the exact part and package,
  alongside that part's manufacturer hardware guide. **Recheck the exact
  manufacturer guidance for a different part or package.**

## A finished escape carries a per-ball audit and bound evidence

- A per-ball table in which every physical ball appears with its function, net,
  classification, route/access endpoint, layers, connected status, and any
  manufacturer exception or remaining blocker. A per-class summary accompanies
  it: used signals, usable spare signals, local supply/ground/clock support, and
  manufacturer-required no-connects, each with its ball count and checked result,
  plus a total against a failed-ball count.
- A failed-ball count of zero, and a distinction drawn between signal escape,
  local circuit connection, exposed test access and required no-connect.
- Terminal endpoints checked at their exact centres with no off-centre or
  edge-only findings; every physical pad centre/net assignment matched; every
  schematic sheet netlist and the root netlist matched.
- Negative access and hash-binding regressions passed, not merely asserted.
- Fresh fill and native board checks with no shorts and no copper-clearance
  violations; the other findings reported as remaining findings, and the full
  board's remaining terminal-group joins reported separately from the local
  fanout result.
- The existing stack and rules retained: no new via technology, smaller drill,
  shrunken annulus or relaxed rule appearing as a completion technique.
- Every number bound to the source and check-board hashes it was measured on,
  stated as historical evidence for that exact board — not evidence for a
  modified board, and not an electrical qualification.

## A generated ring is not a substitute for a proven dog-bone fan-out

A regular via ring is worth building when the field has space. It is not automatically
cleaner than the fan-out that is already there, and on a fine-pitch part the two are not
equally able to exist.

Measured on a 14 × 14 BGA at **0.8 mm pitch with 0.4 mm circular lands**, six layers, 189
connected balls: three concentric rings at 10.5 / 12.0 / 13.5 mm were generated, the 15 mm
region cleared, and every non-spare ball routed to its own ring via. The best configuration
escaped **62 of 189**. The same field already carried the designer's fan-out — 89 vias inside
6 mm, 87 of them 0.4/0.2 at the diagonal midpoints between four balls.

The reason is geometric, not tuning. Between four 0.4 mm circular lands at 0.8 mm pitch the
free corridor is 0.366 mm from a land centre; a 0.4 mm via needs 0.325 mm, so the fan-out via
*fits only* at the diagonal midpoint, and a 0.6 mm via never fits at all. A router that models
those lands as squares, or applies a hole-clearance term to an SMD land, cannot reproduce the
corridor and fails every interior ball. Those two modelling faults were found by building the
ring and measuring it — which is the argument for measuring a rebuild on a copy, not for
adopting one.

**Rule.** Before replacing an existing fan-out, count what is there (vias per ball, per
radius, per size) and try the replacement on a copy. Adopt it only if it escapes at least as
many balls with no additional modelling assumptions. A generated ring that escapes a third of
the balls has not cleaned up the fan-out; it has deleted two thirds of it.
