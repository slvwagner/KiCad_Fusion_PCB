#!/usr/bin/env python3
"""Assert that a drawn overlay actually sits on the mark - numerically, not by eye.

    python verify_overlay_offsets.py SOURCE.png OVERLAY.png [--ink-red-min 220] [--outline-blue-max 50]

Prints the ink's pixel bbox in the source, the drawn outline's bbox in the overlay rescaled into the
source's frame, and the four offsets. Exits 1 when any offset exceeds --tol.

Why this exists. An outline drawn 1.33x too large and offset from the reviewer's mark looked plausible
for three successive rounds, and "it looks unchanged" was wrongly taken as evidence that the geometry had
not changed. Two cheap facts settle it: this bbox assertion, and an md5 comparison of successive overlay
files (to tell "the drawing really is identical" from "I am re-reading a stale impression of it", which
this script also prints).

Extracted from a probe that found a real pymupdf units bug - see
`references/overlay-and-ink-isolation.md`. The two colour masks are the ones that worked on a board
screenshot (stroke `rgb(230,27,27)`, outline `(255,217,26)`); adjust for other colour schemes.
"""
import argparse
import hashlib
import sys
from pathlib import Path

import fitz
import numpy as np


def load(path):
    pm = fitz.Pixmap(str(path))
    arr = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, pm.n)[:, :, :3].astype(int)
    return arr, pm.width, pm.height


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="the reviewer's marked screenshot")
    ap.add_argument("overlay", help="the image an overlay was drawn onto")
    ap.add_argument("--ink-red-min", type=int, default=220,
                    help="R threshold for the reviewer's stroke; raise it until the ink count stops "
                         "changing (loose values admit the board's own reds)")
    ap.add_argument("--outline-blue-max", type=int, default=50,
                    help="B ceiling for the drawn outline. Keep this tight: a page caption in #ffd84a "
                         "(blue 74) passes a looser test and its corner pixels fake a frame-spanning line")
    ap.add_argument("--tol", type=float, default=30.0, help="max allowed offset, in SOURCE pixels")
    a = ap.parse_args()

    src, W, H = load(a.source)
    R, G, B = src[:, :, 0], src[:, :, 1], src[:, :, 2]
    ys, xs = np.nonzero((R > a.ink_red_min) & (G < 80) & (B < 80))
    if len(xs) < 50:
        raise SystemExit(f"no ink found with R>{a.ink_red_min}, G<80, B<80 ({len(xs)} px) - widen it or "
                         f"check the stroke colour by Counter-ing the pixels")
    ink = (xs.min(), xs.max(), ys.min(), ys.max())
    print(f"source  {Path(a.source).name}: {W}x{H} px, ink {len(xs)} px, "
          f"bbox x {ink[0]}..{ink[1]} y {ink[2]}..{ink[3]}")

    ov, OW, OH = load(a.overlay)
    R, G, B = ov[:, :, 0], ov[:, :, 1], ov[:, :, 2]
    ys2, xs2 = np.nonzero((R > 230) & (G > 190) & (G < 245) & (B < a.outline_blue_max))
    if len(xs2) < 50:
        raise SystemExit(f"no outline pixels with R>230, 190<G<245, B<{a.outline_blue_max} "
                         f"({len(xs2)} px) - check the outline colour")
    k = OW / W
    print(f"overlay {Path(a.overlay).name}: {OW}x{OH} px, outline {len(xs2)} px, "
          f"bbox x {xs2.min()}..{xs2.max()} y {ys2.min()}..{ys2.max()}  (render scale {k:.4f}x source)")

    got = [xs2.min(), xs2.max(), ys2.min(), ys2.max()]
    want = [ink[0] * k, ink[1] * k, ink[2] * k, ink[3] * k]
    for name, g, w in zip(("left", "right", "top", "bottom"), got, want):
        print(f"   {name:7} drawn {g:7.0f}   expected {w:7.0f}   offset {g - w:+6.0f} px")

    worst = max(abs(g - w) for g, w in zip(got, want))
    print(f"\n  md5 source {hashlib.md5(Path(a.source).read_bytes()).hexdigest()[:12]}  "
          f"overlay {hashlib.md5(Path(a.overlay).read_bytes()).hexdigest()[:12]}")

    if worst > a.tol:
        print(f"\nOUTLINE IS OFF THE MARK: worst offset {worst:.0f} px > tol {a.tol:.0f}")
        print("  If the outline is roughly 1.3x too large, suspect pymupdf UNITS: a PNG's page rect is")
        print("  sized from DPI metadata, so scale pixels into points before drawing -")
        print("      kx, ky = rect.width / W, rect.height / H")
        return 1
    print(f"\nOUTLINE SITS ON THE MARK: worst offset {worst:.0f} px <= tol {a.tol:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
