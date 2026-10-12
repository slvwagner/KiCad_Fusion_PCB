"""hermes-verify-markmeasure.py - does the generic measurement actually work?

The only way to show a measuring instrument works is to hand it something whose size you already know.
This builds a synthetic print-screen in the shape of a review page:

  * a known 10 mm magenta scale bar (200 px at 20 px/mm) - the tool must recover the scale from it;
  * a hand-drawn-style RED loop round a known region - the tool must recover its area and bbox;
  * SALMON component bodies (#e8886f) as bait - a loose red mask measures those by mistake, so if the
    tool returns them the area will be wildly wrong and this test fails;
  * a grey board outline and some copper lines as distraction.

Rendered at 72 dpi so 1 pt == 1 px, which makes the ground truth exact. Ground truth is the DRAWN
polygon's shoelace area, and the strokes are ~4 px wide, so the tool (which measures the stroke
centreline) is expected to land close, not exact: tolerances are 5% on area and 0.4 mm on extents.

Cleanup deletes only this test's own artefacts - an earlier version used a glob that matched the script
itself and deleted it mid-run.
"""
import json
import math
import random
import subprocess
import sys
from pathlib import Path

import fitz

SCALE = 20.0                      # px per mm, enforced by rendering at 72 dpi
BAR_MM = 10.0
HERE = Path(__file__).resolve().parent
STEM = "hermes-verify-markmeasure"
IMG = HERE / f"{STEM}.png"
DOCS = (HERE / f"{STEM}-marked.json", HERE / f"{STEM}-marked-overlay.png")

# ---- build the fake print-screen -------------------------------------------------------------
doc = fitz.open()
page = doc.new_page(width=1200, height=900)
page.draw_rect(fitz.Rect(30, 30, 1170, 870), color=(0.62, 0.67, 0.72), width=1.5)
for i in range(14):
    page.draw_line(fitz.Point(70 + i * 60, 90), fitz.Point(70 + i * 60, 800),
                   color=(0.55, 0.72, 0.85), width=0.8)
for bx in range(80, 340, 84):                                   # salmon bait
    page.draw_rect(fitz.Rect(bx, 620, bx + 66, 760), color=None, fill=(0.91, 0.53, 0.44))
page.draw_rect(fitz.Rect(900, 830, 900 + SCALE * BAR_MM, 838), color=None, fill=(1, 0, 1))

random.seed(11)
corners = [(SCALE * 20, SCALE * 8), (SCALE * 34, SCALE * 7),
           (SCALE * 36, SCALE * 20), (SCALE * 19, SCALE * 22)]
loop = []
for i in range(len(corners)):
    a, b = corners[i], corners[(i + 1) % len(corners)]
    for s in range(9):
        t = s / 9
        loop.append(fitz.Point(a[0] + (b[0] - a[0]) * t + random.uniform(-3, 3),
                               a[1] + (b[1] - a[1]) * t + random.uniform(-3, 3)))
page.draw_polyline(loop + [loop[0]], color=(1, 0, 0), width=4)
page.get_pixmap(dpi=72).save(IMG)


def shoelace(pts):
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


truth_mm2 = shoelace([(p.x, p.y) for p in loop]) / SCALE ** 2
xs = [p.x for p in loop]
ys = [p.y for p in loop]
truth_w = (max(xs) - min(xs)) / SCALE
truth_h = (max(ys) - min(ys)) / SCALE
print(f"ground truth: enclosed {truth_mm2:.1f} mm2, extent {truth_w:.2f} x {truth_h:.2f} mm")
print(f"scale bar drawn {SCALE * BAR_MM:.0f} px for {BAR_MM} mm  (true scale {SCALE} px/mm)")

# ---- run the turnkey tool --------------------------------------------------------------------
tool = HERE / "measure_marked.py"
r = subprocess.run([sys.executable, str(tool), str(IMG)], capture_output=True, text=True)
print("--- tool output ---")
print(r.stdout.strip())
if r.returncode != 0:
    print(r.stderr.strip())
    raise SystemExit(f"tool exited {r.returncode}")

rep = json.loads(DOCS[0].read_text(encoding="utf-8"))
got_mm2 = rep["enclosed_area_mm2"]
got_w = rep["bbox_mm"][2] - rep["bbox_mm"][0]
got_h = rep["bbox_mm"][3] - rep["bbox_mm"][1]
got_scale = rep["calibration"]["px_per_mm"]

fails = []
if abs(got_scale - SCALE) > 0.02 * SCALE:
    fails.append(f"recovered scale {got_scale} px/mm, true {SCALE}")
if abs(got_mm2 - truth_mm2) > 0.05 * truth_mm2:
    fails.append(f"enclosed area {got_mm2} mm2 vs ground truth {truth_mm2:.1f} (tolerance 5%)")
if abs(got_w - truth_w) > 0.4:
    fails.append(f"width {got_w:.2f} vs {truth_w:.2f} mm (tolerance 0.4)")
if abs(got_h - truth_h) > 0.4:
    fails.append(f"height {got_h:.2f} vs {truth_h:.2f} mm (tolerance 0.4)")
if got_mm2 > 350:
    fails.append(f"area {got_mm2} mm2 suggests the salmon bodies were measured as the mark")
if not DOCS[1].exists():
    fails.append("no overlay written")

print(f"\nmeasured: scale {got_scale} px/mm, enclosed {got_mm2} mm2, extent {got_w:.2f} x {got_h:.2f} mm")
print(f"          area error {abs(got_mm2 - truth_mm2) / truth_mm2 * 100:.1f}%  "
      f"(inset corrected {rep.get('stroke_inset_mm')} mm, interior was "
      f"{rep.get('enclosed_area_interior_mm2')} mm2)")
print()
for p in (IMG, *DOCS):
    p.unlink(missing_ok=True)
if fails:
    print("AD-HOC VERIFICATION FAILED:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("AD-HOC VERIFICATION PASSED: the tool recovered the true scale from the bar alone and the marked "
      "loop's area and extents within tolerance; the salmon bait was not measured as ink.")
