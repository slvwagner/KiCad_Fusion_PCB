# Clearance rule classes for same-net copper

Why a clean electrical-clearance result is not a physical-spacing result: same-net copper still
obeys spacing rules, and the clearance classes are separate rules that a copper-only check does not
inherit. Board-independent.

## Same-net copper obeys physical spacing, which electrical clearance does not cover

Two objects on the **same net** still have a physical spacing requirement, so a copper check that
**skips same-net pairs** proves nothing about them — and a check that looks only at *newly added*
items proves nothing about the copper that was already there. Existing vias near pads are exactly
the case both habits miss.

KiCad separates the rule classes: `clearance` is the electrical clearance, while
`physical_clearance` (copper to copper) and `physical_hole_clearance` (copper to hole) are different
classes, and **both also apply to same-net objects**. A verification copy carrying no
`physical_clearance` rule for same-net SMD/via pairs will return a clean *electrical-clearance*
result, and **that result does not establish physical-spacing compliance**. **A passing test count
is not coverage** — a suite can pass while a whole rule class is absent from the rule set.

Check every via against SMD copper on **both outer faces**, including **mirrored parts** and
**same-net pairs**. Use the design's own stored rule value — its `mdSmdVia` value (0.125 mm) — with
the via annulus calculated rather than assumed, and mirror the same rule class into any independent
verification copy. **Prove coverage by adding the missing rule to an unchanged copy and reproducing
the same findings.**

**Fix the design, not the rule.** No source design rule, placement, pad geometry or component
library is relaxed or changed to make a spacing check pass.

## A dedicated via that breaks the rule is removed, not kept

Found here: a marked same-net SMD/via finding was a **copper gap below the rule value** — a
violation. A second object sat **exactly at the stored limit**, which is *not* a violation in the
source model: below the value is a violation, at the value is not.

The corrections are the reusable ones:

- **Remove the dedicated via and its stub under a bypass capacitor**, and use the shared ground pour
  and the existing plane connections instead. A dedicated via per ground pad is not the default.
- **A retained return via can be moved** to gain clearance rather than removed.
- **When an old fanout is removed, add the shared connection that replaces it.** Removing a fanout
  without a replacement trace left only one thermal spoke; a short connection to an existing shared
  ground via restored the thermal result. The packager **rejects a removed or moved via that leaves
  an unexpected additional branch**, so check the result of the edit.

A ground net is not an exemption: a whole-board audit found same-net violations **all on the ground
net**, and the class includes **drill-to-SMD overlaps**, not only copper-to-copper gaps. Adding the
missing same-net rule to an unchanged copy reproduced every one of them.

## Enforce the rule where the search decides, not only where the check refuses

A router that treats same-net copper as free does not merely omit a clearance check. Its
obstacle model decides what copper is *proposed*, so the illegal geometry is created first and
judged afterwards — and the cost appears as abandoned nets and silent retries rather than as a
report.

Measured on a six-layer rework board after the rule had been added to the verifier only: the
first fresh proposal put a via at a same-net pad centre and was refused — correctly — but the
search kept proposing that class of route, because its raster skipped every same-net item
before marking anything. The rule had to go into the raster as well: a **same-net SMD pad
blocks a via**, while same-net copper still does not block a track. The router and the verifier
should disagree only when one of them is wrong, so each is given the rule independently.

| Where the rule lives | What it decides | If it is missing |
| --- | --- | --- |
| the search's obstacle model | what copper is proposed | legal-looking routes discarded afterwards, or nets abandoned |
| the verifier on new copper | what is accepted | illegal copper reaches the board |
| the census over existing copper | what is already there | the board keeps a defect the router no longer creates |

A router fix does not repair existing copper. On the same board, after the router was
corrected, the census over the whole board still found **487 same-net SMD/via findings** across
1,136 vias and 2,023 SMD pads — **423 vias involved**, **450 of the findings at zero gap** (the
via wholly inside its own pad), 37 marginal, and **no foreign-net findings at all**. The board
was clean everywhere the old model looked, and crowded everywhere it did not. The three
populations are repaired differently — an in-pad via is a design decision about that pad, a
marginal one is a spacing repair — so classify the findings before acting on them.

**Via size is part of the rule.** A router free to choose a larger via than the design's own
fan-out uses will put it into a land the fan-out fits. Take the via diameter and drill from the
design and enforce its minimum; do not let a search grow its way around a tight pitch.

Re-check:

- Ask the *obstacle model*, not only the verifier, for a via at a same-net pad centre, and
  require it to be refused.
- Run the census on a board that has existing copper, and require every finding classified as
  inside-the-pad, marginal or foreign.
- Route one pair after the change and require that no via inside any pad is proposed at all. A
  fix that only rejects afterwards has moved the cost, not removed it.

## Name the classes you did not check, and never call a source-check pass fabrication-ready

**Rebuild connectivity before you refill.** A zone filler that runs straight after copper is
added works from the connectivity the board had when it was loaded, fills as if the new copper
were not there, and the pour then overlaps it. Measured: one routed board carried 168 new
findings, every one "new track or via against a filled zone", across four zones and two classes;
rebuilding connectivity and refilling the *same* board left 1,029 findings against the 1,043 it
started from. A refill is not a repair step that can be trusted without that call.

**Re-run zone fill and DRC after every via move.** Fresh fill on the corrected design showed zero
disconnected ground terminals and zero via/SMD clearance violations, while the separate classes —
incomplete thermals, marking findings — remained and were reported as remaining rather than
absorbed.

A package-hole check is its own class. **A copper-clearance audit misses circular non-plated hole
clearance**, which needs the design's own hole rule value — the unchanged 1.016 mm
`mdCopperDimension` rule. Those findings were **identical before and after** the via corrections — a
via fix does not touch a hole-clearance finding — and they stay **unresolved and unwaived**.

**Counts are not comparable across tools.** A second tool grouped through-hole items differently
and modelled plated slots, so its hole-finding count did not map one-to-one onto the first tool's
error count. Compare the classes and the items, not just the totals.

**A source rule check does not model every overlap check, custom rule, pour interaction or
arbitrary milling contour.** Say which categories were not expanded, and treat native ERC/DRC after
upload as necessary — a clean source check does not declare a board fabrication-ready.

Bind the evidence by hash to the board, the project and the custom-rule file; **removing or changing
the custom rules invalidates that evidence**. Guard against reusing a DRC report produced with a
different rule set. Run the CAD tool in background subprocesses with task-local configuration and
crash-dialog suppression; **do not drive it through shared mouse or keyboard input**.

References: [Fusion copper clearance](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-GENERAL-RULES-COPPER-CLEARANCE.htm)
includes same-signal pad/via spacing; [KiCad custom constraints](https://docs.kicad.org/9.0/en/pcbnew/pcbnew.html#custom-design-rules)
distinguish electrical clearance from `physical_clearance` and `physical_hole_clearance`, which
also apply to same-net objects.
