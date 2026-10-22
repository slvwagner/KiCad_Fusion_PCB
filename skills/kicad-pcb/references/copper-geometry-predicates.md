# The geometry predicates a copper check has to get right

A router or a checker is only as good as its distance test. Five of these were wrong at once
on one board, and each produced a different kind of silent failure: copper that passed a
check and failed DRC, legal copper refused, and a whole package that read as solid ground.
Board-independent.

Written after a six-layer rework in which every one of these was found by corroborating the
model against the engine's own DRC, not by reading the code.

## A pad's frame rotates the point, not the pad

A pad has a position, a size and an orientation. To test a board point against it, express
the point in the pad's frame — rotate the **point** by **minus** the orientation. Rotating by
plus θ models the pad as its mirror image: for a symmetric pad the two agree, which is why
the error survives, and for every rotated rectangular pad they do not.

Corroborate against the engine on one real violation before trusting the sign:

| 0.4 × 0.45 roundrect at −69.8° | distance to a via |
|---|---|
| mirrored model (`x·cos + y·sin`) | 0.374 mm |
| DRC's actual clearance | **0.3028 mm** |
| corrected (`x·cos − y·sin`) | 0.3028 mm |

The mirrored model cleared a via that DRC then flagged at 0.1028 mm against 0.125. After the
correction the same via and its two segments were removed and the pair re-routed, and the
board returned to its exact baseline.

## The outline is the shape, not its bounding box

- A circular land is a circle. Its clearance region is a disc; growing its square bounding
  box by the clearance invents copper in four corners. On a 0.8 mm pitch with 0.4 mm circular
  lands the true diagonal gap between four balls is 0.366 mm from a pad centre — the
  difference between a 0.4 mm fan-out via fitting (needs 0.325) and not.
- A roundrect is a rectangle with a corner radius. Its inflated clearance region is a rounded
  rectangle; a square grow blocks the 45° corridor between four lands that the true geometry
  allows.
- A hole-clearance term belongs **only where there is a hole**. Applying it to an SMD land
  inflated every pad on a fine-pitch package to 0.3125 mm instead of 0.1875 mm; wider than
  the 0.4 mm gap the pitch leaves, so the whole ball field read as solid and every escape
  failed.

## Two collinear segments are not intersecting

The standard orientation test multiplies the four cross products and compares `<= 0`. For two
collinear but **disjoint** segments every cross product is zero, so the product is zero and
the test reports an intersection. Every parallel track that merely continued the same line
was rejected.

Use strict sign changes and fall back to the endpoint distances:

```python
if ((o1 > 0) != (o2 > 0)) and ((o3 > 0) != (o4 > 0)) and o1 and o2 and o3 and o4:
    return 0.0          # proper crossing
return min(distance to each of the four endpoints)
```

## A path of free cells is not a free segment

A grid search proves that the cells it visited are free; it does not prove that the straight
line it emits between two free cells is. Three separate failures came from this gap:

- A merged segment between two free cell centres passed 2.5 µm inside a neighbour's
  clearance, because the cell sample rounded past the blocking cell.
- A straight run emitted from the pad centre instead of from the verified first cell moved
  the line 0.15 mm closer to a neighbour. The line had been cleared *from the cell*; the
  emission silently extended it.
- A diagonal step between two free cells can cut a blocked corner by up to half a cell
  diagonal.

Verify the **segment**, with the same distance functions used by the raster, before emitting
it — and when the true endpoint differs from the first/last grid cell, emit a short stub to
join them instead of shifting the cleared line.

## Re-check

- Take one rotated pad and one via, and require your distance function to reproduce the
  engine's `actual` clearance in DRC's message to three decimals.
- Take one circular land at minimum pitch and require a via that the engine accepts to be
  accepted by the model, and one it rejects to be rejected.
- Place two collinear, disjoint tracks on the same line and require "not intersecting".
- Emit a route over a known blocked corridor and require the check to reject it; a checker
  that never says no is not a checker.
