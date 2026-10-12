---
name: measuring-annotated-marks
description: "Use when a reviewer marks a region on a screenshot by hand."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [review, screenshot, measurement, layout, cad]
---

# Measuring a region the reviewer marked by hand

Use when a reviewer specifies geometry by **drawing on a screenshot** — freehand strokes, usually a
rough loop, plus something like *"I marked an area here, use it"* — and you need numbers.

Sibling skill: `design-review-page` builds the page they draw on. This one measures the result.

## First: ask which reading they mean

The readings differ enormously, and picking the wrong one wastes an agent run. For one real set of
strokes the same ink measured:

| Reading | Area |
|---|---|
| Background the strokes actually close off | 212 mm² |
| The enclosed loop | 361 mm² |
| Convex hull / bounding band of the strokes | 1426 mm² |

Ask *"is this the region your marks enclose, or the band they sit in?"* If they say "everything in
the loop", measure the enclosed region. If they scribbled to mean "this whole area", say so and use
the band — but get it stated, not assumed.

## Procedure

1. **Isolate the ink** with saturated-colour masks plus a channel-dominance test
   (`R>140 & G<80 & B<80 & (R-G)>70 & (R-B)>70` for red), not merely "reddish".
2. **Close the loop, then flood-fill from the image border.** Thicken the strokes until they form a
   closed loop; whatever background the fill cannot reach is inside the mark.
3. **Sweep the thickening and print it as evidence.** A *monotone* decline of the interior as the
   strokes thicken means the loop closed. A noisy rise-and-fall means the fill is leaking through
   gaps and the numbers mean nothing. The largest value is the real one.
4. **Downsample for the flood fill.** A fill spreads ~1 px per pass, so at full resolution a
   450k-px image needs thousands of passes per sweep and never finishes. At 1/4 scale one cell is
   ~0.27 mm — finer than the strokes being measured.
5. **Calibrate off a LONG known baseline** — a repeated known spacing, e.g. 273 px for 13.5 mm.
   That is ~10× the leverage of a small marker.
6. **Report scale-independent findings.** Ratios (region width ÷ component pitch) survive a
   calibration error; absolute millimetres from a hand sketch carry ±2–3 mm and should be stated
   that way.
7. **Check geometric feasibility before briefing an agent.** If the region must repeat across N
   components, compare its width to the pitch: a region 20.2 mm wide on a 13.5 mm pitch overlaps its
   neighbour by a third, and four of them need more board than exists. This is cheaper to find in
   arithmetic than in a failed placement run.

## Run it rather than retyping it

**Turnkey, for every screenshot from now on** — no calibration arguments at all:

```bash
python measure_marked.py SCREENSHOT.png            # -> SCREENSHOT-marked.json + -marked-overlay.png
```

It calibrates itself from a **magenta scale bar the page draws** (10 mm by default, `--bar-mm` to
change, `--bar-colour` for cyan/yellow). Verified on a synthetic page: recovered **20.000 px/mm** from
the bar alone, 2.7% area error against a loop of known size, and salmon-bait component bodies not
measured as ink. If no bar is present it says so and refuses — it never guesses a scale.

**Calibrating off components instead of a bar** — the reviewer's own method, and the one to prefer on a
board screenshot: pick two features whose true separation you know from the *board data*, not from the
page decoration. Worked here at **273 px for the 13.5 mm bank pitch**, taken off the group-box edges, and
that is 10× the leverage of the small hole ring. Good baselines, in order of leverage: mounting-hole
centres (~87 mm apart), the board outline (95 mm), the bank/cell pitch (13.5 mm), a connector's own pin
pitch (SAMTEC FTSH-105-DV = **1.27 mm**, and it repeats 5 times per connector). Give the pixel pair of a
LONG one:

```bash
python measure_marked_region.py IMG.png \
    --cal 620 30.91 893 44.41 674 4.0 --pitch 13.5 --repeat 4 --overlay check.png
```

