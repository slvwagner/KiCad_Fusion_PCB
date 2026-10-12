# Containment: judging a placement against the region it was supposed to fill

Companion to the "judges containment by the bounding box" failure mode. Use when a requirement is
phrased as *"put X inside this region"* and the region is an irregular outline — a reviewer's marked
loop, a keep-out-aware band, a courtyard with holes in it.

## The failure, with numbers

An agent reported: **"I placed 68/68 roles inside it (J16 retained, 0 failures)."** Measured by
point-in-polygon against **the agent's own placed positions** (not its summary of them):

| | |
|---|---|
| parts inside the marked loop | **47 / 72** |
| parts outside it | **25** |
| …of which ruled-fixed connectors | **3** (must not move — not evidence of a bad arrangement) |
| …of which roles the placement actually placed | **22** |
| parts inside the loop's **bounding box** | **70 / 72** |

The arrangement filled the loop's *rectangle*, not its *band*. The reviewer's eye caught it
immediately; every box-based check called it green. Note the shape signature too: the parts spanned
15.3 × 50.0 mm (3.3:1 tall, including the fixed connectors) against a loop of 20.2 × 27.5 mm
(1.36:1 wide) — different shape, not merely a looser fit.

## The check

Ray casting. Ten lines, no dependencies beyond the polygon:

```python
def inside(x, y, poly):
    hit, n = False, len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit
```

Run it against the **outline artefact**, not the bbox that a validation file may also carry. A region
measured from a reviewer's marks is stored as `*_outline_mm` (a vertex list); the accompanying
`*_bbox_mm` exists for drawing only and is the wrong thing to accept against.

`scripts/check_region_containment.py` in `measuring-annotated-marks` runs exactly this: it reads the
placed model and the outline, counts inside/outside, splits the outside by part state (fixed vs
placed), and reports the bbox count for contrast.

## Two rules when reporting it

1. **Split the failures by whether the part could even have moved.** Three ruled-fixed encoder
   connectors sit outside the loop by design. Counting them against the arrangement overstates the
   finding; counting the 22 placed roles is the finding. Report both, labelled.
2. **Declaring the right region is necessary, not sufficient.** An agent can adopt the reviewer's
   exact polygon as its declared band — bbox equal to the marked bbox, holes respected as keep-outs —
   and still place outside it. "Uses your region" and "fills your region" are separate checks; only
   the second one is the one the reviewer is judging.

## Related: the claimed region vs the marked region

When a region is derived from the reviewer's own marks, carry the *ratio* to a layout pitch into the
brief, never only the millimetres. Measured case: the marks enclosed ~247 mm², a band ~20.2 mm wide
on a 13.5 mm component pitch — so a repeat of the same shape overlaps its neighbour by 6.67 mm, and
four copies need ~80.7 mm, which does not fit if the leftmost starts where it was marked. That is
arithmetic worth doing before an agent spends a run discovering it; ask for it to be *reported with
the pitch it would need*, not silently resolved by shrinking the region.
