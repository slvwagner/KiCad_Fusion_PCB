"""DSN keepouts and rule floors: the board-side constraints Specctra's
export drops, written back into the DSN (and its session) before a routed
run.

Everything here exists because the router, left with the export verbatim,
manufactures copper the board's own DRC refuses -- measured on the working
board's campaign (2026-11-01, numbers in ``docs/findings.md``):

- a structure keepout is the cutout shape only: the router applies its own
  ~0.15 clearance to it and none at all to the ``(boundary)``, so the
  board's edge clearance reaches the router as inflated keepout geometry;
- keepouts bind only in the keepout position, directly before the
  exporter's first one; spliced elsewhere they are dropped, or corrupt the
  parse (a mid-``(layer)`` splice corrupted ``(layer B.Cu)`` while
  Freerouting still ran);
- a keepout written as an inner contour alone fills its whole interior and
  stops the router dead ("the maze search algorithm could not be created");
- the router necks escape wires below the class width it was given
  (measured: 0.1142 and 0.0762 mm against a 0.1524 floor), so the session
  is floored before import; the jar's ``automatic_neckdown`` setting is
  also disabled in :mod:`autoroute.freerouting`'s headless config;
- ground through-hole pads need keepout rings: router copper inside the
  (never exported) pour cuts thermal spokes (measured: two GND pads
  starving, gone with the rings).

The policy is the caller's: the inflate unit count, the ring margin, the
nets that count as ground, the probe switch.  No board name, no rule value,
no netlist lives here; every splice is checked balanced and an unbalanced
DSN raises rather than routes.
"""

import math
import re
from pathlib import Path

from . import AutorouteError
from .text import matching_paren

_KEEPOUT_ROW = re.compile(
    r'\(keepout "" \(polygon signal 0 ((?:\s|-|\.|[0-9])+)\)\)', re.S)
_STRUCTURAL_RULE = re.compile(
    r'\(rule\s*\(width ([0-9.]+)\)\s*\(clearance ([0-9.]+)')
_CLASS_HEAD = re.compile(r'\(class\s+(?:"([^"]+)"|([^\s()]+))')
_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s()]+)')


def structure_clearance(text):
    """The DSN's own structural rule clearance, in DSN units."""
    m = _STRUCTURAL_RULE.search(text)
    if not m:
        raise AutorouteError('the DSN carries no structural '
                             '(rule (width ..) (clearance ..)) to read')
    return float(m.group(2))


def inflate_edge_keepouts(text, units):
    """Grow every structure keepout polygon outward by ``units`` (a true offset).

    Every edge moves out by the full distance, corners stay square (mitre joins), so a
    narrow slot gets the same clearance on its narrow side as on its long side. The
    earlier version scaled each polygon about its centroid by ``(r + units) / r``: a
    10 x 1 mm slot then grew about 0.09 mm on its narrow side where 0.86 mm was asked,
    and concave cutouts were distorted. (Scaling about the origin instead of the
    centroid was an older bug still: it threw the keepouts off the board.) Degenerate
    rows (fewer than three points, no area, under one DSN unit across) are left alone. Returns ``(new_text, count)``.
    """
    from shapely.geometry import Polygon
    inflated = [0]

    def rewrite(match):
        coords = [float(v) for v in match.group(1).split()]
        points = list(zip(coords[0::2], coords[1::2]))
        if units <= 0 or len(points) < 3:
            return match.group(0)
        cx = sum(x for x, _ in points) / len(points)
        cy = sum(y for _, y in points) / len(points)
        if max(math.hypot(x - cx, y - cy) for x, y in points) < 1.0:
            return match.group(0)          # below one DSN unit: noise, not a cutout
        shape = Polygon(points)
        if not shape.is_valid:
            shape = shape.buffer(0)
        if shape.is_empty or shape.area <= 0:
            return match.group(0)
        grown = shape.buffer(units, join_style=2, mitre_limit=10.0)
        if grown.geom_type != 'Polygon':
            raise AutorouteError('a keepout grew into %s; refusing to guess its outline' % grown.geom_type)
        inflated[0] += 1
        ring = list(grown.exterior.coords)[:-1]
        pts = ' '.join('%.1f %.1f' % (x, y) for x, y in ring)
        return '(keepout "" (polygon signal 0  %s))' % pts
    text = _KEEPOUT_ROW.sub(rewrite, text)
    return text, inflated[0]