`--cal pxA mmA pxB mmB pyH mmH` sets the scale *and* an mm origin, so it is the only path that yields
absolute board coordinates. An automatic bar gives the scale but an arbitrary origin — fine for areas,
sizes and containment, not for placing parts. The JSON records which path was used
(`calibration.source` = `long-baseline` | `scale-bar` | `ring`) and the origin it used.

### An interior is not the shape they drew

The flood fill measures the region *inside* the strokes, which sits **half a stroke plus the closing
dilation** inside the line the reviewer actually drew — systematically small. Measured against a loop of
known size: **10.8% under**. Report the **stroke centreline** instead:

- area = `interior + perimeter × (stroke_px/2 + dilation_px)/px_per_mm`, with `stroke_px` estimated as
  `ink_pixels / perimeter_px`;
- extents from the **ink's outer bounds** minus half a stroke, *not* from the interior plus the inset —
  at a convex corner the interior's extreme is inset by more than half a stroke, which alone cost
  **0.6 mm of width** on a known loop.

With both corrections the same loop lands at **2.7%**. The JSON keeps `enclosed_area_interior_mm2` beside
the corrected figure and reports `stroke_inset_mm`, so the correction is auditable rather than magic.
`scripts/hermes-verify-markmeasure.py` builds a synthetic page with a bar, a known loop and salmon bait,
runs the turnkey tool and asserts the recovery — the regression test for this instrument.

### A synthetic page proves the maths; only a real screenshot proves the instrument

Both are needed, and in one session they disagreed. The tool passed its own synthetic page and then
**failed on the reviewer's real marked screenshot** — the only test that counts. The reviewer had asked
for exactly that outcome: *"you have measured my marked loops, this could be made in software generically
for all further prinsscreen I send you."* Generic means it works on the images that actually arrive, not
on the ones you built. When the reviewer offers to test it — *"may show me a board preview I mark it and
you can find my mark"* — take the offer and run the real image through; do not answer with the synthetic
result.

The failure mode matters because **nothing in the numbers looked absurd**:

- the ink mask admitted ~370 stray board pixels beside the stroke;
- the "largest enclosed pocket" rule then closed a **bigger, offset** pocket;
- the reported region was a large circle displaced up-and-right of the drawn loop — bbox
  **45.6 × 31.3 mm** for a **16.6 mm** loop.

Only the overlay showed it. **Fix direction: restrict the ink to its largest connected component** — a
hand-drawn mark is one continuous thick stroke, strays are isolated specks. Also sample the stroke's own
colour by `Counter`-ing the pixels that pass the mask instead of trusting the threshold: this stroke was
exactly `rgb(230,27,27)`, and `--ink-red-min 200` drops most of the board's own reds.

### Calibrating off board features, when no bar is in frame

The reviewer's own method — *"the calibration can rely on other components you can find so that is how you
may have done it"* — and the one to use when their screenshot is zoomed or cropped and the scale bar falls
outside the frame. Detect known features by colour and fit the scale from their model positions. Two
traps, both hit in one sitting:

- **Clustering dashed markers.** A 900 px merge fused two rings into one blob (r 175 px); a
  per-point-to-centroid merge at 45 px shattered one ring into **15 fragments**, because the centroid
  moves as points arrive. What works: **connected components on a downsampled mask** with a few dilation
  passes to close the dash gaps — separate rings stay separate because they are hundreds of pixels apart.
  Both naive versions read as reasonable code and were wrong on a real image.
- **Stacked features cannot use the x-anchored `--cal`.** Two rings separated only in y give
  `pxb - pxa = 0`. Derive the scale yourself and pass `--scale PX_PER_MM --origin PXX PXY MMX MMY`, which
  keeps the mm absolute; `calibration.source` then reads `declared-scale`.

Then **cross-check the scale by two routes — but check that they are actually independent.** Here the pair
separation gave 242 px / 13.4 mm = **18.06 px/mm** and the marker's own radius gave 69.7 px / 3.86 mm =
**18.06 px/mm**: identical, and still not proof. Both routes rest on the *same* assumption — which model
feature the detected marker is. Re-identify it as a different pair and the scale moves by **2.4×**
(32.7 mm instead of 13.4 mm ⇒ **7.40 px/mm**), with both routes shifting together and continuing to agree.

