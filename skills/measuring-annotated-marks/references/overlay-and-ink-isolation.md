# Drawing the measured outline back onto their image (and isolating the ink)

Session: the reviewer marked a red loop on a zoomed board screenshot. Four attempts reported numbers that
were correct while the picture sat *beside* the mark. This is what the wrong picture was, and what proved
it.

## The units bug — it survived three inspections

```python
rect = fitz.open(a.image)[0].rect                      # NOT the pixel size
page = doc.new_page(width=rect.width, height=rect.height)
page.insert_image(rect, filename=a.image)
page.get_pixmap(dpi=110).save(a.overlay)
```

`rect` for a PNG is sized from its **DPI metadata**, not its pixels: a 1162 × 686 px screenshot became an
**871 × 514 point** page, and the 110 dpi render came out **1332 × 787** — neither number equals the pixel
size. Drawing pixel coordinates straight into that page space drew the outline **1.33× too large and
offset**: the yellow landed at x 745..1400 while the ink was at x 483..1018.

Fix — scale pixels into points:

```python
kx, ky = rect.width / W, rect.height / H          # W, H = the image's pixel size from load_rgb
pts = [(cx * kx + (x - ox) * px_per_mm * kx,
        cy * ky - (y - oy) * px_per_mm * ky) for x, y in out["outline_mm"]]
```

Resulting offsets against the ink: **left −2, right 0, top −2, bottom 0 px.**

## Verify the overlay numerically, not by eye

The same wrong circle came back after each attempted fix, and "it looks unchanged" was wrongly taken as
evidence that the geometry had not changed. Two cheap checks located the real cause:

```python
# 1) is the DRAWING unchanged, or am I re-reading a stale impression of it?
#    md5sum overlay-1.png overlay-2.png      -> byte-identical means the drawn content is identical
# 2) where do the drawn pixels actually land, versus the ink rescaled into the overlay's frame?
ys, xs = np.nonzero((R > 230) & (G > 190) & (G < 245) & (B < 50))
k = OW / W                                        # overlay px per source px
print(xs.min(), xs.max(), ys.min(), ys.max())     # compare with ink_bbox * k
print(max(abs(xs.min() - ink[0] * k), abs(xs.max() - ink[1] * k), ...) < 30)
```

That printed `False` with a **+260 px** offset, which pointed at units rather than at the hull.

**Colour confound inside the check.** The page's own caption was `#ffd84a` (blue = 74) and my outline was
`(255,217,26)` (blue = 26). A detector of `B < 90` read the caption's pixels in the bottom-left corner and
made the "outline" look like it spanned the whole frame — a second false conclusion that cost a round.
Assert with `B < 50`, and prefer a colour nothing else on the page uses.

## Outline the INK, not the flood-fill interior

The interior is a *background pocket*. On a busy screenshot the board's own copper closes **bigger**
pockets than the reviewer's loop does, so "largest enclosed region" resolves somewhere else entirely — the
drawn outline was a large circle displaced up-and-right of the mark, stable across three attempts even
after the ink mask was fixed.

Hulling the stroke itself always follows the mark, and for a closed loop the hull's area **is** the
enclosed area:

```python
hp = hull([to_mm(px, py) for px, py in zip(rxs, rys)])   # ink pixels, not interior edge cells
hull_mm2 = 0.5 * abs(sum(hp[i][0] * hp[(i + 1) % len(hp)][1]
                         - hp[(i + 1) % len(hp)][0] * hp[i][1] for i in range(len(hp))))
```

Three independent area routes then agreed within 3 % — **hull 589 mm²**, flood-fill interior + stroke band
**570 mm²**, ellipse fitting the measured extents **568 mm²**. That agreement is what made the number
reportable; the drawn picture alone never was.

## Isolating the ink on a screenshot that has its own red

1. **Sample the stroke's real colour** by `Counter`-ing the pixels that pass a loose mask, then tighten to
   it. Here the stroke was exactly `rgb(230,27,27)` and the board's own reds sat at
   `rgb(156-203,21-29,28)`; `--ink-red-min 220` dropped them. The reviewer's correction — *"I marked in red
   not in magenta"* — is what prompted looking at the actual colour rather than trusting the threshold.
2. **Keep only the largest connected component.** A hand-drawn mark is one continuous stroke; strays are
   isolated specks. **Three** stray pixels were enough to drag the ink bbox from 29.6 mm to 45.7 mm.
3. **`np.kron` does not grow to fit.** `np.kron(keep, np.ones((down, down), bool))` returns a
   `(Hs*down, Ws*down)` array that is *smaller* than the mask when the image is not an exact multiple of
   `down`, and slicing cannot enlarge it — `ValueError: operands could not be broadcast together with
   shapes (686,1162) (684,1160)`. Write it into a `np.zeros_like(mask)` instead.

## Scale honesty when the feature fit is ambiguous

The mm figures rested on which two connectors the detected rings were: **J5/J6** (13.4 mm apart) gives
**18.06 px/mm**, **J16/J6** (32.7 mm) gives **7.40 px/mm** — a factor of 2.4 on every millimetre value.
The pixel measurements (535 × 445 px, 178,000 px²) are unconditional; the mm ones are conditional.

Report it that way rather than picking one: state the pixel values as solid, the mm values as conditional
on the identification, and name the measurement that settles it (a connector's own **1.27 mm pin pitch**,
which repeats 5× per connector, is a third independent scale).