def outline_band_rows(text, units):
    """The outline band as per-edge quads between the ``(boundary)`` path
    and an inward offset of ``units``; each quad its own keepout row.

    The band is an annulus; merging its quads and writing the union as one
    exterior ring re-fills the whole interior (measured: zero routes).
    Returns ``rows``.
    """
    from shapely.geometry import Polygon
    pts = _boundary_points(text)
    poly = Polygon(pts)
    if pts[0] == pts[-1]:
        pts = pts[:-1]
    rows = []
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        if n < 1.0:
            continue
        for side in ((-dy / n * units, dx / n * units),
                     (dy / n * units, -dx / n * units)):
            q = Polygon([a, b, (b[0] + side[0], b[1] + side[1]),
                         (a[0] + side[0], a[1] + side[1])])
            if poly.contains(q.representative_point()):
                if len(q.exterior.coords) >= 5:
                    flat = ' '.join('%.1f %.1f' % (x, y)
                                    for x, y in q.exterior.coords[:-1])
                    rows.append('(keepout "" (polygon signal 0  %s))' % flat)
                break
    return rows


def ground_pad_rings(board_path, ground_nets, margin_um, profiles,
                     class_of=None):
    """All-layer keepout rings, in DSN units, one per ground through-hole
    pad: land radius + ``margin_um`` (the spoke corridor; the trial used
    the board's own edge rule the router does not carry).

    The boards pads come from the maze model (absolute positions, drilled
    pads only: SMD pads cannot starve a pour's spokes through-via).  The
    rings never edit a rule.  Returns ``rows``.
    """
    from . import maze
    from ..ir.sexpr import parse
    tree = parse(Path(board_path).read_text(encoding='utf-8'))
    model = maze.BoardModel(tree, profiles, class_of=class_of or {})
    rows = []
    for pad in model.pads:
        if pad.net not in ground_nets or pad.drill_r <= 0:
            continue
        steps = 16
        # circumscribed: the polygon's edges touch the circle, so the whole corridor is kept out
        r_um = (max(pad.size_x, pad.size_y) / 2 + margin_um / 1000.0) * 1000 / math.cos(math.pi / steps)
        cy_dsn = -pad.y * 1000            # the exporter mirrors y
        pts = []
        for i in range(steps):
            a = 2 * math.pi * i / steps
            pts += [pad.x * 1000 + r_um * math.cos(a),
                    cy_dsn + r_um * math.sin(a)]
        rows.append('(keepout "" (polygon signal 0  '
                    + ' '.join('%.1f' % c for c in pts) + '))')
    return rows


def assert_balanced(text):
    """A patched DSN must stay paren-balanced; a splice that is not is
    refused here rather than handed to the router (measured: a corrupt
    splice silently dropped the hole keepout and the router crossed the
    hole)."""
    depth = 0
    for ch in text:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth < 0:
                raise AutorouteError('patched DSN: parens close before '
                                     'they open')
    if depth:
        raise AutorouteError('patched DSN: %d unclosed parens' % depth)


def _boundary_points(text):
    """The ``(boundary (path pcb 0 ...))`` vertices of a DSN, in DSN units."""
    ib = text.index('(boundary')
    end = text.find('(placement', ib)
    m = re.search(r'\(path pcb 0\s+((?:\s|-|\.|[0-9])+)\)', text[ib:end if end > 0 else len(text)], re.S)
    if not m:
        raise AutorouteError('the DSN carries no (boundary (path pcb ..))')
    coords = [float(v) for v in m.group(1).split()]
    return list(zip(coords[0::2], coords[1::2]))


#: The probe strip covers this fraction of the boundary's width, centred, over its full height.
PROBE_WIDTH_FRACTION = 0.1