So agreement between two routes that share an assumption validates the *arithmetic*, not the
*identification*. When the identification is open, say so in the output: the **pixel** measurements are
unconditional, the **millimetre** ones are conditional on it, and what settles it is a genuinely third
route — a connector's own **1.27 mm pin pitch**, which depends on the part rather than on which pair you
matched. Never pick the flattering number, and never average the two.

### Small things that each cost a run

- **numpy scalars are not JSON.** `json.dumps` refuses `int64`. A value that was a float on the
  `--cal` path became `int64` on the scale-bar path (`bxs.min()`) and crashed the writer *after* a
  correct measurement. Cast at the boundary.
- **A bar and a legend swatch in the same colour merge.** A global-bounding-box bar detector let a
  magenta `■` in the legend turn a 194 × 24 px bar into a 194 × 91 px blob, and the bar-shape test then
  rejected a perfectly good page. Detect the bar as the **longest straight run** of the colour, and keep
  the printed caption a different colour from the bar itself.
- **A test whose cleanup glob matches itself deletes the test.** `glob("hermes-verify-markmeasure*")`
  removed the running script mid-run. Scope cleanup to the artefacts the test created.
- **Native paths for a native interpreter.** An MSYS path handed to the venv Python re-roots under the
  current drive (`can't open file 'D:\c\Users\...'`), which reads like a missing script rather than a bad
  path. Same shape as `git -C` / `git commit -F`.

Worked example with the real numbers, including the wrong calibration that looked self-consistent:
`references/calibrating-a-real-screenshot.md`.

Needs `numpy` + `pymupdf`; no scipy.

Its companion `scripts/check_region_containment.py` is the *after* step, once something has been
placed into the region: point-in-polygon against the `*_outline_mm` vertex list rather than the bbox,
with the outside parts split into ruled-fixed and placed, and a 5 exit code on findings.

### Invoking it — three things that decide whether you get a number

- **Native Windows paths.** The script runs under a native Python; an MSYS path (`/c/Users/...`) handed
  to it is re-rooted under the current drive and dies as
  `can't open file 'D:\c\Users\...'` — which reads like a missing script rather than a bad path. Pass
  `C:/Users/...`, for the script *and* the interpreter. Same rule as `git -C` / `git commit -F`.
- **`--cal` takes six values, not four**: `PXA MMA PXB MMB PYH MMH` — point A's x-pixel and the mm it
  corresponds to, then point B's, then an anchor y-pixel and its mm. Reading it as x/y pixel pairs looks
  plausible and yields nonsense. The real call: `--cal 620 30.91 893 44.41 674 4.0` = 273 px for
  13.5 mm = **20.222 px/mm**, anchored at x 30.91 mm, y 4.0 mm.
- **`--ring X0 Y0 X1 Y1` is the fallback**, and the script says so itself — a small marker's fitted
  radius gives an approximate scale. Prefer `--cal`; keep `--ring` for when no long baseline is visible.

### Keep the image you measured

The mark usually arrives as a **chat attachment and is not on disk afterwards** — searching the project
directory, Desktop, Pictures, Downloads and Temp for it found nothing. The JSON records `source_image`,
but once the file is gone the measurement **cannot be re-run or re-checked**, and an instrument nobody
can re-run is a claim rather than a measurement.

**Save the image beside the JSON at measurement time** — `inbox/<date>/mark.png` plus
`marked-region.json` — and treat the pair as the artefact. When the reviewer asks to re-measure or to
show the tool working, it is then one command instead of a search that ends in *"the file isn't here"*.
If the image genuinely cannot be recovered, say so plainly rather than reconstructing a plausible
measurement from the numbers already written down.

## When they mark one instance and mean all of them

A reviewer often loops *one* component and rules that the others take *the same shape,
translated* along the layout's axis. Then the deliverable is a **template**, not N regions:

