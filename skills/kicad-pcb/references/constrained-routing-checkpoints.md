# Constrained routing and incomplete review checkpoints

Use this when a large placement change requires joint BGA escape planning, or when the user asks to
inspect unfinished CAD: what has to be fixed before progress can be measured, what a solver result
does and does not prove, and how to package a review that says what is missing. Board-independent.

Found here: a routing campaign that remained unfinished, and whose early completion claim was
invalidated by constraints that were still moving.

## Fix the constraint set before measuring progress

**Check all required power and ground terminals against fresh native pours before claiming that a
signal fanout works.** Measured on a real board: a signal assignment fit only while several MCU
ground returns were still missing; restoring those returns changed the available escape slots and
invalidated the completion claim. **Reserve the necessary returns and bypass loops alongside the
signal escapes.**

A legal via can still fence off several signals. **Check both faces and the existing support parts,
then consider a short return toward an outer row or a capacitor rotation.** **Preserve the
capacitor's device, package and value.** A placement-radius heuristic is not a datasheet limit;
review the actual supply/return loop and the manufacturer's guidance before trading decoupling
quality for a route.

**Keep established pin capabilities explicit.** If newly introduced configuration or status GPIOs
can move, examine unused, routable alternatives before changing the channel pins that provide
agreed timer/capture functions. **Propagate a chosen change through CAD, the versioned pin contract
and the software handoff.** A candidate pin move is not implemented firmware or qualified timing.

## Interpret search results correctly

A jointly legal assignment resolves conflicts between offered paths. **SAT is not whole-net
completion, native DRC, plane connectivity or route-quality proof.** **UNSAT proves only that the
enumerated paths cannot coexist under that model**; it does not prove the physical board
unroutable. UNKNOWN/time limit is neither. **Store the source hash, the fixed geometry, the
candidate set and the unassigned pins.**

Shortest-path catalogues can repeatedly offer the same congested exits. Useful alternatives include
different initial corners, exits outside the BGA, and paths generated around a retained partial
assignment. **Revalidate every reused candidate against the current board**, including pin/net
identity, both-face lands, all-layer via clearance and physical drill spacing. **Recheck coexistence
after merging trials; never append independently valid routes blindly.**

**Set a finite search effort**, and reconsider placement or candidate coverage when repeated searches
stop improving the retained design. **Do not consume the whole session extending an unchanged search
model.** When the user asks for a checkpoint, **stop experiments and package the best compatible
partial result with explicit missing work.** Earlier files named `solved` or `final` may have been
built under weaker constraints.

## Bind checks to the actual checkpoint

**Run the matching schematic/board check, then regenerate native copper fills and DRC from the exact
review board.** Measured on a real board: the tested CLI repeatedly reported a constant open count
while an independent filled-copper audit found more missing group joins. **Treat such a repeated
count as potentially truncated, not a complete inventory.** Report native error records and
independent terminal-group joins separately: they measure different things. **Keep supply, ground
and secondary branches in the full audit**, even when ordinary signal checks pass.

Grid smoothing can introduce arbitrary angles after a 45-degree search. **Preserve exact anchors and
make the angle policy explicit during simplification**; validate smoothed copper against obstacles.
The optional `directions_45` helper has three behavioral checks for retained endpoints/corners,
obstacles and legacy behavior. That does not finish every route's pad centres or shared vertices
automatically.

## Deliver an honest, resumable review

**Package the review with hourly hash-checked copies of an immutable checkpoint**, a pointer that an
unfinished review may not advance, and a progress page that never labels a review complete.
**Copying an unchanged, hash-matched file is not new verification.**

**Use a matching schematic/board/library set, retain the previous accepted upload and the original
Fusion exports, and label unfinished drawings as review drafts.** Record exact hashes, stack,
pin-contract version, fresh findings, model coverage and unimplemented interfaces. **Distinguish
downloaded STEP files from linked, aligned Fusion models; preserve existing model assignments and
library layers.**

The takeover note should name one starting board and its matching schematic, explain which alternate
trials are obsolete, give the reproduction commands and the remaining blockers, and identify
uncommitted files and concurrent work to preserve. **If the user excludes the note/CAD from a commit,
leave them on disk and verify that the staged files do not contain them.** **Never infer completion
from a commit.**

For retiring superseded native-check bundles, use the tested archive and recovery procedure: record
the full containing commit, paths, blobs and hashes before removing working copies; test restoration
separately and retain the current inputs/fixtures.