def probe_block(text):
    """A strip keepout inside the DSN's own boundary box (it sat at fixed coordinates before,
    which on another board lands off the board and constrains nothing)."""
    pts = _boundary_points(text)
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    mid, half = (min(xs) + max(xs)) / 2, (max(xs) - min(xs)) * PROBE_WIDTH_FRACTION / 2
    x0, x1, y0, y1 = mid - half, mid + half, min(ys), max(ys)
    return ('(keepout "" (polygon signal 0  %.1f %.1f  %.1f %.1f  %.1f %.1f  %.1f %.1f))'
            % (x0, y0, x1, y0, x1, y1, x0, y1))


def splice_point(text):
    """Where rule-data rows go: before the first all-layer keepout, else the
    first keepout of any layer, else the structure's via line (or None)."""
    return (_KEEPOUT_ROW.search(text) or re.search(r'\(keepout ', text)
            or re.search(r'\(via "', text))


def patch_dsn(dsn_path, board_path, *, inflate_units, ring_margin_um,
              ground_nets, profiles, class_of=None, probe=False):
    """One clean pass of rule-data repair on a freshly exported DSN.

    ``inflate_units`` = the board's edge clearance minus the router's own
    working clearance (trial: 1016 - 152.4 = 864 DSN units, rounded up);
    ``ring_margin_um`` = the spoke corridor beyond a ground pad's land.
    Everything is spliced once, directly before the first exporter keepout
    (the position keepouts bind in).  ``probe=True`` adds a big rectangle
    keepout -- an instrument: a router that obeys it silently is being
    constrained by nothing, and a probe never belongs on a run whose result
    can be accepted.  Returns the report dict.
    """
    text = Path(dsn_path).read_text(encoding='utf-8')
    text, n_inflated = inflate_edge_keepouts(text, inflate_units)
    rings = ground_pad_rings(board_path, ground_nets=ground_nets,
                             margin_um=ring_margin_um, profiles=profiles,
                             class_of=class_of)
    band_rows = outline_band_rows(text, inflate_units)
    if probe:
        rings.append(probe_block(text))
    # The splice point: the exporter's first all-layer keepout; on a board
    # whose export writes only per-layer keepouts (its own rule areas -- a
    # six-layer board, measured), the first keepout of any layer; on one with
    # none, just before the structure's via line.  All three sit in the
    # structure block where keepouts bind.
    first = splice_point(text)
    if first is None:
        raise AutorouteError('the DSN has no structure keepout or via line to splice '
                             'the rule-data rows before')
    insert = '\n    '.join(rings + band_rows) + '\n    '
    text = text[:first.start()] + insert + text[first.start():]
    assert_balanced(text)
    Path(dsn_path).write_text(text, encoding='utf-8')
    return {'inflated': n_inflated, 'gnd_rings': len(rings) - (1 if probe else 0),
            'boundary_rows': len(band_rows), 'probe_block': probe}


def session_width_scale(ses_text, dsn_text):
    """Session units per DSN unit, measured from the data the router
    wrote: the most frequent session wire width against the DSN's class
    rule width.

    Both files declare the *same* ``(resolution um 10)`` line, yet their
    numbers differ by exactly 10x (DSN 152.4 = 0.1524 mm, session 1524) --
    measured 2026-11-01; the headers cannot be trusted to agree on the
    scale, the widths can.  The factor must be a clean power of ten within
    reading tolerance or the raise keeps a mis-scaled floor out.  Returns
    the factor ('session units per DSN unit').
    """
    import collections
    widths = collections.Counter(
        float(m.group(1)) for m in
        re.finditer(r'\(path\s+[^\s()]+\s+([0-9.]+)', ses_text))
    if not widths:
        raise AutorouteError('the session carries no routed wire widths')
    rules = {w for w in _class_widths(dsn_text)[0].values() if w}
    if not rules:
        raise AutorouteError('no (class ...) rules in the DSN; the session '
                             'floor has nothing to enforce')
    # try candidates most-frequent first (a tie is resolved then by the
    # larger width: the narrow necks are the exception, not the norm)
    best = None
    for cand_w, _ in widths.most_common():
        for rule in sorted(rules):
            f = cand_w / rule
            power = round(math.log10(f)) if f > 0 else -99
            if -3 <= power <= 3 and abs(f - 10 ** power) < 0.01:
                best = f
                break
        if best is not None:
            break
    if best is None:
        raise AutorouteError('the session width scale is not a clean '
                             'multiple of the DSN class rules -- refusing '
                             'to floor on a guess')
    return best