- measure the one, derive the rest by the layout's own pitch, and **state the pitch you used**;
- run the repeat arithmetic first (step 7). The marked shape is commonly *wider* than the pitch,
  which makes consecutive regions overlap by a third — and can need more board than exists.
  That is arithmetic, and finding it costs seconds against a whole agent run;
- if the other components' groups are **not** all the same size — one repeated template per
  identical block, versus many different-sized groups — the literal "same shape" does not carry.
  Say so, give each group its own envelope sized to its own contents, and keep the principle:
  one group, one contiguous region, visible at a glance.

## Traps that all bit, in one session

- **A convex hull is not the marked area.** Hull of scattered strokes stretches across empty board
  because one outlier stroke sets each extreme. It looked plausible on screen and was nonsense.
- **A small reference marker is a bad scale.** A page-drawn hole ring ~28 px across gives 1 px
  fitting error = 3 %; two independent fits of it disagreed with the box spacing by ~15 %, and the
  region came out one component-pitch off.
- **Thresholds catch components, not just ink.** Salmon/orange component bodies (`#e8886f` =
  232,136,111) pass a loose red test and form their own closed pocket, which then gets measured as
  "the mark". Require dominance.
- **Antialiasing drops strokes over bright areas.** Where ink crosses a bright component it blends
  and fails a strict saturation test, so the mask stops short and the enclosed region is a
  sub-region. Print the ink bbox and sanity-check it against where the strokes visibly end.
- **Downsampled calibration leaking into the artefact.** If the working scale is 1/4 of the source
  image, store the *full-resolution* calibration in the output. A consumer converting mm back to
  pixels otherwise plots a quarter-scale shape in the corner. This happened.

## Always look at the overlay before showing it

Draw the measured outline back onto their own image, with keep-outs and a known reference, then
**inspect it**. Two of three overlays were visibly wrong — one in empty board, one a component to the
east — and each looked fine until checked. A confidently wrong overlay is worse than none: it makes
the reviewer doubt the measurement *and* the instrument.

**Inspect it numerically too, because the eye was fooled for three rounds.** The same wrong outline came
back after every attempted fix, and "it looks unchanged" was wrongly taken as proof the geometry had not
changed. What actually located the cause was a pixel assertion — where the drawn pixels land versus the
ink rescaled into the overlay's frame — plus `md5sum` on successive overlay files, to separate *"the
drawing really is identical"* from *"I am re-reading a stale impression of it"*.

- **Units: a PNG's page rect is not its pixel size.** pymupdf sizes the page from DPI metadata, so a
  1162 × 686 px screenshot became an 871 × 514 **point** page, and drawing pixel coordinates into that
  space gave an outline **1.33× too large and offset while the numbers underneath were correct**. Scale
  pixels into points: `kx, ky = rect.width / W, rect.height / H`. Recipe and the measured offsets:
  `references/overlay-and-ink-isolation.md`. The check is runnable —
  `python scripts/verify_overlay_offsets.py SOURCE.png OVERLAY.png` prints the four offsets and exits 1
  when the outline is off the mark, so "does the overlay sit on the ink" stops being a judgement call.
- **Outline the INK, not the flood-fill interior.** The interior is a background pocket, and on a busy
  board the copper closes bigger pockets than the reviewer's loop does, so "largest enclosed region"
  resolves somewhere else entirely. The hull of the stroke always follows the mark, and for a closed loop
  its area *is* the enclosed area — cross-check it against the interior figure and an ellipse fitted to
  the extents (three routes agreeing within 3% is what makes an area reportable).
- **When asserting on colour, pick one nothing else on the page uses.** The page's own caption
  (`#ffd84a`, blue 74) matched the outline colour (`(255,217,26)`, blue 26) closely enough that a `B<90`
  detector read the caption in the corner and made the outline look frame-spanning — a second false
  conclusion in the same audit.

## The measurement's second job: judging compliance

The polygon is not only a briefing number — it becomes the **acceptance shape** for whatever gets
placed into it, so the check you run afterwards has to be the polygon too. Point-in-polygon against
the outline, never against its bounding box: a rectangular fill of the bbox passes every box test
while leaving a third of the parts outside an irregular band. Measured on one real arrangement,
**47/72 parts inside the loop but 70/72 inside its bbox** — 25 outside, of which 3 were ruled-fixed
connectors and 22 were parts the arrangement itself placed.

