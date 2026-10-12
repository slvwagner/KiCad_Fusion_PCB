# Decoding a reviewer's marks on a screenshot

A reviewer scribbles over a screenshot and says *"place it here"*. The marks are a **region**, not
strokes, and they have to come back as millimetres you can hand to whoever does the work.

This is the fallback channel. If the artifact has a click-to-comment mode emitting model
coordinates, ask them to use that instead and skip everything below.

## 1. Calibrate from a feature the artifact drew

A screenshot is a rescaled, panned rendering, so there is no usable `px/mm` on its face. Find
something whose real size you know **because your own generator drew it**, and fit it:

- Working case: the page draws each 2.9 mm mounting hole as a ring of radius 1.45 mm. A least-squares
  circle (Kasa) over the amber ring pixels yielded **both** the origin (its centre is the hole's known
  coordinate) **and** the scale (radius ÷ 1.45) → **14.77 px/mm**.
- Anything with a known dimension and a distinctive colour works: a hole ring, a fiducial, a dimension
  bar drawn into the page.
- Fit the circle rather than taking the mask's bounding box — the bbox is biased by stroke width.

**Eyeballing landmarks is not calibration.** A first pass read two text-label positions for the x-scale
and the hole for an origin and landed at 16.5 px/mm — **~10 % out**, enough to shift a boundary
several millimetres and brief an agent for the wrong region. Twenty lines of circle fit beats that.

## 2. Measure the enclosed region

The marks are usually a rough loop:

1. Mask the stroke colour.
2. Thicken the mask until the loop closes.
3. Flood-fill the background inwards from the image border.
4. Whatever background the fill cannot reach is inside the marks.

**Print the gap-closing sweep as evidence.** A large interior *is* the proof the loop closed — while it
is open, the fill leaks in and the interior stays small. The working run read
`215 → 125 → 50 → 14 mm²` as the strokes thickened, so the first value was the real one and the decay
was the artefact of thickening eating the region.

**Downsample before flooding.** A flood fill spreads ~1 px per pass; on a 450k-pixel image one sweep
costs thousands of passes and the sweep never finishes (a 900 s foreground timeout died on this). At ¼
scale each pass covers 4 px and a cell is ~0.27 mm — finer than a hand-drawn stroke.

## 3. Four ways this goes wrong

- **The convex hull of the strokes is not the enclosed area.** Two outlying strokes stretched it into a
  shape spanning half a board panel, through a region containing no marks at all. Hull the *interior*,
  never the strokes.
- **A loose colour mask catches the artwork.** `R>120, G<95, B<95` matched the salmon component bodies
  (`#e8886f` = 232,136,111) as "red"; those pixels formed their own closed pocket on the far side of
  the board, which was then measured *instead of* the marks. Require saturation dominance
  (`R-G > 70`, `R-B > 70`) and sanity-check the resulting bbox against the visual extent.
- **Never store the working (downsampled) calibration as *the* calibration.** A consumer converting mm
  back to pixels with a quarter-scale `px/mm` plots a quarter-size shape in the image corner — which
  reads as a measurement failure and is a units failure. Keep `calibration_full` separate.
- **Silent instrument errors look like findings.** The overlay's wrong position and the wrong pocket
  were both *rendering/calibration* bugs, each briefly believed as a measurement result. Look at the
  picture before believing the number.

## 4. Close the loop by drawing it back

Render the measured outline onto **their own screenshot**, with the anchors that make it judgeable —
the keep-outs it contains, and the current footprint of whatever is being moved — then hand that back
for confirmation. State the calibration and the sweep alongside it, so they can judge the instrument
and not just the answer.

## 5. Report the conflict, and what the region swallows

- **The two readings can contradict the reviewer's premise.** The marks enclosed **215 mm²** while
  bounding a band of **~790 mm²**; the reviewer's stated reason was that it gave *much more space* than
  the 301 mm² in use. Enclosed says less than today, the band says 2.6×. **Give both numbers and ask
  which they meant** — a scribble and a precise boundary imply different instructions, and picking the
  favourable reading silently is how you get another rejected round.
- **Name the keep-outs the region contains.** The band swallowed two mounting holes the reviewer had
  separately said must not be intercepted, which converts part of that "more space" into space that
  cannot be used.
- **Report the region in board coordinates with its extent**, e.g. `x 24.1 → 48.8 mm, y 2.4 → 34.9 mm`,
  not as pixel bounds — the number has to be usable by whoever places the parts.