def _class_widths(dsn_text):
    """({class: width}, {net: class}) from the DSN's network classes.

    The width is the class's first ``(rule (width N) ...)``; members are
    the quoted and bare names between the class label and its first child
    group, the grammar :func:`autoroute.dsn.split_classes` documents.
    """
    widths, net_class = {}, {}
    at = 0
    while True:
        at = dsn_text.find('(class ', at)
        if at < 0:
            break
        end = matching_paren(dsn_text, at)
        block = dsn_text[at:end]
        name = _CLASS_HEAD.match(block)
        label = name.group(1) or name.group(2) if name else '?'
        wm = re.search(r'\(rule\s*\(width ([0-9.]+)\)', block)
        widths[label] = float(wm.group(1)) if wm else None
        body_at = block.index('(', len('(class '))
        if name:
            head = block[len(name.group(0)):body_at]
            for first, bare in _TOKEN.findall(head):
                net_class[first or bare] = label
        at = end
    return widths, net_class


def floor_session_widths(ses_path, dsn_path, skip=()):
    """Raise every session wire width below its net's class rule to that
    rule, before the session is imported.

    ``skip`` -- nets left as they are: a differential pair is routed at the
    pair width its rules give, which may be below its class's track width,
    and the pass must not rewrite copper it was told to leave alone.

    Widening is the only direction a floor may take -- adding copper; the
    engine's refill and DRC still judge every widened segment (the two
    truths gate), so a floor that creates a clearance problem is measured,
    not hidden.  The floor value is the net's own class rule in DSN units,
    scaled into session units by
    :func:`session_width_scale`.  Returns
    ``{'floored': n, 'floors': {class: value}}``.
    """
    dsn_text = Path(dsn_path).read_text(encoding='utf-8')
    ses_path = Path(ses_path)
    ses_text = ses_path.read_text(encoding='utf-8')
    factor = session_width_scale(ses_text, dsn_text)
    widths, net_class = _class_widths(dsn_text)
    net_width = {}
    for net, cls in net_class.items():
        if cls in widths and widths[cls] is not None:
            net_width[net] = widths[cls] * factor
    if not net_width:
        raise AutorouteError('no class widths resolve any net; the session '
                             'floor has nothing to enforce')
    path_rows = re.compile(r'\(path\s+([^\s()]+)\s+([0-9.]+)([ \n0-9.-]*)\)')

    floored = 0
    skipped = set(skip)

    # The session's wires belong to their (net "name") block, so each block
    # carries its net's floor; process block by block.
    out, at = [], 0
    net_block = re.compile(r'\(net\s+(?:"([^"]+)"|([^\s()]+))')
    blocks = list(net_block.finditer(ses_text))
    for i, start_m in enumerate(blocks):
        end = (blocks[i + 1].start() if i + 1 < len(blocks) else len(ses_text))
        name = start_m.group(1) or start_m.group(2)
        floor = net_width.get(name)
        if floor is None or name in skipped:
            continue
        seg = ses_text[start_m.start():end]

        def floor_one(m, floor=floor):
            nonlocal floored
            w = float(m.group(2))
            if w >= floor:
                return m.group(0)
            floored += 1
            return '(path %s %g%s)' % (m.group(1), floor, m.group(3))

        out.append(ses_text[at:start_m.start()])
        out.append(path_rows.sub(floor_one, seg, count=0))
        at = end
    out.append(ses_text[at:])
    new_text = ''.join(out)
    if floored:
        ses_path.write_text(new_text, encoding='utf-8')
    return {'floored': floored,
            'floors': {net: round(v, 1) for net, v in net_width.items()}}