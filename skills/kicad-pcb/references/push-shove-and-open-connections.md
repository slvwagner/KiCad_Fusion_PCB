# Push, shove, and the difference from an open connection

When a board still has work left, the tool to reach for depends on what kind of work it is.
A push (a shove) moves copper that is already there; an open connection needs copper that is
not there yet. Confusing the two costs a build. Board-independent.

Written after a bounded shove implementation was measured on two boards: on the one it was
built for it repaired a clearance fault and closed no connection, and on a second board it
closed none of the eight best candidates either.

## A shove repairs a violation; it does not route

A shove takes a proposed piece of copper and moves the *existing* copper that violates it:
one via by a fraction of a millimetre with its leads pulled, or a trace chain re-flowed
inside a small window. What it returns is a board on which the proposed copper is legal and
the displaced neighbours are still connected.

That is a **fault repair**. It cannot create a connection that is missing, and it cannot
open a corridor that is closed by something it may not move.

Measured on the implementation the rule comes from (`local_copper_shove.py`, EAGLE XML):

| measurement | before | after |
|---|---|---|
| clearance findings | 14 | 13 |
| terminal joins | 18 | 18 |
| displaced chains with material change | — | 1 of 3 |

One fault repaired, no connection closed. The window was 4.0 × 4.1 mm and the accepted
proposal took about 2.9 s, excluding full-board verification — the cost is in the
verification, not the search.

Measured on a second, differently routed board, in search-only form (the via moved, its old
index entry retired, the new one inserted, the pair re-searched): each foreign via within
0.8 mm of the corridor was moved 0.15, 0.30 and 0.45 mm either way, on the eight open pairs
whose straight corridor was blocked by tracks and vias only. **None of the eight opened.**

The same board was then given the stronger treatment — the blocker net's copper inside a
5 mm window removed (5–6 items) and both the target and the ripped net re-routed. That
opened nothing either. A one-net rip is still a repair; it is not a re-plan.

## Classify the remaining work before choosing a tool

| What is left | What it is | The tool |
|---|---|---|
| Two pieces of copper closer than the rule allows | a fault | push those pieces apart; the shove is the right tool |
| A net with two islands and no path between them | an open connection | a router, or more space |
| A pad with no free direction left | a placement problem | move parts, not copper |

The second and third are the ones a shove is usually asked to solve and cannot. In the
second board above, 162 of 171 open pairs had a **pad** on the straight line between their
endpoints — the blocker was not a via sitting a tenth of a millimetre too close, it was the
package itself.

## What does transfer

The method around the move is worth keeping even where the move is not the answer:

- **Adjust the connected neighbourhood together.** A displaced trace brings its neighbours;
  keep boundary anchors fixed and re-flow the chains between them.
- **Slide before you grid.** An interior segment can move continuously by hundredths of a
  millimetre, intersecting its original adjacent directions, so endpoints and routing angles
  survive. A grid-only search misses small adjustments that a continuous one finds.
- **Be transactional.** Clone, propose, and reject the whole candidate on any protected
  obstacle, unsupported curve, excess neighbour, time budget or unrestorable chain. Never
  leave a half-shoved board.
- **Bound the work.** Net and chain budgets, a window, and a wall-clock budget are what make
  a per-candidate cost of seconds acceptable.
- **Never normalise as a hidden last step.** One accepted proposal introduced a distant
  zero-length segment from a whole-net junction split; confining the operation to the edited
  region removed it. A local repair must stay local.

## A negative is only evidence with a positive control

The eight-pair test above proves the *nudge* did not open those pairs. It does not prove the
pairs are unroutable, and a shove that silently rejects every candidate returns the same
answer as one that has a bug. Run the same operation on a case it must win — a via a known
tenth of a millimetre too close — and show it fixed that one before reporting the zeros as a
property of the board. See
[verification and evidence discipline](verification-evidence-discipline.md).

## Re-check

- Build the fault the tool exists for: place a via 0.1 mm inside a neighbour's clearance,
  run the push, and require the violation count to fall with every other invariant equal.
- Run the same push against an open pair and require it to report "no bounded candidate",
  not a claimed route.
- Compare per-net copper length, via count, reference set and the engine's unconnected count
  before and after — a push that changes an unrelated net has failed even if the finding
  disappears.