- Test the `*_outline_mm` vertex list. The `*_bbox_mm` written beside it exists for drawing, and
  accepting against it is exactly how *"placed 68/68 inside it"* gets published while the work sits
  visibly outside.
- `scripts/check_region_containment.py` runs the check end to end: inside/outside counts, the outside
  split by part state (so ruled-fixed keep-outs are not counted as evidence), the bbox count for
  contrast, and the placement's extents and aspect against the region's. Exits 5 on findings.
- **Compare the shapes, not only the fit.** A placement spanning 15.3 × 50.0 mm (3.3:1 tall) against a
  region of 20.2 × 27.5 mm (1.36:1 wide) is a second, independent finding — wrong *shape* and wrong
  *fit* need different fixes, and a report can be honest about the first while missing the second.
- **"Uses the region" and "fills the region" are separate claims.** An agent can adopt the reviewer's
  exact polygon as its declared band — bbox identical, holes respected as keep-outs — and still place
  outside it. Check both.

## The measurement's third job: doing the placement yourself

When the reviewer rules on the region **and** says some version of *"you know the problems now, so you
can move the component"*, the placement is yours — the constraints are already measured, so start from
the incumbent arrangement and move only what a measurement proved wrong. Full recipe, parameters and
worked numbers: `references/replacing-into-the-region.md`.

Three things that each cost a pass:

- **A keep-out is the fastener, not the drill.** An M2.5 hole is a **⌀2.9 mm drill**, but a part beside
  it must clear the **⌀5.0 mm screw head** — `r = max(head_r, drill_r/2 + clearance)`, i.e. **2.5 mm**
  for M2.5. Scoring against the drill plus a token margin reported 3 hits; scored properly, 0. The
  *incumbent agent's* arrangement had **3 parts on the head keep-out** that its own validation never
  flagged, and the reviewer raised exactly that unprompted — a constraint nobody measured is where the
  real defect hides.
- **A new constraint invalidates the whole set, not the subset you were already moving.** Adopting the
  head radius meant re-testing *every* member: parts already inside the region but sitting on a hole
  still had to move. Gate the need-to-move test on `outside(region) OR on_keepout(part)`.
- **Score the object the reviewer named, not the object you started with.** A first pass minimising
  displacement satisfied containment (68/68 centres inside, up from 47/72) and silently left the west
  space empty (25/68 west of the midline). Displacement alone is the wrong objective once the reviewer
  has named empty space: add a penalty for the crowded side (`+ 1.20 mm per mm east of the midline`
  worked) and a balancing pass, then report the split **and** the occupancy before and after — a part
  count can balance while the area does not.
- **A re-placement is a placement, not a routed board.** It establishes containment, keep-out clearance
  and side balance, and nothing else: it carries no route test on the new arrangement and inherits none
  of the route evidence gathered for the incumbent one. Say which properties the fix settles.
- **Then route-test it — geometry and routability are in tension, and the cleanest layout can route the
  worst.** Measured on one group: the incumbent's spread closed **26/50** nets, the grouped baseline
  **28/50**, and a re-placement that was *strictly better on every geometric property it was checked
  on* — parts outside the region **22 → 0**, keep-out violations **3 → 0**, interferences **28 → 1**,
  the empty side used **23 → 35** of 68 — closed **21/50**: **+5 newly closed against −12 regressed,
  net −7**. The mechanism is legible per net: clearing an interference by moving a passive away from its
  driver destroys the short local connection that made the net closable (`IO14_DIR`, `IO13_RX_BUFFERED`
  and `+5V_SYS` returned **zero** maze nodes — all three were closed before being tidied). Treat
  **routability as the objective and geometry as a constraint**, not the reverse. The reviewer's rule,
  verbatim: *"do not forget to do everytime a routing test so we get actually closer to a solution."*
  Driver commands, the canonical-ref template trap and the delta computation:
  `references/running-the-route-test.md`.
