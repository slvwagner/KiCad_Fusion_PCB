#!/usr/bin/env python3
"""Two panels: the reviewer's marks untouched, and the same image with the measurement overlaid.

Why two panels: drawing the measured outline over the reviewer's own stroke HIDES it - a 2.4 pt cyan line
erases a ~6 px red line, and the reviewer's response was "I cant see my marks in red I have done". An
overlay that hides the thing being measured is not a check on it. With their line untouched in the upper
panel, the lower panel's outline can be judged against it directly.

    python show_mark_and_measurement.py SOURCE.png REPORT.json --out OUT.png

SOURCE.png is the marked screenshot, REPORT.json the measurement (needs calibration.px_per_mm,
outline_mm, bbox_mm, enclosed_area_mm2). The outline is converted from board mm back to the source's
pixels using the report's own calibration, so it lands where it was measured.
"""
import argparse
import json
from pathlib import Path

import fitz

HEAD = 34.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("report")
    ap.add_argument("--out", default="marks-and-measurement.png")
    a = ap.parse_args()
    img, out = Path(a.image), Path(a.out)
    R = json.loads(Path(a.report).read_text(encoding="utf-8"))
    scale = R["calibration"]["px_per_mm"]
    cal = R["calibration"]
    cx, cy = cal.get("anchor_px", [0.0, 0.0])
    ox, oy = cal.get("origin_mm", [0.0, 0.0])

    # the source's pixel size - NOT its page rect, which pymupdf sizes from DPI metadata
    pm = fitz.Pixmap(str(img))
    W, H = float(pm.width), float(pm.height)

    doc = fitz.open()
    page = doc.new_page(width=W, height=HEAD * 2 + H * 2)
    top = fitz.Rect(0, HEAD, W, HEAD + H)
    bottom = fitz.Rect(0, HEAD * 2 + H, W, HEAD * 2 + H * 2)
    page.insert_image(top, filename=str(img))
    page.insert_image(bottom, filename=str(img))

    def P(x, y):
        return fitz.Point(bottom.x0 + x * bottom.width / W, bottom.y0 + y * bottom.height / H)

    # labels: light-on-dark below the top panel, dark-on-light above it - a white label that lands on the
    # white page margin is invisible, which happened on the first attempt
    page.insert_text(fitz.Point(12, 24), "1)  the marks as they were sent  (nothing added)",
                     fontsize=15, color=(0.15, 0.15, 0.18))
    page.insert_text(fitz.Point(12, HEAD + H + 24), "2)  the same image, with the measurement overlaid",
                     fontsize=15, color=(0, 0.75, 0.75))

    pts = [P(cx + (x - ox) * scale, cy - (y - oy) * scale) for x, y in R["outline_mm"]]
    sh = page.new_shape()
    sh.draw_polyline(pts + [pts[0]])
    sh.finish(color=(0, 1, 1), fill=(0, 1, 1), fill_opacity=0.10, width=2.0, closePath=True)
    sh.commit()

    rows = [
        ("measurement of the marked region", (0, 1, 1), 16),
        (f"enclosed area   {R['enclosed_area_mm2']:.0f} mm2", (1, 1, 1), 15),
        (f"extent          {R['bbox_mm'][2] - R['bbox_mm'][0]:.1f} x "
         f"{R['bbox_mm'][3] - R['bbox_mm'][1]:.1f} mm", (1, 1, 1), 15),
        (f"position        x {R['bbox_mm'][0]:.1f}..{R['bbox_mm'][2]:.1f}  "
         f"y {R['bbox_mm'][1]:.1f}..{R['bbox_mm'][3]:.1f} mm", (1, 1, 1), 15),
        (f"scale           {scale:.2f} px/mm ({cal.get('source', '?')})", (1, 1, 1), 15),
        ("cyan = measured outline   ·   red = your stroke", (0.7, 0.75, 0.8), 13),
    ]
    bx, by = 20, HEAD * 2 + H + 18
    page.draw_rect(fitz.Rect(P(bx, by - bottom.y0), P(bx + 430, by - bottom.y0 + 186)),
                   color=(0.55, 0.6, 0.66), fill=(0.04, 0.07, 0.1), fill_opacity=0.85, width=1.2)
    for i, (t, c, fs) in enumerate(rows):
        page.insert_text(P(bx + 16, by - bottom.y0 + 30 + i * 28), t, fontsize=fs, color=c)

    page.get_pixmap(dpi=100).save(str(out))
    print(f"wrote {out}: panel 1 = marks untouched, panel 2 = measurement overlaid")


if __name__ == "__main__":
    main()
