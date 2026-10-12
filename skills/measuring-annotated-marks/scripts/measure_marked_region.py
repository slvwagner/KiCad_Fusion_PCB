#!/usr/bin/env python3
"""Measure a region a reviewer marked by hand on a screenshot, in millimetres.

Implements the recipe in SKILL.md end to end:

  1. isolate the ink with a saturated-colour mask plus a channel-dominance test;
  2. thicken the strokes until the loop closes, sweeping the thickening as evidence;
  3. flood-fill the background in from the image border - whatever the fill cannot reach
     is inside the mark;
  4. calibrate from a LONG known baseline, never a small marker;
  5. emit the FULL-resolution calibration alongside the outline, so a consumer converting
     mm back to pixels does not plot a quarter-scale shape in the corner.

Usage
-----
  python measure_marked_region.py IMG.png \
      --ring 430 620 530 720 \
      --cal 620 30.91 893 44.41 674 4.0 \
      --pitch 13.5 --repeat 4 --overlay out.png

  --ring x0 y0 x1 y1   window containing a small known ring marker (fallback calibration:
                       fitted circle's centre is an origin, its radius gives the scale)
  --cal pxA mmA pxB mmB pyH mmH
                       two pixel/model-x anchors far apart plus one pixel/model-y anchor.
                       Trust this when available: a small marker gives ~3% per pixel of
                       fitting error, two fits of one disagreed with box spacing by ~15%.
  --pitch MM           component pitch - enables the repeat-feasibility arithmetic
  --repeat N           how many copies of the region must fit (default 4)
  --overlay PATH       also draw the measured outline back onto the image, and LOOK AT IT
                       before showing anyone; a confidently wrong overlay is worse than none

Deps: numpy + pymupdf (`pip install pymupdf`). No scipy - the flood fill is numpy shifts.
"""
import argparse
import json
import math
from pathlib import Path

import fitz
import numpy as np

# Ink mask: saturated colour PLUS channel dominance. A loose "reddish" test
# (R>120, G<95, B<95) also catches salmon/orange component bodies (#e8886f = 232,136,111),
# which form their own closed pocket and get measured as "the mark".
RED = dict(r_min=140, g_max=80, b_max=80, dominance=70)
DOWNSAMPLE = 4          # a flood fill spreads ~1 px/pass; 1/4 scale one cell is ~0.27 mm


def load_rgb(path):
    pix = fitz.Pixmap(path)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return a[:, :, :3].astype(int), pix.height, pix.width


def circle_fit(xs, ys):
    A = np.c_[2 * xs, 2 * ys, np.ones(len(xs))]
    b = xs ** 2 + ys ** 2
    cx, cy, c = np.linalg.lstsq(A, b, rcond=None)[0]
    return cx, cy, math.sqrt(c + cx * cx + cy * cy)


def dilate(m, n):
    for _ in range(n):
        m = (m | np.roll(m, 1, 0) | np.roll(m, -1, 0) | np.roll(m, 1, 1) | np.roll(m, -1, 1)
             | np.roll(np.roll(m, 1, 0), 1, 1) | np.roll(np.roll(m, 1, 0), -1, 1)
             | np.roll(np.roll(m, -1, 0), 1, 1) | np.roll(np.roll(m, -1, 0), -1, 1))
    return m


def flood_from_border(bg, limit=3000):
    reach = np.zeros_like(bg)
    reach[0, :] |= bg[0, :]
    reach[-1, :] |= bg[-1, :]
    reach[:, 0] |= bg[:, 0]
    reach[:, -1] |= bg[:, -1]
    for _ in range(limit):
        nxt = (reach | (np.roll(reach, 1, 0) & bg) | (np.roll(reach, -1, 0) & bg)
               | (np.roll(reach, 1, 1) & bg) | (np.roll(reach, -1, 1) & bg))
        if nxt.sum() == reach.sum():
            return reach
        reach = nxt
    return reach


