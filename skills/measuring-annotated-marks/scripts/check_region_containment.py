#!/usr/bin/env python3
"""Does a placement actually sit inside the region that was asked for?

Point-in-polygon against the outline, not the bounding box. A rectangular fill of an irregular
region's bbox passes every box test while leaving a third of the parts outside the outline - the
failure this exists to catch.

Usage:
    python check_region_containment.py --parts placed-model.json --outline region.json \
        [--poly-key outline_mm] [--parts-key variants] [--variant "new (spread)"] \
        [--state-key state] [--fixed-value fixed]

--parts accepts either a JSON file containing a list of parts ({"ref":..,"x":..,"y":..}), or a model
whose variant holds them (pass --variant). Parts carry an optional state field so the report can
separate parts that were forbidden to move from parts the placement itself moved - counting a
ruled-fixed connector as evidence of a bad arrangement overstates the finding.

Prints: counts inside/outside, the same split for the bounding box (for contrast), and the extents
and aspect of the placement against the region, because "wrong shape" and "wrong fit" are different
complaints.
"""
import argparse
import json
import sys


def load_parts(path, variant, parts_key):
    data = json.load(open(path, encoding="utf-8"))
    if variant:
        holder = data.get(parts_key) or {}
        if variant not in holder:
            sys.exit(f"variant {variant!r} not in {parts_key}: {list(holder)}")
        return holder[variant].get("parts") or holder[variant]
    if isinstance(data, dict) and "parts" in data:
        return data["parts"]
    if isinstance(data, list):
        return data
    sys.exit("could not find a parts list; pass --variant or a file with a top-level 'parts'")


def load_outline(path, poly_key):
    data = json.load(open(path, encoding="utf-8"))
    poly = data.get(poly_key) if isinstance(data, dict) else None
    if not poly:
        sys.exit(f"no {poly_key!r} in {path}; keys: {list(data) if isinstance(data, dict) else 'list'}")
    return [(float(p[0]), float(p[1])) for p in poly]


def inside(x, y, poly):
    """Ray casting."""
    hit, n = False, len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", required=True)
    ap.add_argument("--outline", required=True)
    ap.add_argument("--poly-key", default="outline_mm")
    ap.add_argument("--parts-key", default="variants")
    ap.add_argument("--variant", default=None)
    ap.add_argument("--state-key", default="state")
    ap.add_argument("--fixed-value", default="fixed")
    ap.add_argument("--bbox-key", default="bbox_mm", help="key in the outline file holding the bbox")
    a = ap.parse_args()

    parts = load_parts(a.parts, a.variant, a.parts_key)
    poly = load_outline(a.outline, a.poly_key)
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    bb = (min(xs), min(ys), max(xs), max(ys))

    ins = [p for p in parts if inside(p["x"], p["y"], poly)]
    out = [p for p in parts if p not in ins] if False else [p for p in parts if not inside(p["x"], p["y"], poly)]
    fixed_out = [p for p in out if p.get(a.state_key) == a.fixed_value]
    moved_out = [p for p in out if p.get(a.state_key) != a.fixed_value]
    bbox_in = [p for p in parts if bb[0] <= p["x"] <= bb[2] and bb[1] <= p["y"] <= bb[3]]

    pxs = [p["x"] for p in parts]
    pys = [p["y"] for p in parts]
    pw, ph = max(pxs) - min(pxs), max(pys) - min(pys)
    rw, rh = bb[2] - bb[0], bb[3] - bb[1]

    n = len(parts)
    print(f"region : {rw:.1f} x {rh:.1f} mm (bbox x {bb[0]:.2f}..{bb[2]:.2f} y {bb[1]:.2f}..{bb[3]:.2f}),"
          f" {len(poly)} vertices, aspect {rh / rw:.2f}:1")
    print(f"parts  : {n}, spanning {pw:.1f} x {ph:.1f} mm, aspect {ph / pw:.1f}:1")
    print()
    print(f"  inside the OUTLINE : {len(ins)}/{n}")
    print(f"  inside the BBOX    : {len(bbox_in)}/{n}   <- passes even when the fit is wrong")
    print(f"  outside the outline: {len(out)}   ({len(fixed_out)} ruled-fixed, "
          f"{len(moved_out)} placed by this arrangement)")
    if out:
        oxs = [p["x"] for p in out]
        oys = [p["y"] for p in out]
        print(f"    outside parts sit at x {min(oxs):.1f}..{max(oxs):.1f}, y {min(oys):.1f}..{max(oys):.1f}")
        for p in sorted(moved_out, key=lambda q: -q["y"])[:10]:
            print(f"      {str(p.get('ref')):8} {str(p.get(a.state_key)):8} "
                  f"({p['x']:6.2f},{p['y']:6.2f})")
    print()
    verdict = ("INSIDE the region" if not out else
               "OUTSIDE the region - a bbox check would have called this green"
               if len(bbox_in) == n else "OUTSIDE the region")
    print(f"verdict: {verdict}")
    return 0 if not out else 5          # 5 = findings, matching the repo's exit-code contract


if __name__ == "__main__":
    sys.exit(main())
