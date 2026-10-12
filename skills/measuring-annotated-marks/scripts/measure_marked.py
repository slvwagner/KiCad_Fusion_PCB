#!/usr/bin/env python3
"""Turnkey: measure the region the reviewer marked on a screenshot. One argument, no calibration.

    python measure_marked.py SCREENSHOT.png [bar_mm]

Writes  SCREENSHOT-marked.json          - the outline in mm, enclosed area, bbox, feasibility
and     SCREENSHOT-marked-overlay.png   - the measured outline drawn back onto the image

This is the reusable path. It calibrates itself from the magenta scale bar the review pages draw
(10 mm by default), so a screenshot needs no hand-fed numbers and every run measures the same way.
If the page has no bar, it says so and tells you to pass --cal to measure_marked_region.py directly -
it never guesses a scale.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure_marked_region as M                  # noqa: E402


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    img = Path(sys.argv[1])
    if not img.exists():
        raise SystemExit(f"no such image: {img}")
    bar_mm = sys.argv[2] if len(sys.argv) > 2 else "10"
    stem = img.with_suffix("")

    sys.argv = ["measure_marked_region.py", str(img),
                "--bar-mm", bar_mm,
                "--out", f"{stem}-marked.json",
                "--overlay", f"{stem}-marked-overlay.png"]
    M.main()
    print(f"\nmark measured -> {stem}-marked.json")
    print(f"                 {stem}-marked-overlay.png  <- LOOK AT IT before trusting the numbers")


if __name__ == "__main__":
    main()