- **Route-test the incumbent's arrangement too, not only your own.** A spread reported as a routing
  improvement can be a regression: re-derived per net, one published *"+4 nets, none regress"* was
  **8 newly closed against 4 regressed** — a net gain built on a swap. Net closure is also what makes a
  claim falsifiable at all; geometry can be argued, a closed net cannot.
- **Closure is the screen; a bank routing test is the measurement — ask which is meant.** A per-net
  closure count asks whether the maze can *reach* a net. A **bank routing test** lays copper for every
  multi-terminal net the bank owns and counts what could not be completed. Measured on one board, same
  maze and window: closure said **28/50** reachable, the bank test completed **24/50** — four reachable
  nets never finish once copper exists — so the baseline was **48 % routed** and *"match the baseline"*
  was never the bar. The bank test also writes the **routed board**, which is that arrangement's own
  copper. Reporting reachability as a routing result earns the five-word correction *"I am taking about
  a bank routing test."* Section, driver and the verify-the-report-against-the-file check:
  `references/running-the-route-test.md`.

## The reviewer may set the routing ORDER — and it may be unsatisfiable here

*"as the components position get finalized your next task is to first rout SPI bus and also rout the ADC
reads and all signals the drivers and encoders need, only than go on with the the rest."* Two things
must happen before that work starts, and both were learned by getting them wrong.

**Wait for the freeze.** Routing is corridor assignment: a net laid first keeps the corridor, so moving
parts afterwards voids the routes. The reviewer asked it as a check — *"this is the next task you can
only begin if the component positioning has finished, correct?"* — after a run had been briefed to start
on a position still in question; that run was killed, as were two earlier ones aimed at layouts about to
move. Note what *frozen* means: every candidate here was inside the region and **every candidate
regressed routing** (21, 26 and 28 closed nets for a re-placement, the incumbent's spread, and the
untouched baseline), so none had earned the freeze. Name the criterion before starting.

**Check the order is satisfiable in the artifact you are measuring.** Read pads per net off the board
file rather than inferring it:

```python
pads = {s.get("name"): len(s.findall("contactref")) for s in board.findall("signals/signal")}
single = sorted(n for n, c in pads.items() if c == 1)
```

On the bank fixture in hand, **18 of its 68 nets have exactly one pad and they are precisely the `ENC*`
nets** — each encoder pair terminates at the connector (J5/J6/J7) and leaves for the MCU, which sits
outside the fixture. **A single-pad net cannot be routed.** The same fixture contained **no SPI net at
all**; its 68 nets split 18 encoder pairs, 11 ADC/sense/reference, 34 driver signals, 5 power/other. So
the order's *first two priorities were both unsatisfiable there* — a **scope** answer to put in front of
whoever set the priority, not a routing failure, and not a reason to invent a net. If the SPI exists in
the schematic but not the board file, that is itself the finding.

Turn the order into a **rank function** rather than a sentence in a brief — `0` encoder pairs → `1` ADC
reads and their references (`_SENSE`, `_ILIM`, `VIO_REF*`, `VIO_SELECTED*`, `VIN24_PROTECTED`) → `2`
everything the drivers need (`FAST_IO*`, `FIELD_IO*`, `IO*_EN/DIR/DIODE/NPN_BIAS/RX*`) → `3` power →
`4` the rest. It classifies **18 / 11 / 34 / 3 / 2** against the board, which is how you know it is not
quietly returning a constant, and it belongs at **module level** so the router and the test import the
same key — two copies of a priority key drift and the comparison stops meaning anything.

Verify an order change by **driving** it, not importing it: stub the slow inner call so `main()`
finishes in seconds, then assert the order actually handed to the router. Count **distinct** nets (the
inner call happens once per net *per turn*, so a call count is ~15× the net count — counting calls
"failed" a correct script), require the rank sequence to be non-decreasing, and include control names
that must land in a known group. Worked recipe and the full sequencing rationale:
`review-artifact-verification/references/routing-order-and-fixture-scope.md`.

### Before blaming congestion, read the envelope

