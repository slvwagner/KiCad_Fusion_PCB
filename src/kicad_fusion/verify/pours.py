"""Pour preservation: a routing/exchange accept may not delete or reshape pours.

The measured failure this gate encodes (the predecessor project's
handoff-review law, adapted; see ``vendor/PROVENANCE.md``): a bulk routing
or conversion pass kept "passing" checks while silently dropping one pour
entirely (the extended supply) — the boards compared, net for net, but the
zone was gone. Fills legitimately CHANGE with new copper (the refill), so
the gate compares the pours' DESIGN geometry, not their saved islands:

- every zone of the BEFORE board (net, layer span, outline ring) must
  reappear in the AFTER board, unchanged within tolerance;
- a REMOVED pour, or one whose outline moved, is a refusal that names it;
- additions are allowed and reported — new pours are a design decision,
  not a defect;
- rule areas (keepouts) are compared the same way: a dropped keepout is
  the same class of silent loss.

Read-only over parsed trees: the accept site calls this on the two board
files and refuses to accept when the refusals list is not empty.
"""
from pathlib import Path

from shapely.geometry import Polygon

from ..ir import sexpr

TOL = 1e-4


def _zones(tree):
    from .copper import _net_name
    rows = []
    for zone in sexpr.children(tree, 'zone'):
        keep = sexpr.child(zone, 'keepout')
        rule_area = keep is not None
        # the file writes a single-layer zone as (layer "F.Cu") and a
        # multi-layer one as (layers ...); name-valued boards carry the
        # pour's net in `(net "GND")`, code-valued ones in (net_name ...)
        layers = []
        for tag in ('layer', 'layers'):
            node = sexpr.child(zone, tag)
            if node is not None:
                layers.extend(str(t) for t in sexpr.atoms(node))
        net = _net_name(zone)
        rings = []
        for poly in sexpr.children(zone, 'polygon'):
            pts = sexpr.child(poly, 'pts')
            if pts is None:
                continue
            ring = [(float(sexpr.atoms(xy)[0]), float(sexpr.atoms(xy)[1]))
                    for xy in sexpr.children(pts, 'xy')]
            if len(ring) >= 3:
                rings.append(ring)
        rows.append({'net': net, 'layers': layers, 'rings': rings,
                     'rule_area': rule_area})
    return rows


def _identity(zone):
    return (zone['net'], zone['layers'], zone['rule_area'])


def _same_rings(a, b, tolerance=TOL):
    if len(a) != len(b):
        return False
    for ring_a, ring_b in zip(a, b):
        if len(ring_a) != len(ring_b):
            return False
        if Polygon(ring_a).symmetric_difference(Polygon(ring_b)).area > tolerance:
            return False
    return True


def pours_preserved(before_tree, after_tree, tolerance=TOL):
    """Which pours survived an exchange, and what may not be accepted.

    Returns {'preserved': bool, 'lost': [...], 'reshaped': [...],
    'added': [...], 'kept': [...]} — lost/reshaped are refusals at an
    accept site; additions are information.
    """
    if not isinstance(before_tree, (list, tuple)):
        before = _zones(sexpr.parse(Path(before_tree).read_text(encoding='utf-8')))
    else:
        before = _zones(before_tree)
    if not isinstance(after_tree, (list, tuple)):
        after = _zones(sexpr.parse(Path(after_tree).read_text(encoding='utf-8')))
    else:
        after = _zones(after_tree)
    remaining = list(after)
    lost, reshaped, kept = [], [], []
    for zone in before:
        match = None
        for other in remaining:
            if _identity(other) == _identity(zone):
                match = other
                break
        if match is None:
            lost.append(dict(net=zone['net'], layers=list(zone['layers'])))
            continue
        if _same_rings(zone['rings'], match['rings'], tolerance):
            kept.append({'net': zone['net'], 'layers': list(zone['layers'])})
        else:
            reshaped.append({'net': zone['net'], 'layers': list(zone['layers'])})
        remaining.remove(match)
    added = [dict(net=z['net'], layers=list(z['layers'])) for z in remaining]
    return {'schema_version': 1,
            'preserved': not lost and not reshaped,
            'lost': lost, 'reshaped': reshaped, 'added': added, 'kept': kept}


def from_files(before_path, after_path, tolerance=TOL):
    """The gate over two board files or trees (paths or parsed trees,
    read-only)."""
    return pours_preserved(before_path, after_path, tolerance)