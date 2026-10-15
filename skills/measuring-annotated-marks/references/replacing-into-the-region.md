# Doing the placement yourself, once the region is settled

When the reviewer has ruled on the region **and** says some version of *"you know the problems now, so
you can move the component"*, the placement is yours. Do not open another agent round: the constraints
are already measured, and a script that carries them is faster and checkable.

Start from the **incumbent** arrangement and move only what a measurement proved wrong. Every number
below comes from one real re-placement, so the parameters are a starting point rather than a rule:
re-derive them against the board in front of you.

## Shape of the script

1. **Region**: the `*_outline_mm` vertex list, as a shapely `Polygon` (from the marks measurement).
2. **Keep-outs**: every mounting hole, as a circle — radius rule below.
3. **Obstacles**: every part on the board that is **not** a movable member of the group being placed
   (the incumbent's own group members are excluded — they are what you are re-placing), **plus the
   group's ruled-fixed members**, which are constraints and must stay in the obstacle set. Buffer each
   by a clearance (`GAP = 0.10` mm) and index with `shapely.strtree.STRtree`; query per candidate.
4. **Candidates**: a grid at `STEP = 0.25` mm over the region's bounds. Accept a candidate only if
   - the part's **body union** (`unary_union` of its body polygons) is contained in the region polygon —
     stronger and more honest than the centre being inside;
   - it intersects no keep-out;
   - it clashes with no obstacle (inside the group and outside it alike — test against the *live* map
     you update as you place, or placements collide with each other);
5. **Objective — see the trap below.**
6. **Report** before/after per property, and each move with its reason.

## Trap 1: scoring on displacement alone

The first pass scored candidates by distance moved. It **satisfied the stated check** — 68/68 centres
inside the region, up from 47/72 — and **silently defeated the stated goal**: only 25 of 68 roles ended
west of the midline, and the west half stayed empty. Displacement is the right objective only while the
region is the whole requirement.

Once the reviewer has named empty space, displacement is the wrong objective:

```
score = distance_moved + WEST_WEIGHT * max(0, candidate_x - midline_x)
```

`WEST_WEIGHT = 1.20` (mm of penalty per mm east) worked: a part that stays put in the crowded east is
worse than one that moves several mm into the empty west.

Then a **balancing pass** — while the west half holds fewer parts than the east, move the easternmost
role that has a legal home in the west (cap the move at ~12 mm so it cannot fling a part across the
board):

| | before | after |
|---|---|---|
| west / east parts | 23 / 49 | **35 / 37** |
| west / east occupancy | 24.5% / 70.2% | **26.4% / 59.8%** |

Report the split **and** the occupancy: a part count can balance while the area does not.

## Trap 2: a keep-out is the fastener, not the drill

An M2.5 hole is a **⌀2.9 mm drill**, but a part beside it must clear the **⌀5.0 mm screw head**:

```
r = max(head_r, drill_r / 2 + clearance)      # M2.5:  max(2.5, 1.45 + 0.5)  =  2.5 mm
```

Scoring against the drill plus a token 0.35 mm reported **3 hits**. Scored properly, the same code
reported **0** — and the *incumbent agent's* arrangement had **3 parts sitting on the head keep-out**
(`C153`, `R246`, `R195`) that its own validation never flagged. The reviewer raised this unprompted
(*"the M2.5mm holes and its clearance need to be respected too"*), which is the tell: a constraint
nobody measured was the actual defect.

**A new constraint invalidates the whole set, not the subset you were already moving.** Adopting the
head radius meant re-testing **every** member: parts already "inside the region" but sitting on a hole
still had to move. Gate the need-to-move test on `outside(region) OR on_keepout(part)`, not on
`outside(region)` alone.

## Trap 3: reporting the fix as more than it is

A re-placement is a **placement**. It establishes geometry — containment, keep-out clearance,
side balance — and nothing else:

- it carries **no route test** on the new arrangement, and inherits **none** of the route evidence
  gathered for the incumbent one;
- any overlap count inherited from the incumbent is unchanged by it.

Say which properties the fix settles and which it does not, or a geometry fix reads as a routed board.

## Overlap counts are geometry-dependent

The incumbent claim *"0 body overlaps"* measured **28 overlapping pairs** on the model's own body
polygons (the grouped baseline: 29). Most pairs were small passives against driver bodies — the
signature of a **courtyard**-level overlap, which may be legal. The re-placement came out at 18.

When you cannot tell whether a measure is a defect, **state which polygons you measured and hand the
judgement over**. Asserting a defect you cannot classify is the same overreach as a claim nobody
re-derived — and so is accepting "0" when your own geometry says 28.

## Parameterise it, then run it

Keep the region JSON path, the model path, `GAP`, `STEP`, `WEST_WEIGHT` and `HEAD_R` as constants at
the top so a later session re-runs it against a different group or board without editing logic. Needs
`numpy` + `shapely` only. Expect a few seconds for ~70 roles — the grid is coarse and the STRtree
carries the cost.
