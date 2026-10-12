# Calibrating a real screenshot off board features

Worked example, with the numbers. The reviewer marked a **zoom-cropped** screenshot of a review page, so
the magenta scale bar was outside the frame and the tool had to calibrate the way the reviewer does it —
off features whose true positions are known from the board model.

## What was available

The page draws amber dashed rings around the **fixed connectors** it flags, and the model records each
one's centre in board millimetres:

| ref | board mm | ring r |
|---|---|---|
| J16 | (36.81, 6.17) | 3.86 mm |
| J5 | (32.95, 52.30) | 3.86 mm |
| J6 | (32.95, 38.90) | 3.86 mm |

Two of the three were in the crop (the third rendered off-screen above it), stacked **vertically** —
which matters, see below.

## Detecting the rings: two wrong ways, then the right one

The rings are **dashed**, so detection is a clustering problem and both naive clusterings failed on the
real image:

| Attempt | Result |
|---|---|
| merge any point within **900 px** of a blob centroid | one blob, r 175 px — both rings fused |
| merge within **45 px** of a blob centroid | **15 fragments** — the centroid moves as points arrive, so later dashes of the same ring fall outside the radius |
| **connected components on a downsampled mask** (÷8, three dilation passes to close dash gaps) | 2 clean rings, **r 69.7 px each**, n ≈ 1044 |

The legend glyphs in the same colour were filtered by component size (< 150 px). Note the failure
signature to watch for: a *merged* pair reports a radius roughly √2–2× the single-ring radius, and a
*fragmented* ring reports many small components of similar size.

## Deriving the scale — and cross-checking it

Two independent routes, which agreed exactly:

- **pair separation**: the two rings were 242.0 px apart, and J5 ↔ J6 are 13.4 mm apart in the model
  → 242.0 / 13.4 = **18.06 px/mm**
- **marker radius**: a ring measured 69.7 px, and the model says its radius is 3.86 mm
  → 69.7 / 3.86 = **18.06 px/mm**

An independent sanity check agreed too: the SVG element is 722 × 660 px for a 103 mm square viewBox, so
it letterboxes to 6.41 px/mm unzoomed — and the reviewer had zoomed ~2.8×, landing on 18 px/mm.

## Why `--cal` could not be used, and what replaced it

`--cal` takes **two x-anchors**: `PXA MMA PXB MMB PYH MMH`. These two rings share an x coordinate
(both connectors sit at model x = 32.95), so `pxb - pxa = 0` and the scale divides by zero. A
`--scale` + `--origin` pair was added for exactly this case:

```bash
python measure_marked_region.py user-mark.png \
    --scale 18.06 --origin 285.5 516.4 32.95 52.30 \
    --ink-red-min 200 --out user-mark.json --overlay user-mark-overlay.png
```

`--origin PXX PXY MMX MMY` = a pixel point and the board mm it sits at. The lower ring is J5, so
measurements come back in **absolute board coordinates**.

## And then the measurement was still wrong

The scale was right; the **ink isolation** was not. The stroke was exactly `rgb(230,27,27)` — 3210 px,
which *is* the loop — but ~370 further pixels passed the same mask (the board's own reds). The
"largest enclosed pocket" rule then selected a bigger, offset pocket:

- reported region: **45.6 × 31.3 mm**, area 570 mm², for a loop that is ~16.6 mm across
- the overlay drew a large circle **displaced up-and-right** of the drawn loop, wandering off the corner

Nothing in the printed numbers was obviously absurd; the overlay was the only thing that showed it.
Fix direction: **restrict the ink to its largest connected component** before the flood fill — a
hand-drawn mark is one continuous stroke, strays are isolated specks.

## Checklist distilled

1. Save the image beside the JSON at measurement time — it arrives as a chat attachment and is gone
   afterwards.
2. Sample the stroke's own colour (`Counter` the pixels passing the mask) and set the threshold from it.
3. Find the calibration features, cluster them properly, and identify *which* model features they are by
   shape (the angle between two points is scale-invariant) — never by assuming.
4. Cross-check the scale two ways. If they disagree, stop and say the fit is wrong.
5. **Look at the overlay** before showing anyone, and say plainly when it does not follow their mark.