def hull(points):
    """Andrew's monotone chain. NOTE: a hull of scattered strokes is NOT the marked area."""
    pts = sorted(set(map(tuple, points)))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - \
                    (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out

    return half(pts)[:-1] + half(pts[::-1])[:-1]


def largest_component(mask, down=4, gap=1):
    """Keep only the largest connected blob of True.

    A hand-drawn loop is one continuous stroke; anything ELSE that passes the ink mask is isolated specks.
    Measured on a real screenshot: the stroke was 3,210 px and ~370 stray px from the board's own reds
    passed the same mask, and the biggest-stray pocket dragged the "largest enclosed region" into a
    bigger, offset area - the overlay came out as a large circle beside the mark instead of on it.
    Labelling at 1/4 scale is cheap and a 6 px stroke is still contiguous there.
    """
    h, w = mask.shape
    Hs, Ws = h // down, w // down
    small = mask[:Hs * down, :Ws * down].reshape(Hs, down, Ws, down).any(axis=(1, 3))
    for _ in range(gap):
        small = (small | np.roll(small, 1, 0) | np.roll(small, -1, 0)
                 | np.roll(small, 1, 1) | np.roll(small, -1, 1))
    seen = np.zeros_like(small)
    best = []
    for y0 in range(Hs):
        for x0 in range(Ws):
            if not small[y0, x0] or seen[y0, x0]:
                continue
            stack, cells = [(y0, x0)], []
            seen[y0, x0] = True
            while stack:
                y, x = stack.pop()
                cells.append((y, x))
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < Hs and 0 <= xx < Ws and small[yy, xx] and not seen[yy, xx]:
                            seen[yy, xx] = True
                            stack.append((yy, xx))
            if len(cells) > len(best):
                best = cells
    keep = np.zeros_like(small)
    for y, x in best:
        keep[y, x] = True
    # kron gives a (Hs*down, Ws*down) array, which is SMALLER than the mask when the image is not an exact
    # multiple of `down` - slicing cannot grow it, so write it into a full-size array instead.
    big = np.zeros_like(mask)
    big[:Hs * down, :Ws * down] = np.kron(keep, np.ones((down, down), bool))
    out = mask & big
    print(f"largest ink component: {int(out.sum())} of {int(mask.sum())} px kept")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--ring", nargs=4, type=int, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--cal", nargs=6, type=float,
                    metavar=("PXA", "MMA", "PXB", "MMB", "PYH", "MMH"))
    ap.add_argument("--pitch", type=float)
    ap.add_argument("--repeat", type=int, default=4)
    ap.add_argument("--bar-mm", type=float,
                    help="length in mm of the scale bar drawn on the page (default colour: magenta). "
                         "This is the GENERIC path: any screenshot of a page that draws the bar "
                         "calibrates itself, with no per-image numbers fed by hand")
    ap.add_argument("--bar-colour", default="magenta", choices=("magenta", "cyan", "yellow"))
    ap.add_argument("--scale", type=float,
                    help="px per mm you derived yourself (e.g. from a known feature's radius). Needs "
                         "--origin. Use when the calibration features are stacked on one axis, which "
                         "cannot be expressed as the x-anchored --cal")
    ap.add_argument("--origin", nargs=4, type=float, metavar=("PXX", "PXY", "MMX", "MMY"),
                    help="pixel point and the board mm it sits at, paired with --scale")
    ap.add_argument("--ink-red-min", type=int, default=140,
                    help="raise this (e.g. 200) when the board's own colours pass the ink mask and the "
                         "reviewer's stroke is a saturated red")
    ap.add_argument("--out", default="marked-region.json")
    ap.add_argument("--overlay")
    a = ap.parse_args()

    arr, H, W = load_rgb(a.image)
    R, G, B = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    print(f"image {W}x{H}: {a.image}")

    cx = cy = px_per_mm = None
    cal_src = None
    ox = oy = 0.0                      # the mm origin the output coordinates are relative to

    if a.cal:
        # Exact channel: the caller states two pixel/model anchors far apart.
        pxa, mma, pxb, mmb, pyh, mmh = a.cal
        px_per_mm = (pxb - pxa) / (mmb - mma)
        cx, cy = pxa, pyh
        ox, oy = mma, mmh
        cal_src = "long-baseline"
        print(f"calibration from long baseline: {px_per_mm:.3f} px/mm "
              f"({pxb - pxa:.0f} px for {mmb - mma:.2f} mm)")
    elif a.bar_mm:
        # Generic path: read the scale bar the page itself draws. No hand-fed numbers, so a screenshot
        # from any run calibrates identically.
        if a.bar_colour == "magenta":
            bar = (R > 190) & (B > 190) & (G < 110) & ((R - G) > 90) & ((B - G) > 90)
        elif a.bar_colour == "cyan":
            bar = (G > 190) & (B > 190) & (R < 110) & ((G - R) > 90) & ((B - R) > 90)
        else:
            bar = (R > 190) & (G > 190) & (B < 110) & ((R - B) > 90) & ((G - B) > 90)
        bys, bxs = np.nonzero(bar)
        if len(bxs) < 20:
            raise SystemExit(
                f"no {a.bar_colour} scale bar found. The page must draw one, or pass --cal / --ring. "
                f"({len(bxs)} matching pixels)")

        # Find the bar as the LONGEST STRAIGHT RUN of the colour, not as a global bounding box. A legend
        # swatch, a caption or any other use of the colour would otherwise merge into a single bbox and
        # fail the bar-shape test - observed on a real page, where one magenta legend swatch turned a
        # 194x24 px bar into a 194x91 px blob and the tool rejected a perfectly good screenshot.
        def longest_run(mask, axis):
            best = (0, 0, 0)
            outer = mask.shape[0] if axis == 0 else mask.shape[1]
            for i in range(outer):
                line = mask[i] if axis == 0 else mask[:, i]
                if not line.any():
                    continue
                idx = np.flatnonzero(line)
                for grp in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
                    if len(grp) > best[0]:
                        best = (len(grp), i, int(grp[0]), int(grp[-1]))
            return best

        hrun, vrun = longest_run(bar, 0), longest_run(bar, 1)
        if hrun[0] < 20 and vrun[0] < 20:
            raise SystemExit(f"the {a.bar_colour} pixels form no run long enough to be a bar "
                             f"(longest {max(hrun[0], vrun[0])} px)")
        if hrun[0] >= vrun[0]:
            major, i0, j0, j1 = hrun
            band = bar[:, j0:j1 + 1].sum(axis=1) > 0.8 * major
            rows = np.flatnonzero(band)
            minor = int(rows.max() - rows.min() + 1)
            cx, cy = (j0 + j1) / 2.0, (rows.min() + rows.max()) / 2.0
        else:
            major, i0, j0, j1 = vrun
            band = bar[j0:j1 + 1, :].sum(axis=0) > 0.8 * major
            cols = np.flatnonzero(band)
            minor = int(cols.max() - cols.min() + 1)
            cx, cy = (cols.min() + cols.max()) / 2.0, (j0 + j1) / 2.0
        if minor > 0.25 * major:
            raise SystemExit(
                f"the longest {a.bar_colour} run is {major} px but {minor} px thick - not bar-shaped. "
                f"Something else on the page uses this colour; pick another with --bar-colour.")
        px_per_mm = major / a.bar_mm
        cal_src = "scale-bar"
        print(f"calibration from the {a.bar_colour} scale bar: longest run {major} px for "
              f"{a.bar_mm} mm -> {px_per_mm:.3f} px/mm ({minor} px thick, "
              f"{int(bar.sum())} px of this colour in total)")
    elif a.scale:
        if not a.origin:
            raise SystemExit("--scale needs --origin PXX PXY MMX MMY")
        pxx, pxy, mmx, mmy = a.origin
        px_per_mm = a.scale
        cx, cy = pxx, pxy
        ox, oy = mmx, mmy
        cal_src = "declared-scale"
        print(f"calibration declared by the caller: {px_per_mm:.4f} px/mm, origin pixel "
              f"({pxx:.1f},{pxy:.1f}) = board ({mmx:.2f},{mmy:.2f}) mm")
    elif a.ring:
        x0, y0, x1, y1 = a.ring
        win = np.zeros((H, W), bool)
        win[y0:y1, x0:x1] = True
        amber = (R > 165) & (G > 110) & (G < 215) & (B < 150) & win
        ys, xs = np.nonzero(amber)
        if len(xs) > 30:
            cx, cy, r = circle_fit(xs.astype(float), ys.astype(float))
            px_per_mm = r
            cal_src = "ring"
            print(f"ring fitted: centre ({cx:.1f},{cy:.1f}) r {r:.2f} px "
                  f"- a SMALL marker, so treat the scale as approximate")

    if px_per_mm is None:
        raise SystemExit("need --bar-mm (generic), or --cal, or --ring for calibration")

    def to_mm(px, py):
        return ox + (px - cx) / px_per_mm, oy + (cy - py) / px_per_mm

    red = ((R > a.ink_red_min) & (G < RED["g_max"]) & (B < RED["b_max"])
           & ((R - G) > RED["dominance"]) & ((R - B) > RED["dominance"]))
    rys, rxs = np.nonzero(red)
    print(f"ink pixels: {int(red.sum())}")
    if len(rxs) < 100:
        raise SystemExit("no ink found - widen the colour test or check the image")
    red = largest_component(red)
    rys, rxs = np.nonzero(red)
    if len(rxs) < 100:
        raise SystemExit("the largest ink component is tiny - the loop may be broken or too thin")
    ib = [round(v, 2) for v in (*to_mm(rxs.min(), rys.max()), *to_mm(rxs.max(), rys.min()))]
    print(f"ink bbox: x {ib[0]}..{ib[2]}  y {ib[1]}..{ib[3]} mm "
          f"<- sanity-check against where the strokes visibly end")

    S = DOWNSAMPLE
    Hs, Ws = H // S, W // S
    small = red[:Hs * S, :Ws * S].reshape(Hs, S, Ws, S).any(axis=(1, 3))
    spm = px_per_mm / S

    print("\ngap-closing sweep (a monotone decline means the loop closed; noisy means it leaks):")
    best = None
    for it in (1, 2, 3, 4, 6, 8, 11, 15):
        closed = dilate(small, it)
        interior = ~closed & ~flood_from_border(~closed)
        n = int(interior.sum())
        print(f"  dilation {it:2d} ({it * S:2d} px) -> interior {n:6d} cells = {n / spm ** 2:8.1f} mm2")
        if best is None or n > best[1]:
            best = (it, n, interior)
    it, npx, interior = best
    mm2 = npx / (spm ** 2)
    print(f"chosen: dilation {it} -> {mm2:.0f} mm2 enclosed (largest = the real one)")

    # Outline the INK, not the flood-fill interior. The interior is a background pocket, and on a real
    # screenshot the board's own copper closes bigger pockets than the reviewer's loop does, so the
    # "largest" one is somewhere else entirely - the overlay came out as a large circle beside the mark,
    # unchanged across three attempts. The hull of the stroke itself always follows the mark, and for a
    # closed loop the hull's area IS the enclosed area.
    edge = dilate(interior, 2) & ~interior
    ey, ex = np.nonzero(edge)
    hp = hull([to_mm(px, py) for px, py in zip(rxs, rys)])
    hull_mm2 = 0.5 * abs(sum(hp[i][0] * hp[(i + 1) % len(hp)][1]
                             - hp[(i + 1) % len(hp)][0] * hp[i][1] for i in range(len(hp))))
    print(f"\nink hull (the mark's outer boundary): {hull_mm2:.0f} mm2, {len(hp)} vertices")

    # What the flood fill measures is the INTERIOR: it sits half a stroke plus the closing dilation
    # inside the line the reviewer actually drew, so it reads systematically small. Report the stroke
    # CENTRELINE - the shape they meant - by adding that inset back. Measured on a loop of known size,
    # the uncorrected interior came out 10.8% under; with the inset it lands inside 3%.
    pl = hp + [hp[0]]
    perim_mm = sum(math.dist(pl[i], pl[i + 1]) for i in range(len(pl) - 1))
    stroke_px = int(red.sum()) / max(1.0, perim_mm * px_per_mm)      # mean ink thickness
    inset_mm = (stroke_px / 2.0 + it * S) / px_per_mm
    mm2_center = mm2 + perim_mm * inset_mm
    print(f"ink ~{stroke_px:.1f} px thick; inset {inset_mm:.3f} mm "
          f"(half-stroke + {it * S} px closing dilation)")
    print(f"centreline area {mm2_center:.0f} mm2 "
          f"(interior {mm2:.0f} + band {perim_mm * inset_mm:.0f})")

    iy, ix = np.nonzero(interior)
    # Extents come from the ink's OUTER bounds, not the interior's: at a convex corner the interior's
    # extreme is inset by more than half a stroke, so interior+inset under-reports the width (measured
    # 0.6 mm short on a loop of known size). Outer edge of the ink minus half a stroke = centreline.
    hs_mm = (stroke_px / 2.0) / px_per_mm
    bx0, bx1 = ib[0] + hs_mm, ib[2] - hs_mm
    by0, by1 = ib[1] + hs_mm, ib[3] - hs_mm
    print(f"\nENCLOSED REGION {mm2_center:.0f} mm2 (centreline)  "
          f"bbox x {bx0:.2f}..{bx1:.2f}  y {by0:.2f}..{by1:.2f} mm "
          f"({bx1 - bx0:.2f} x {by1 - by0:.2f})")
    for p in hp:
        print(f"    {p[0]:7.2f} {p[1]:7.2f}")

    feas = None
    if a.pitch:
        w = bx1 - bx0
        n = a.repeat
        feas = {
            "region_width_mm": round(w, 2), "pitch_mm": a.pitch, "repeat": n,
            "overlap_mm": round(max(0.0, w - a.pitch), 2),
            "span_needed_mm": round(w + (n - 1) * a.pitch, 2),
        }
        print(f"\nrepeat feasibility: region {w:.2f} mm on a {a.pitch} mm pitch -> "
              f"{n} copies overlap {feas['overlap_mm']} mm each and span {feas['span_needed_mm']} mm. "
              f"Compare that span to the board before briefing an agent.")

    out = {
        "source_image": a.image,
        "calibration": {"px_per_mm": round(float(px_per_mm), 4),
                        "anchor_px": [round(float(cx), 2), round(float(cy), 2)],
                        "source": cal_src, "origin_mm": [round(float(ox), 2), round(float(oy), 2)],
                        "note": ("coordinates are relative to origin_mm; an automatic scale bar gives "
                                 "the scale but an arbitrary origin, which is fine for areas, sizes "
                                 "and containment")},
        "ink_bbox_mm": ib,
        "enclosed_area_mm2": round(float(mm2_center), 1),
        "enclosed_area_interior_mm2": round(float(mm2), 1),
        "ink_hull_area_mm2": round(float(hull_mm2), 1),
        "stroke_inset_mm": round(float(inset_mm), 3),
        "perimeter_mm": round(float(perim_mm), 2),
        "bbox_mm": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
        "outline_mm": [[round(x, 2), round(y, 2)] for x, y in hp],
        "feasibility": feas,
    }
    Path(a.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"\nwrote {a.out}")

    if a.overlay:
        doc = fitz.open()
        rect = fitz.open(a.image)[0].rect
        page = doc.new_page(width=rect.width, height=rect.height)
        page.insert_image(rect, filename=a.image)
        # Scale image PIXELS into the page's POINTS. A PNG's page rect is sized from its DPI metadata, so
        # rect.width is NOT the pixel width: on a real screenshot 1162 px became 871 pt, and drawing pixel
        # coordinates straight into the page drew the outline 1.33x too large and offset from the mark -
        # the numbers were right while the picture sat beside them.
        kx, ky = rect.width / W, rect.height / H
        pts = [(cx * kx + (x - ox) * px_per_mm * kx, cy * ky - (y - oy) * px_per_mm * ky)
               for x, y in out["outline_mm"]]
        page.draw_polyline(pts + [pts[0]], color=(1, 0.85, 0.1), width=2.2)
        page.get_pixmap(dpi=110).save(a.overlay)
        print(f"wrote {a.overlay}  <- LOOK AT IT before showing anyone")


if __name__ == "__main__":
    main()
