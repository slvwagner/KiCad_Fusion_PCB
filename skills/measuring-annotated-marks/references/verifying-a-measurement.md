# Verifying a measurement instead of presenting one

Session: measuring a reviewer's hand-drawn loop on a zoomed board screenshot.

## The demand

> *"in a picture how can I make sure the measurements are correct without picture"*

Said after being handed an annotated image as if the image were proof. The image is the ANSWER; it is not
EVIDENCE for the answer. What makes a measurement checkable:

1. pin it to dimensions whose true size is **already known** (board data, a fiducial, a declared fixture);
2. report the **residual**, not just the result;
3. give the instrument's own error from a **known-size positive control**;
4. **refuse** when independent methods disagree.

## Worked numbers — a zoomed screenshot with no scale bar in frame

| Known dimension | Source | True | Measured | Implied scale |
|---|---|---|---|---|
| two connectors' centres | board model | 13.4 mm | 13.42 mm (242 px) | 18.06 px/mm |
| connector pads' pin pitch | SAMTEC FTSH-105-DV | 1.27 mm | 1.273 mm (23.0 px) | 18.11 px/mm |
| a flag ring's radius | page model | 3.86 mm | 69.7 px | 18.06 px/mm |

Three methods, **0.3% spread**. The pin pitch is the best fallback on a zoomed crop: small enough to be
in frame, five repeats so the median spacing is stable (stable across four detection thresholds).

The page's own unzoomed pitch (7.0 px/mm) is **not** a scale for a screenshot — the reviewer zooms, so the
scale must be derived **per image**. Treating it as one produced a 2.4x ambiguity that two of the three
methods could not resolve on their own.

## The positive control, and the bugs it caught

Synthetic page: a known 10 mm magenta bar, a hand-drawn-style loop whose area is computed from the drawn
polygon (shoelace), and salmon component bodies as bait. Ground truth **209.4 mm²**.

| Bug | Symptom | Fix |
|---|---|---|
| interior measured instead of the stroke | area **10.8% small** | report the stroke centreline: `interior + perimeter × (stroke/2 + dilation)` |
| extents from interior + inset | width **0.59 mm short** | extents from the ink's OUTER edge minus half a stroke — at a convex corner the interior's extreme is inset deeper |
| largest-enclosed-pocket rule | region found *beside* the mark | hull the **ink**, not the flood-fill interior — a board's own copper closes bigger pockets than the reviewer's loop does |
| stray ink pixels | bbox **16 mm too wide from 3 px** | keep only the **largest connected component** of ink (a hand-drawn loop is one stroke; strays are specks) |
| numpy `int64` in the JSON | `TypeError` on write | cast to float |
| PNG page rect vs pixels | outline drawn **1.33× too large and offset** | scale pixel coords by `rect.width / W` before drawing in point space — a PNG's page rect comes from its DPI metadata (1162 px became an 871 pt page) |

With all of them fixed the same loop lands at **2.7%** — quote ~3% as the error bar on delivered figures.

## Verification recipes that worked

- **Assert the overlay numerically.** Read the drawn colour's bbox from the output and the ink's bbox from
  the input, rescale by the render factor, compare. Offsets of −2, 0, −2, 0 px proved the outline sat on
  the mark; eyeballing had called it "clearly wrong" for three consecutive runs while the numbers were right.
- **Byte-compare repeated runs.** Two overlays with identical md5 across a change of hull source meant the
  change never reached the drawing at all — which is how the unit bug above was found.
- **Beware path-cached image display.** A visual check of the same filename can show a previous render;
  write to a fresh filename when a view must be current.
- **Detect the drawn line by an exact colour.** The measurement outline `(255,217,26)` and a page caption
  `#ffd84a` both read as "yellow" — a tight blue-channel bound separated them (26 vs 74).
- **Sample the reviewer's stroke colour from the pixels** rather than guessing a mask. Theirs was
  `rgb(230,27,27)`; the board's own reds sat at `rgb(156–203, 21–29, 28)` — one threshold apart, and that
  threshold is the whole difference between measuring the mark and measuring the board.

## Delivery

Lead with the image. Then a short table of the numbers. Then the caveats — in that order, nothing before
the image. Three separate requests for *"the results"* arrived while the reply was leading with process
narrative; artifact-first is the fix.