A router that "refuses to go on" is usually **walled in, not crowded**. The bank trial fenced it into the
bank's own 20 × 27 mm pocket:

```python
r.keepouts.append(("bank4 envelope", "copper", layers,
                   box(0, 0, 95, 95).difference(box(*REGION))))   # everything else OFF-LIMITS
connect_groups(..., bounds=REGION)
```

50 nets in 20 × 27 mm, with the rest of a 95 × 95 board declared off-limits. Check `bounds=` and every
`keepouts.append` before concluding anything about density. Make the envelope a **switch**
(`BANK_ENVELOPE=region|whole`) so the fenced number stays reproducible as a comparison — and so lifting
the fence is a measured experiment rather than a hope.

The reviewer's instruction, verbatim: *"we still have space on the board so if something can not be
finally routed you need to help the routing process as it may refuses to go on. So I want you only to stop
if all is done."* That is the repair ladder, cheapest first:

1. widen the envelope to the whole board — spare space beats any rearrangement;
2. release an over-broad keepout;
3. move the *blocking* part, not the whole group;
4. re-route and re-measure; iterate until every net closes or an iteration stops changing the count.

**Never** relax a clearance, a DRC severity or a netclass to make a number go up.

## A picture is not evidence; a residual is

Handed an annotated overlay as though the picture were proof, the reviewer asked the question that should
govern this whole class of work: *"in a picture how can I make sure the measurements are correct without
picture"*. An image showing a number is not a check on that number. Four rules, in order:

1. **Pin the measurement to dimensions whose true size is already known** — board data, a fiducial, a
   declared fixture — and report the **residual**, not just the result:

   | Known dimension | True | Measured | Implied scale |
   |---|---|---|---|
   | two connectors' centres | 13.4 mm | 13.42 mm (242 px) | 18.06 px/mm |
   | their pads' pin pitch | 1.27 mm | 1.273 mm (23.0 px) | 18.11 px/mm |

   Agreement to **0.3%** between two independent known dimensions is the evidence: they cannot agree by
   accident if the scale is wrong.
2. **Refuse when independent methods disagree by more than ~5%.** Not a number with a caveat — no number.
3. **Give the instrument's own error from a shape whose size you set yourself**: a synthetic loop of
   **209.4 mm²** measured **203.8 mm²** = **2.7%**, which is the error bar to quote on the delivered
   figure (*"570 mm², ±3%"*), not a bare number.
4. **Verify the drawing numerically** — the pixel-assertion recipe above. The eye called the same overlay
   "clearly wrong" for three consecutive rounds while the numbers were right and the actual cause was
   elsewhere entirely.

**Delivery: artifact first.** Three separate requests for *"the results"* arrived while the reply was
leading with process narrative. Image, then a short table, then the caveats — and nothing before the image.
A caveat the reviewer has to hunt for is not honesty, it is noise.

**And put their marks IN the picture, not under it.** The first single-panel overlay drew the measured
outline straight over the reviewer's stroke — a 2.4 pt cyan line simply erased their red line — and the
answer came back *"this picture shows your measurement? I cant see my marks in red I have done"*. An
overlay that hides the thing being measured is not a check on it. Compose **two panels**: theirs
untouched on top, the same image with the outline below, each labelled. Their own line then serves as the
reference the outline is judged against, which is the whole point:

```bash
python scripts/show_mark_and_measurement.py SOURCE.png REPORT.json --out marks-and-measurement.png
```

Two details that cost a round each: label panels in a colour that survives the background (a white label
on the white page margin is invisible), and draw the outline *thin* — the reviewer's stroke is ~6 px, so
anything wider than ~2 px covers it even in the lower panel.

Worked numbers, the six bugs the positive control caught, and the verification recipes:
`references/verifying-a-measurement.md`.

## Prefer the exact channel

A review page's click-to-comment mode emits **model coordinates plus the source sha256**. Ask the
reviewer to click the corners there and hand over the notes file. Measuring a sketch is fine for
intent; it is not a substitute for coordinates. Offer this early rather than after three rounds of
"measure again".
