"""Board-view data: .kicad_pcb -> the geometry blob the review page draws.

The interactive findings page consumes one JSON blob (``DATA``) describing the
board: closed outline polygons (the real substrate, not a bounding rect), per-
face display groups -- true mask apertures, punched drills (vias, THT holes,
NPTH, oval slots), component bodies from their graphics, native silkscreen
graphics and text, references and click targets -- per-layer copper routes,
saved zone pours, and a fidelity record the page shows.

It is produced from the bound board bytes alone: the viewer never opens CAD,
and the page re-hashes every byte before serving it.

Geometry conventions match the viewer contract the review assets follow
(copied by contract, not by code, from the sibling viewer; see
``vendor/PROVENANCE.md``): board-origin millimetres in KiCad's own frame, y
pointing down, so the top face is drawn without any flip and matches the PCB
editor; the viewer mirrors x for the bottom face.  (Until 2026-11-05 the viewer
also flipped y, which drew every board upside down against KiCad -- caught by
comparing a screenshot with ``kicad-cli pcb export svg`` of the same bytes.)
Pad centres are footprint-local, but each pad's stored angle is board-absolute.
Only the centre inherits footprint rotation; native pad bounds are checked in
``tests/test_review_pad_visibility.py`` against the configured KiCad engine.

Fidelity stance, asserted in the ``verification`` record: nothing is
synthesized.  The substrate is the closed Edge.Cuts loop -- an open outline
fails the build loudly rather than becoming an invented rectangle.  Silk is
the native graphics plus native text positions (a browser monospace face is
the disclosed substitute for the engine's stroke glyphs).  Mask apertures are
pad shapes under their declared solder-mask margins.  Pours are exactly the
saved zone fills, never refilled.
"""
import math
from pathlib import Path

from ..ir import board_features
from ..ir.sexpr import parse as sexpr_parse
from ..ir.sexpr import children


def _child(node, tag, default=None):
    cs = children(node, tag)
    return cs[0] if cs else default

#: Every copper layer KiCad allows (F.Cu, In1..In30, B.Cu), top to bottom: a board with
#: more than six layers draws all of them, not only the first four inner ones.
COPPER = ('F.Cu', *('In%d.Cu' % i for i in range(1, 31)), 'B.Cu')
_INNER_COLORS = ('#e0b13c', '#6adecf', '#7fb5ff', '#c084fc', '#f08bb4', '#9ad65b', '#f2a65a', '#5fb3f2')
LAYER_COLORS = {'F.Cu': '#e8503a', 'B.Cu': '#57c96b',
                **{'In%d.Cu' % i: _INNER_COLORS[(i - 1) % len(_INNER_COLORS)] for i in range(1, 31)}}
SILK = '#e8eef2'
# The artwork palette, measured from the sibling release's rendered top face
# (2026-10-31, pixel census: #153b2d 55.9%, #374d44 20.3%, #000 11.5%,
# #b9a56a 5.7%): the substrate IS the green masked board, exposed copper
# (pads, via annuli, mask openings) is gold, bodies are the dark gray-green,
# drills are black.  The pre-upgrade view drew a near-black substrate with
# amber overlay polys and read as an x-ray schematic instead of a board.
SUBSTRATE_GREEN = '#153b2d'
APERTURE_GOLD = '#b9a56a'
BODY_FILLCOLOR = '#374d44'


def _num(node, i, default=0.0):
    try:
        return float(node[i])
    except (IndexError, TypeError, ValueError):
        return default


def _xy(node):
    if node is None:
        return (0.0, 0.0)
    return (_num(node, 1), _num(node, 2))


def _esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def _on_layer(node, name):
    layer = _child(node, 'layer')
    return bool(layer) and name in str(layer[1])


def _rot_pt(pt, deg):
    """KiCad rotation of a file-frame point (trigo.cpp @10.0.6, RotatePoint):
    x' = x*cos + y*sin ; y' = -x*sin + y*cos -- positive angle reads
    counter-clockwise on the y-down board.  The mathematical CCW matrix
    (x*cos - y*sin, x*sin + y*cos) is the INVERSE and mirrored 90/270-degree
    footprints: measured as 'connectors' silk rotated' on the live board."""
    r = math.radians(deg)
    return (pt[0] * math.cos(r) + pt[1] * math.sin(r),
            -pt[0] * math.sin(r) + pt[1] * math.cos(r))


def _board_pt(fx, fy, frot, lx, ly):
    """Footprint-frame point -> board coordinates (+theta file rotation,
    KiCad rotation law -- see _rot_pt)."""
    x, y = _rot_pt((lx, ly), frot)
    return (fx + x, fy + y)


def _circle_pts(x, y, r, step=0.25):
    n = max(16, int(2 * math.pi * max(r, 1e-6) / step))
    return [(x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n))
            for i in range(n)]


def _pad_shapes(pad, w, h):
    """Pad aperture FORMS in pad-local coordinates (centre at origin).

    Round shapes stay round at any zoom -- they are emitted as SVG
    primitives, not point polygons: ('circle', r), ('stadium', w, h, rx)
    (an oval pad or drill IS a stadium -- a rect with rx = min-dim/2 has
    perfect rounded ends), ('rect', w, h, rx).  Trapezoid follows the
    engine's corner rule (delta tapers the extents parallel to the longer
    dimension); custom pads render their declared primitives.  Anything
    unrecognized falls back to ('rect', ...) and is counted for
    disclosure.  The shape token is the pad node's FORTH item: the format is
    (pad NUMBER TYPE SHAPE ...) -- measured on the fixture when every pad
    rendered as rx=0 rect because the shape read picked up 'smd'."""
    shape = pad[3] if len(pad) > 3 else 'rect'
    if shape == 'circle':
        return [('circle', w / 2)]
    if shape == 'oval':
        # (w, h) order preserved: the stadium emit places width w / height h
        # with rx = min(w,h)/2, so a tall oval stays tall.
        return [('stadium', w, h)]
    if shape == 'roundrect':
        # KiCad law (padstack.cpp::RoundRectRadius @10.0.6):
        # radius = min(size.x, size.y) * ratio -- NOT (min/2) * ratio; the
        # halved form under-rounded every roundrect pad 2x and stopped the
        # fully-round case (ratio 0.5 == radius min/2 == a circle) from
        # collapsing, so the BGA's circular lands drew as rounded squares
        # (reviewer-caught 2026-10-31).  Ratio is clipped to [0, 0.5] like
        # SetRoundRectRadiusRatio does.
        ratio = _num(_child(pad, 'roundrect_rratio', [None, 0.25]), 1, 0.25)
        r = min(w, h) * max(0.0, min(0.5, ratio))
        return [('rect', w, h, r)]
    if shape == 'trapezoid':
        delta = _num(_child(pad, 'trapezoid') or [None, 0.0], 1)
        if h >= w:
            return [('poly', [(-w / 2 - delta / 2, -h / 2), (w / 2 + delta / 2, -h / 2),
                              (w / 2 - delta / 2, h / 2), (-w / 2 + delta / 2, h / 2)])]
        return [('poly', [(-w / 2, -h / 2 - delta / 2), (w / 2, -h / 2 + delta / 2),
                          (w / 2, h / 2 - delta / 2), (-w / 2, h / 2 + delta / 2)])]
    if shape == 'custom':
        polys = []
        for prim in children(_child(pad, 'primitives') or [], 'gr_poly'):
            vs = [_xy(v) for v in children(_child(prim, 'pts') or [], 'xy')]
            if len(vs) > 2:
                polys.append(('poly', vs))
        for prim in children(_child(pad, 'primitives') or [], 'gr_rect'):
            (x1, y1), (x2, y2) = _xy(_child(prim, 'start')), _xy(_child(prim, 'end'))
            polys.append(('poly', [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]))
        for prim in children(_child(pad, 'primitives') or [], 'gr_circle'):
            c, e = _xy(_child(prim, 'center')), _xy(_child(prim, 'end'))
            polys.append(('circle', math.hypot(e[0] - c[0], e[1] - c[1]), c[0], c[1]))
        if polys:
            return polys
    return [('rect', w, h, 0.0)]


def _offset_poly(pts, m):
    """Grow a convex polygon by m along edge normals (vertex at bisectors).
    Exact for rects/circles-as-polygons-in-limit; a disclosed approximation
    for the rare concave custom shape."""
    if not m or len(pts) < 3:
        return pts
    n = len(pts)
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        def unit(a, b):
            dx, dy = b[0] - a[0], b[1] - a[1]
            l = math.hypot(dx, dy) or 1.0
            return (dy / l, -dx / l)  # outward normal for kicad's point order
        n0, n1 = unit(p0, p1), unit(p1, p2)
        bx, by = n0[0] + n1[0], n0[1] + n1[1]
        bl = math.hypot(bx, by) or 1.0
        out.append((p1[0] + m * bx / bl, p1[1] + m * by / bl))
    return out


def _place_form(form, pxy, ptheta, margin=0.0):
    """Take an unplaced pad-local form and place it at the pad's board centre,
    grown by margin (mask aperture growth; the mask offset of a rounded shape
    keeps its corner radius).  Returns a placed form; polys land as final
    board points via the test-verified +theta point math."""
    kind = form[0]
    if kind == 'circle':
        if len(form) > 3:                     # custom primitive with own centre
            r, ox, oy = form[1], form[2], form[3]
            dx, dy = _rot_pt((ox, oy), ptheta)
            return ('circle', pxy[0] + dx, pxy[1] + dy, r + margin)
        return ('circle', pxy[0], pxy[1], form[1] + margin)
    if kind == 'stadium':
        return ('stadium', pxy[0], pxy[1], form[1] + 2 * margin, form[2] + 2 * margin, ptheta)
    if kind == 'rect':
        if margin:
            w2, h2 = form[1] + 2 * margin, form[2] + 2 * margin
            rx = min(form[3] + margin, min(w2, h2) / 2)
            return ('rect', pxy[0], pxy[1], w2, h2, rx, ptheta)
        return ('rect', pxy[0], pxy[1], form[1], form[2], form[3], ptheta)
    # poly: the mask margin offsets the local polygon first (round shapes
    # grow by radius; polys offset along their edge normals), then the
    # test-verified +theta placement math.
    pts = _offset_poly(form[1], margin) if margin else form[1]
    return ('poly', [_board_pt(pxy[0], pxy[1], ptheta, px, py) for px, py in pts])


def _shift_form(form, x0, y0):
    """Shift a placed form into board-origin coordinates (positions move;
    widths and radii do not)."""
    if form[0] == 'circle':
        return ('circle', form[1] - x0, form[2] - y0, form[3])
    if form[0] in ('rect', 'stadium'):
        return (form[0], form[1] - x0, form[2] - y0) + form[3:]
    return ('poly', [(p[0] - x0, p[1] - y0) for p in form[1]])


def _pad_corners(fx, fy, fr, px, py, pr, w, h):
    """Rotate the footprint-local centre and board-absolute pad shape separately."""
    cx, cy = _board_pt(fx, fy, fr, px, py)
    corners = []
    for ox, oy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        lx, ly = _rot_pt((ox, oy), pr)
        corners.append((cx + lx, cy + ly))
    return corners


def _arc_chords(a, m, b):
    """3-point arc -> chords of the exact circle through the points."""
    ax, ay = a
    mx, my = m
    bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-9:
        return [m]
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay)
          + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx)
          + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0 = math.atan2(ay - uy, ax - ux)
    a1 = math.atan2(by - uy, bx - ux)
    da = (a1 - a0) % (2 * math.pi)
    if da <= 1e-9:
        da += 2 * math.pi
    n = max(2, int(da / math.radians(8)))
    return [(ux + r * math.cos(a0 + da * i / n), uy + r * math.sin(a0 + da * i / n))
            for i in range(1, n + 1)]


def _edge_primitives(root):
    """Edge.Cuts geometry as ordered point chains (arcs flattened to
    ~8-degree chords)."""
    chains = []
    for n in (children(root, 'gr_line') + children(root, 'fp_line')
              + children(root, 'gr_arc') + children(root, 'fp_arc')
              + children(root, 'gr_circle') + children(root, 'fp_circle')
              + children(root, 'gr_rect') + children(root, 'fp_rect')
              + children(root, 'gr_poly') + children(root, 'fp_poly')):
        if not _on_layer(n, 'Edge.Cuts'):
            continue
        kind = n[0]
        if kind in ('gr_line', 'fp_line'):
            chains.append([_xy(_child(n, 'start')), _xy(_child(n, 'end'))])
        elif kind in ('gr_arc', 'fp_arc'):
            pts = [_xy(p) for p in (_child(n, 'start'), _child(n, 'mid'), _child(n, 'end')) if p is not None]
            if len(pts) == 3:
                chains.append([pts[0]] + _arc_chords(*pts))
            else:
                chains.append([pts[0], pts[-1]])
        elif kind in ('gr_circle', 'fp_circle'):
            c, e = _xy(_child(n, 'center')), _xy(_child(n, 'end'))
            r = math.hypot(e[0] - c[0], e[1] - c[1])
            chains.append(_circle_pts(c[0], c[1], r, step=0.5) + [_circle_pts(c[0], c[1], r, step=0.5)[0]])
        elif kind in ('gr_rect', 'fp_rect'):
            (x1, y1), (x2, y2) = _xy(_child(n, 'start')), _xy(_child(n, 'end'))
            chains.append([(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)])
        else:
            vs = [_xy(v) for v in children(_child(n, 'pts') or [], 'xy')]
            if len(vs) > 2:
                chains.append(vs + [vs[0]])
    return chains


def _chain_into(loop, chain, tol):
    if math.hypot(chain[0][0] - loop[-1][0], chain[0][1] - loop[-1][1]) <= tol:
        return loop + chain[1:]
    if math.hypot(chain[-1][0] - loop[-1][0], chain[-1][1] - loop[-1][1]) <= tol:
        return loop + list(reversed(chain))[1:]
    return None


def _close_loops(chains, tol=1e-3):
    """Chain pieces into closed loops.  Open chains are returned separately:
    the caller refuses the build -- the substrate is the real profile or
    nothing (a rectangle invented from bounds hid cutouts, measured 2026-10-
    31 against the sibling renderer's disclosure)."""
    loops, pending = [], list(chains)
    while pending:
        loop = pending.pop(0)
        grew = True
        while grew:
            grew = False
            for chain in list(pending):
                joined = _chain_into(loop, chain, tol)
                if joined is not None:
                    loop = joined
                    pending.remove(chain)
                    grew = True
        if math.hypot(loop[0][0] - loop[-1][0], loop[0][1] - loop[-1][1]) <= tol:
            loops.append(loop)
        else:
            loops.append(loop)  # still reported: caller checks closure below
    open_count = sum(1 for loop in loops
                     if math.hypot(loop[0][0] - loop[-1][0], loop[0][1] - loop[-1][1]) > tol)
    return loops, open_count


def _stroke_width(node, default=0.15):
    st = _child(node, 'stroke')
    w = _num(_child(st, 'width') or [None, default], 1, default)
    return w if w else default


# Packages whose body the documentation layer (F.Fab/B.Fab) does not carry may name, in
# the project's review policy, the layer whose closed drawing is their reviewed body size
# (``page.body_layer_fallback``: {package: "silk" | "document"}); nothing is assumed here.
# A closed silk loop or document drawing is used only for a package named there, never
# arbitrary silkscreen (sibling doctrine: do not read pin markers as a body size).
_BODY_MIN_CIRCLE_AREA = 0.785    # mm^2 (pi*r^2, r >= 0.5): smaller circles are pin markers


def _closed_body_shapes(fp, want):
    """Body candidates from the footprint's own graphics on layer ``want``.

    fp_line pieces are chained and closed (a managed body may repeat an
    edge after review; duplicates must not dissolve the polygon), fp_rect /
    fp_poly outlines join as-is, and fab circles big enough to be a body
    become circle-chained polygons -- smaller ones are pin markers, not
    protrusions.  Returns (polygons, disclosed_open_loops)."""
    segs = []
    for n in children(fp, 'fp_line'):
        if _on_layer(n, want):
            segs.append([(_xy(_child(n, 'start'))), (_xy(_child(n, 'end')))])
    closed, open_loops = [], 0
    if segs:
        loops, _ = _close_loops([[s[0], s[1]] for s in segs], tol=1e-3)
        for loop in loops:
            if math.hypot(loop[0][0] - loop[-1][0], loop[0][1] - loop[-1][1]) <= 1e-3:
                if len(loop) > 3:
                    closed.append(loop)
            else:
                open_loops += 1
    for n in children(fp, 'fp_rect'):
        if _on_layer(n, want):
            (x1, y1), (x2, y2) = _xy(_child(n, 'start')), _xy(_child(n, 'end'))
            closed.append([(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)])
    for n in children(fp, 'fp_poly'):
        if _on_layer(n, want):
            vs = [_xy(v) for v in children(_child(n, 'pts') or [], 'xy')]
            if len(vs) > 2:
                closed.append(vs + [vs[0]])
    for n in children(fp, 'fp_circle'):
        if _on_layer(n, want):
            c, e = _xy(_child(n, 'center')), _xy(_child(n, 'end'))
            r = math.hypot(e[0] - c[0], e[1] - c[1])
            if r and math.pi * r * r >= _BODY_MIN_CIRCLE_AREA:
                pts = _circle_pts(c[0], c[1], r, step=.25)
                closed.append(pts + [pts[0]])
    return closed, open_loops


def _fp_body(fp, fx, fy, frot, face, pkg, fallback=None):
    """Component body polygons in board coordinates, from the footprint's
    own Fab graphics; the reviewed silk/document proxies only for the named
    packages.  Returns (body_loops, open_loops_disclosed)."""
    fab = 'F.Fab' if face == 'top' else 'B.Fab'
    short = pkg.split(':', 1)[-1] if ':' in pkg else pkg
    wants = [fab]
    extra = (fallback or {}).get(short)
    if extra == 'silk':
        wants.append('F.SilkS' if face == 'top' else 'B.SilkS')
    elif extra == 'document':
        wants.append('Dwgs.User')
    elif extra is not None:
        raise ValueError('body_layer_fallback for %s must be "silk" or "document", not %r' % (short, extra))
    opened_total = 0
    for want in wants:
        loops, opened = _closed_body_shapes(fp, want)
        opened_total += opened
        placed = [[_board_pt(fx, fy, frot, *p) for p in loop] for loop in loops]
        if placed:
            return placed, 0
    return [], opened_total


def _fp_silk(fp, fx, fy, frot, face):
    """Footprint silkscreen graphics + visible text, in board coordinates.

    Returns draw items: {'kind': 'line'|'poly'|'circle'|'rect'|'text', 'pts':
    [board points], 'width', 'text', 'pos', 'size', 'rot'}."""
    items = []
    want = 'F.SilkS' if face == 'top' else 'B.SilkS'
    for n in (children(fp, 'fp_line') + children(fp, 'fp_arc') + children(fp, 'fp_circle')
              + children(fp, 'fp_rect') + children(fp, 'fp_poly')):
        layer = _child(n, 'layer')
        if not layer or str(layer[1]) != want:
            continue
        kind = n[0][3:]  # line/arc/circle/rect/poly
        w = _stroke_width(n)
        if kind == 'line':
            pts = [_board_pt(fx, fy, frot, *_xy(p)) for p in (_child(n, 'start'), _child(n, 'end'))]
            items.append({'kind': 'line', 'pts': pts, 'width': w, 'text': None,
                          'pos': pts[0], 'size': 0, 'rot': 0})
        elif kind == 'arc':
            pts = [_xy(p) for p in (_child(n, 'start'), _child(n, 'mid'), _child(n, 'end')) if p is not None]
            board = [_board_pt(fx, fy, frot, *p) for p in pts]
            chain = [board[0]] + _arc_chords(*board) if len(board) == 3 else board
            items.append({'kind': 'line', 'pts': chain, 'width': w, 'text': None,
                          'pos': chain[0], 'size': 0, 'rot': 0})
        elif kind == 'circle':
            c, e = _xy(_child(n, 'center')), _xy(_child(n, 'end'))
            r = math.hypot(e[0] - c[0], e[1] - c[1])
            cb = _board_pt(fx, fy, frot, *c)
            items.append({'kind': 'circle', 'pts': [], 'width': w, 'text': None,
                          'pos': cb, 'size': r, 'rot': 0})
        elif kind == 'rect':
            (x1, y1), (x2, y2) = _xy(_child(n, 'start')), _xy(_child(n, 'end'))
            pts = [_board_pt(fx, fy, frot, x1, y1), _board_pt(fx, fy, frot, x2, y1),
                   _board_pt(fx, fy, frot, x2, y2), _board_pt(fx, fy, frot, x1, y2)]
            items.append({'kind': 'poly', 'pts': pts, 'width': w, 'text': None,
                          'pos': pts[0], 'size': 0, 'rot': 0})
        else:
            vs = [_board_pt(fx, fy, frot, *_xy(v)) for v in children(_child(n, 'pts') or [], 'xy')]
            if len(vs) > 2:
                items.append({'kind': 'poly', 'pts': vs, 'width': w, 'text': None,
                              'pos': vs[0], 'size': 0, 'rot': 0})
    for t in children(fp, 'fp_text') + children(fp, 'property'):
        if len(t) < 3 or t[2] in (None, ''):
            continue
        layer = _child(t, 'layer')
        if not layer:
            continue
        if not str(layer[1]).endswith('F.SilkS' if face == 'top' else 'B.SilkS'):
            continue
        if _child(t, 'hide') is not None:
            continue
        tat = _child(t, 'at', [None, 0, 0, 0])
        pos = _board_pt(fx, fy, frot, _num(tat, 1), _num(tat, 2))
        size = _child(t, 'size') or _child(_child(t, 'effects') or [], 'size') or [None, 1.0]
        items.append({'kind': 'text', 'pts': [], 'width': 0.1, 'text': str(t[2]),
                      'pos': pos, 'size': _num(size, 1, 1.0) or 1.0, 'rot': _num(tat, 3)})
    return items


def _shape_svg(form, cls='', style=''):
    """A placed pad form -> SVG element.  Circle/stadium/rect shapes carry a
    position + width/height + rx and (when rotated) a transform -- true
    primitives, so round pads stay round at any zoom.  Polygons carry final
    board points.  Rotation sign: a KiCad angle of +deg reads counter-clockwise
    on the y-down board, which is SVG rotate(-deg) in the unflipped projection
    -- the test-verified point-math convention."""
    kind = form[0]
    a = ((' class="%s"' % cls) if cls else '') + (style or '')
    if kind == 'circle':
        return '<circle%s cx="%.3f" cy="%.3f" r="%.3f"/>' % (a, form[1], form[2], form[3])
    if kind == 'rect':
        cx, cy, w, h, rx, deg = form[1:]
        if rx >= min(w, h) / 2 - 1e-9:      # fully rounded -> true circle
            # the BGA case: every grown-round aperture must read round in the
            # browser census, not as a rounded square with flat sides
            if abs(w - h) < 1e-9:
                return '<circle%s cx="%.3f" cy="%.3f" r="%.3f"/>' % (a, cx, cy, w / 2)
            rx = min(w, h) / 2                  # degenerated to a stadium
        rot = ' transform="rotate(%.2f %.3f %.3f)"' % (-deg, cx, cy) if deg else ''
        return '<rect%s x="%.3f" y="%.3f" width="%.3f" height="%.3f" rx="%.3f"%s/>' \
            % (a, cx - w / 2, cy - h / 2, w, h, rx, rot)
    if kind == 'stadium':
        cx, cy, w, h, deg = form[1:]
        rx = min(w, h) / 2
        if rx >= max(w, h) / 2 - 1e-9:      # the stadium degenerates to a circle
            return '<circle%s cx="%.3f" cy="%.3f" r="%.3f"/>' % (a, cx, cy, max(w, h) / 2)
        rot = ' transform="rotate(%.2f %.3f %.3f)"' % (-deg, cx, cy) if deg else ''
        return '<rect%s x="%.3f" y="%.3f" width="%.3f" height="%.3f" rx="%.3f"%s/>' \
            % (a, cx - w / 2, cy - h / 2, w, h, rx, rot)
    # Forms arrive already shifted into the view frame (_shift_form); the
    # earlier ``shift(p)`` here named nothing and raised on any polygon pad.
    return '<polygon%s points="%s"/>' % (a, ' '.join('%.3f,%.3f' % p for p in form[1]))


# Graphics drawn on a copper or mask layer are part of the board as much as a
# pad is: a fiducial is often nothing but a copper circle inside a mask circle,
# with no pad at all (measured: six such footprints were selectable in this
# view and invisible in it, on both sides, while the 3D view showed them).
FACE_LAYERS = {'top': ('F.Cu', 'F.Mask'), 'bottom': ('B.Cu', 'B.Mask')}


def _graphic_faces(graphic, index):
    """The faces a graphic is on for copper (index 0) or mask (index 1)."""
    wild = ('*.Cu', '*.Mask')[index]
    return tuple(face for face in ('top', 'bottom')
                 if FACE_LAYERS[face][index] in graphic['layers'] or wild in graphic['layers'])


def _shift_graphic(graphic, x0, y0):
    out = dict(graphic)
    if 'center' in graphic:
        out['center'] = (graphic['center'][0] - x0, graphic['center'][1] - y0)
    if 'points' in graphic:
        out['points'] = [(p[0] - x0, p[1] - y0) for p in graphic['points']]
    return out


def _graphic_svg(graphic, color):
    """A placed graphic as the engine draws it: its own stroke width and fill."""
    kind, width = graphic['kind'], graphic['width']
    if kind == 'circle':
        cx, cy = graphic['center']
        if graphic['fill']:
            return '<circle cx="%.3f" cy="%.3f" r="%.3f" style="fill:%s;stroke:none"/>' \
                % (cx, cy, graphic['radius'] + width / 2, color)
        return '<circle cx="%.3f" cy="%.3f" r="%.3f" style="fill:none;stroke:%s;stroke-width:%.3f"/>' \
            % (cx, cy, graphic['radius'], color, width)
    points = graphic['points']
    if kind in ('line', 'arc'):
        chain = [points[0]] + _arc_chords(*points) if kind == 'arc' and len(points) == 3 else points
        return ('<path d="M%s" style="fill:none;stroke:%s;stroke-width:%.3f;stroke-linecap:round;'
                'stroke-linejoin:round"/>' % ('L'.join('%.3f %.3f' % p for p in chain), color, width))
    return ('<polygon points="%s" style="fill:%s;stroke:%s;stroke-width:%.3f;stroke-linejoin:round"/>'
            % (' '.join('%.3f,%.3f' % p for p in points), color if graphic['fill'] else 'none',
               color, width))


def _graphic_ring_svg(graphic, attrs=''):
    """The outer edge of a graphic as a plain outline element (selection, mask edge)."""
    if graphic['kind'] == 'circle':
        cx, cy = graphic['center']
        return '<circle%s cx="%.3f" cy="%.3f" r="%.3f"/>' \
            % (attrs, cx, cy, graphic['radius'] + graphic['width'] / 2)
    x0, y0, x1, y1 = board_features.extent(graphic)
    return '<rect%s x="%.3f" y="%.3f" width="%.3f" height="%.3f"/>' \
        % (attrs, x0, y0, max(x1 - x0, .05), max(y1 - y0, .05))


FACE_NAMES = {'F.Cu': 'Top', 'B.Cu': 'Bottom'}


def layer_user_names(root):
    """``{canonical: user name}`` from the board's ``(layers ...)`` block.

    The user name is a display label, the canonical name is the identity
    (skills/kicad-pcb/references/layer-names-and-identity.md).
    """
    names = {}
    for block in children(root, 'layers'):
        for entry in block[1:]:
            if isinstance(entry, list) and len(entry) >= 4 and isinstance(entry[1], str) \
                    and isinstance(entry[3], str) and entry[3] != entry[1]:
                names[entry[1]] = entry[3]
    return names


def layer_label(layer, user_names=None):
    """A copper layer as the reader sees it: ``Top (F.Cu)``, ``Bottom (B.Cu)``.

    Outer layers are always named by board face; an inner layer shows the
    board's own user name when it has one.  The canonical name stays in
    brackets so the label remains traceable to the file.
    """
    face = FACE_NAMES.get(layer)
    if face:
        return '%s (%s)' % (face, layer)
    user = (user_names or {}).get(layer)
    return '%s (%s)' % (user, layer) if user else layer


def pad_marks(board, wanted, origin):
    """Real land shapes of named pads, in the 2D view's frame.

    ``wanted`` is a set of ``(reference, pad_number)``; ``origin`` is the
    blob's ``origin``.  Returns ``{(ref, pad): {'center': [x, y], 'svg': str,
    'faces': [...]}}`` for every pad found -- the same placement math the
    view draws its lands with, so a mark sits exactly on the drawn pad.
    """
    root = sexpr_parse(Path(board).read_text(encoding='utf-8')) \
        if isinstance(board, (str, Path)) else board
    x0, y0 = origin
    marks = {}
    for fp in children(root, 'footprint'):
        ref = next((str(p[2]) for p in children(fp, 'property')
                    if len(p) > 2 and str(p[1]) in ('Reference', 'reference')), None)
        at = _child(fp, 'at')
        fx, fy, frot = _num(at, 1), _num(at, 2), _num(at, 3)
        for pad in children(fp, 'pad'):
            key = (ref, str(pad[1]) if len(pad) > 1 else '')
            if key not in wanted:
                continue
            pat = _child(pad, 'at', [None, 0, 0, 0])
            size = _child(pad, 'size', [None, .6, .6])
            w, h = _num(size, 1, .6) or .6, _num(size, 2, .6) or .6
            pxy = _board_pt(fx, fy, frot, _num(pat, 1), _num(pat, 2))
            layers = [str(x) for x in (_child(pad, 'layers') or [None])[1:]]
            faces = [f for f, cu in (('top', 'F.Cu'), ('bottom', 'B.Cu'))
                     if cu in layers or '*.Cu' in layers]
            svg = ''.join(_shape_svg(_shift_form(_place_form(form, pxy, _num(pat, 3) + frot), x0, y0))
                          for form in _pad_shapes(pad, w, h))
            marks[key] = {'center': [round(pxy[0] - x0, 4), round(pxy[1] - y0, 4)],
                          'svg': svg, 'faces': faces}
    return marks


def keepout_view_rows(root, origin):
    """Rule-area boundaries and restrictions, never copper or saved fill islands."""
    from html import escape
    stack = [str(n[1]) for n in (_child(root, 'layers') or [])[1:]
             if isinstance(n, list) and len(n) > 1 and str(n[1]) in COPPER]
    areas = [(z, None) for z in children(root, 'zone')]
    areas += [(z, fp) for fp in board_features.footprints(root) for z in children(fp['node'], 'zone')]
    rows = []
    for zone, fp in areas:
        rules = _child(zone, 'keepout')
        if rules is None:
            continue
        layer = _child(zone, 'layer') or _child(zone, 'layers') or [None]
        layers = [str(v) for v in layer[1:]]
        layers = [l for l in stack if l in layers or '*.Cu' in layers or ('F&B.Cu' in layers and l in ('F.Cu','B.Cu'))]
        d = ''
        for poly in children(zone, 'polygon'):
            # A zone's outline is in BOARD coordinates even inside a footprint (unlike its pads
            # and graphics): no footprint offset or rotation. Adding them drew every footprint
            # rule area at twice its footprint's position (docs/findings.md, footprint-private
            # keepouts; autoroute/maze.py reads them the same way).
            pts = [_xy(v) for v in children(_child(poly, 'pts') or [], 'xy')]
            pts = [(x-origin[0], y-origin[1]) for x,y in pts]
            if len(pts) >= 3:
                d += 'M' + 'L'.join('%.3f %.3f' % pt for pt in pts) + 'Z'
        if not d:
            continue
        restrictions = {str(n[0]): str(n[1]) for n in rules[1:] if isinstance(n,list) and len(n)>1}
        description = 'Keepout area: ' + ', '.join(k + ': ' + v.replace('_', ' ') for k,v in restrictions.items())
        rows.append(dict(id='keepout-%d' % len(rows), layers=layers, restrictions=restrictions,
                         reference=fp['reference'] if fp else None,
                         svg='<path d="%s" fill="none" stroke="#d68bd6" stroke-width=".15" stroke-dasharray=".6 .4"><title>%s</title></path>' % (d,escape(description))))
    return rows


def board_view_blob(board, *, body_projections=None, body_layer_fallback=None):
    """Parsed board tree (or path to .kicad_pcb) -> ready-to-embed DATA dict."""
    root = sexpr_parse(Path(board).read_text(encoding='utf-8')) \
        if isinstance(board, (str, Path)) else board
    chains = _edge_primitives(root)
    loops, open_count = _close_loops(chains)
    if open_count:
        raise ValueError('Edge.Cuts outline does not close (%d open chain(s)); '
                         'the 2D view refuses to invent a rectangle' % open_count)
    loops = [loop for loop in loops if len(loop) > 3]
    parts = []
    pad_count = via_holes = slot_count = approximation_notes = 0
    body_open_count = 0
    body_projections = body_projections or {}

    for fp in children(root, 'footprint'):
        layer = _child(fp, 'layer')
        face = 'bottom' if layer and 'B.Cu' in layer[1] else 'top'
        at = _child(fp, 'at')
        fx, fy, frot = _num(at, 1), _num(at, 2), _num(at, 3)
        ref, val, mpn, kind = '?', '', '', ''
        for prop in children(fp, 'property'):
            if len(prop) < 3 or prop[2] in (None, ''):
                continue
            key, v = str(prop[1]), str(prop[2])
            if key in ('reference', 'Reference'):
                ref = v
            elif key in ('value', 'Value'):
                val = v
            elif key in ('MPN', 'mpn', 'Manufacturer Part Number'):
                mpn = v
        attr = _child(fp, 'attr')
        dnp = False
        if attr is not None:
            kinds = [str(a) for a in attr[1:] if isinstance(a, str)]
            kind = 'THT' if any('th' in k for k in kinds) else 'SMD'
            dnp = _child(attr, 'dnp') is not None and \
                str(_child(attr, 'dnp')[1]) != 'no'
        pkg = str(fp[1]).split(':', 1)[1] if len(fp) > 1 and ':' in str(fp[1]) else str(fp[1]) if len(fp) > 1 else ''

        corners, holes, slots, land, masks, body = [], [], [], [], [], []
        silk = _fp_silk(fp, fx, fy, frot, face)
        drawn = board_features.graphics({'node': fp, 'x': fx, 'y': fy, 'rotation': frot})
        copper_graphics = [(g, f) for g in drawn for f in _graphic_faces(g, 0)]
        mask_graphics = [(g, f) for g in drawn for f in _graphic_faces(g, 1)]
        outline_circles = [g for g in drawn if g['kind'] == 'circle'
                           and board_features.OUTLINE_LAYER in g['layers']]
        for pad in children(fp, 'pad'):
            pat = _child(pad, 'at', [None, 0, 0, 0])
            size = _child(pad, 'size', [None, .6, .6])
            w = _num(size, 1, .6) or .6
            h = _num(size, 2, .6) or .6
            protp = _num(pat, 3)
            pl = [str(x) for x in (_child(pad, 'layers') or [None])[1:]]
            faces = tuple(f for f, want in (('top', 'F.Cu'), ('bottom', 'B.Cu'))
                          if want in pl or '*.Cu' in pl)
            mask_faces = tuple(f for f, want in (('top', 'F.Mask'), ('bottom', 'B.Mask'))
                               if want in pl or '*.Mask' in pl)
            pad_count += 1
            shape = pad[3] if len(pad) > 3 else 'rect'
            if shape not in ('rect', 'roundrect', 'circle', 'oval'):
                approximation_notes += 1
            margin = _num(_child(pad, 'solder_mask_margin'), 1)
            pxy = _board_pt(fx, fy, frot, _num(pat, 1), _num(pat, 2))
            # KiCad stores pad orientation in the board frame, unlike its
            # footprint-local (x, y). Adding frot here rotates the pad twice.
            ptheta = protp
            for form in _pad_shapes(pad, w, h):
                placed = _place_form(form, pxy, ptheta)
                apertured = _place_form(form, pxy, ptheta,
                                        margin) if margin else placed
                for f in faces:
                    land.append((placed, f))
                for f in mask_faces:
                    masks.append((apertured, f))
                corners += _pad_corners(fx, fy, frot, _num(pat, 1), _num(pat, 2), protp, w, h)
            drill = _child(pad, 'drill')
            if drill is not None:
                if str(drill[1]) == 'oval':
                    dw = _num(drill, 2, 0.0)
                    dh = _num(drill, 3) if _num(drill, 3) else _num(drill, 2)
                    if dw and dh:
                        slot_count += 1
                        slot_form = ('stadium', pxy[0], pxy[1], dw, dh, ptheta)
                        for f in ('top', 'bottom'):
                            slots.append((slot_form, f))
                else:
                    r = _num(drill, 1) / 2
                    if r:
                        for f in ('top', 'bottom'):
                            holes.append((pxy[0], pxy[1], r, f))
        body, body_open = _fp_body(fp, fx, fy, frot, face, pkg, body_layer_fallback)
        body_open_count += body_open
        # A footprint without a pad is as large as what it draws on the board:
        # its copper, else its mask opening, else its cut-out.  Only when it
        # draws none of these is the one-millimetre square around its anchor
        # left as the click target.
        extent_graphics = []
        if not corners:
            extent_graphics = ([g for g, f in copper_graphics if f == face]
                               or [g for g, _f in copper_graphics]
                               or [g for g, f in mask_graphics if f == face]
                               or [g for g, _f in mask_graphics]
                               or outline_circles)
            for g in extent_graphics:
                gx0, gy0, gx1, gy1 = board_features.extent(g)
                corners += [(gx0, gy0), (gx1, gy0), (gx1, gy1), (gx0, gy1)]
        if not corners:
            corners = [(fx - .5, fy - .5), (fx + .5, fy - .5), (fx + .5, fy + .5), (fx - .5, fy + .5)]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        selection_outline=body or body_projections.get(ref,[])
        if any(len(ring)<3 for ring in selection_outline):raise ValueError('Component selection ring needs at least three points: '+ref)
        selection_source='footprint_body' if body else 'step_body_projection' if selection_outline else 'graphic_bounds' if extent_graphics else 'pad_bounds'
        selection_points=[p for polygon in selection_outline for p in polygon] or corners
        if any(len(p)!=2 or not all(math.isfinite(v) for v in p) for p in selection_points):
            raise ValueError('Invalid component selection outline: '+ref)
        parts.append({'reference': ref, 'side': face, 'value': val, 'package': pkg,
                      'type': kind or None, 'mpn': mpn or None,
                      'population': 'DNP' if dnp else 'Yes',
                      'bounds': [min(xs), min(ys), max(xs), max(ys)],
                      'selection_outline': selection_outline, 'selection_source':selection_source,
                      'selection_bounds':[min(p[0] for p in selection_points),min(p[1] for p in selection_points),max(p[0] for p in selection_points),max(p[1] for p in selection_points)],
                      'markers': [], 'corners': corners, 'holes': holes, 'slots': slots,
                      'lands': land, 'masks': masks, 'body': body, 'silk': silk,
                      'copper_graphics': copper_graphics, 'mask_graphics': mask_graphics,
                      'extent_graphics': extent_graphics})

    if not loops and not parts:
        raise ValueError('Board has neither an outline nor components to display')
    all_pts = ([p for loop in loops for p in loop]
               or [(p['bounds'][0], p['bounds'][1]) for p in parts])
    all_pts += [p for c in parts for poly in c['selection_outline'] for p in poly]
    x0 = min([p[0] for p in all_pts] + [p['bounds'][0] for p in parts])
    y0 = min([p[1] for p in all_pts] + [p['bounds'][1] for p in parts])
    x1 = max([p[0] for p in all_pts] + [p['bounds'][2] for p in parts])
    y1 = max([p[1] for p in all_pts] + [p['bounds'][3] for p in parts])
    width, height = x1 - x0, y1 - y0

    def sh(p):
        return (p[0] - x0, p[1] - y0)

    for c in parts:
        c['bounds'] = [c['bounds'][0] - x0, c['bounds'][1] - y0,
                       c['bounds'][2] - x0, c['bounds'][3] - y0]
        c['corners'] = [sh(p) for p in c['corners']]
        c['holes'] = [(x - x0, y - y0, r, f) for (x, y, r, f) in c['holes']]
        c['slots'] = [(_shift_form(form, x0, y0), f) for form, f in c['slots']]
        c['lands'] = [(_shift_form(form, x0, y0), f) for form, f in c['lands']]
        c['masks'] = [(_shift_form(form, x0, y0), f) for form, f in c['masks']]
        c['body'] = [[sh(p) for p in poly] for poly in c['body']]
        c['selection_outline']=[[sh(p) for p in poly] for poly in c['selection_outline']]
        b=c['selection_bounds'];c['selection_bounds']=[b[0]-x0,b[1]-y0,b[2]-x0,b[3]-y0]
        c['copper_graphics'] = [(_shift_graphic(g, x0, y0), f) for g, f in c['copper_graphics']]
        c['mask_graphics'] = [(_shift_graphic(g, x0, y0), f) for g, f in c['mask_graphics']]
        extent_graphics = [_shift_graphic(g, x0, y0) for g in c.pop('extent_graphics')]
        if c['selection_outline']:
            c['selection_svg']=''.join('<polygon points="%s"/>'% ' '.join('%.3f,%.3f'%p for p in poly) for poly in c['selection_outline'])
        elif extent_graphics:
            # The selection ring of a pad-less footprint follows what it draws.
            c['selection_svg']=''.join(_graphic_ring_svg(g) for g in extent_graphics)
        else:
            b=c['selection_bounds'];c['selection_svg']='<rect x="%.3f" y="%.3f" width="%.3f" height="%.3f"/>'%(b[0],b[1],max(b[2]-b[0],.4),max(b[3]-b[1],.4))
        c['silk'] = [dict(it, pts=[sh(p) for p in it['pts']], pos=sh(it['pos']))
                     for it in c['silk']]

    by_layer = {}
    for seg in children(root, 'segment'):
        layer_node = _child(seg, 'layer', [None, 'F.Cu'])
        layer = layer_node[1] if layer_node else 'F.Cu'
        w = _num(_child(seg, 'width', [None, .15]), 1)
        a, b = sh(_xy(_child(seg, 'start'))), sh(_xy(_child(seg, 'end')))
        by_layer.setdefault(layer, {}).setdefault(round(w, 3), []).append((a, b))

    # Via copper pads stay visible inside their copper layer's route group
    # (the pre-upgrade behaviour); the drill hole is punched separately in
    # each face's holes group.
    vias_by_layer = {}
    vias_drill = []
    for via in children(root, 'via'):
        x, y = sh(_xy(_child(via, 'at')))
        size = _num(_child(via, 'size', [None, .5]), 1, .5)
        vl = [str(v) for v in (_child(via, 'layers', [None]) or [None])[1:]]
        dr = _num(_child(via, 'drill'), 1) or size * 0.6
        if not dr:
            continue
        via_holes += 1
        for want in ('F.Cu', 'B.Cu'):
            if want in vl or '*.Cu' in ' '.join(vl):
                vias_by_layer.setdefault(want, []).append((x, y, size / 2))
        vias_drill.append((x, y, dr / 2, size / 2,
                           tuple(f for f, want in (('top', 'F.Cu'), ('bottom', 'B.Cu'))
                                 if want in vl or '*.Cu' in ' '.join(vl))))
    user_names = layer_user_names(root)
    routes = []
    for layer in [l for l in COPPER if l in by_layer or l in vias_by_layer]:
        color = LAYER_COLORS.get(layer, '#9aaaba')
        chunks = []
        for w, segs_w in sorted(by_layer.get(layer, {}).items()):
            d = ' '.join('M%.3f %.3fL%.3f %.3f' % (a[0], a[1], b[0], b[1]) for a, b in segs_w)
            chunks.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.3f" stroke-linecap="round"/>'
                          % (d, color, w))
        for x, y, r in vias_by_layer.get(layer, []):
            chunks.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="%s"/>' % (x, y, r, color))
        routes.append({'id': 'copper-' + layer, 'layer': layer,
                       'label': layer_label(layer, user_names),
                       'svg': ''.join(chunks)})

    pours = []
    pour_area = {}
    for i, zone in enumerate(children(root, 'zone')):
        if _child(zone, 'keepout') is not None:
            continue
        net_child = _child(zone, 'net_name') or _child(zone, 'net')
        net = net_child[1] if net_child else '?'
        layer_node = _child(zone, 'layer') or _child(zone, 'layers')
        layer = layer_node[1] if layer_node else 'F.Cu'
        d = ''
        n_polys = 0
        for poly in children(zone, 'filled_polygon') or [p for p in [_child(zone, 'polygon')] if p]:
            if _child(poly, 'layer') and _child(poly, 'layer')[1] != layer:
                continue
            verts = [sh(_xy(v)) for v in children(_child(poly, 'pts') or [], 'xy')]
            if len(verts) < 3:
                continue
            d += 'M' + 'L'.join('%.3f %.3f' % v for v in verts) + 'Z'
            n_polys += 1
            area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(verts, verts[1:] + verts[:1])) / 2
            pour_area[net] = pour_area.get(net, 0.0) + abs(area)
        if not d:
            continue
        # a pour is copper on its layer and is drawn in that layer's copper colour, like the
        # tracks and pads beside it (owner, 2026-11-28); no colour is chosen per net
        color = LAYER_COLORS.get(layer, '#9aaaba')
        pours.append({'id': 'pour-%d' % i, 'net': net, 'layer': layer,
                      'label': layer_label(layer, user_names),
                      'color': color,
                      'svg': '<path d="%s" fill="%s" fill-rule="evenodd"/>' % (d, color),
                      'shapes': n_polys})

    # Hole-like features that are not drills: circles on the outline layer,
    # inside a footprint or on the board.  They are routed with the outline and
    # appear in no drill file, so they get a layer entry and a look of their own.
    cutouts = [{'x': f['at_mm'][0] - x0, 'y': f['at_mm'][1] - y0, 'diameter_mm': f['diameter_mm'],
                'reference': f['owner']['reference'] if f['owner'] else None}
               for f in board_features.holes(root) if f['kind'] == 'outline_cutout']
    pad_drills = sum(len(c['holes']) for c in parts) // 2
    loose = [_shift_graphic(g, x0, y0) for g in board_features.board_graphics(root)]
    board_copper = [(g, f) for g in loose for f in _graphic_faces(g, 0)]
    board_mask = [(g, f) for g in loose for f in _graphic_faces(g, 1)]
    copper_graphic_count = len(board_copper) + sum(len(c['copper_graphics']) for c in parts)
    mask_graphic_count = len(board_mask) + sum(len(c['mask_graphics']) for c in parts)

    def face_svg(face):
        """The face's display groups: gold mask apertures (pads + via annuli)
        and gold copper graphics on the green substrate -- the pad/mask-openings
        look -- the mask-opening edges, ringed outline cut-outs, black drills
        (round holes and stadium slots), body graphics, silk, references."""
        bodies, refs, hits, hole_bits, mask_bits, silk_bits = [], [], [], [], [], []
        opening_bits = []
        for g, f in board_copper:
            if f == face:
                mask_bits.append(_graphic_svg(g, APERTURE_GOLD))
        for g, f in board_mask:
            if f == face:
                opening_bits.append(_graphic_ring_svg(g, ' class="mo"'))
        for c in parts:
            for form, f in c['masks']:
                if f == face:
                    mask_bits.append(_shape_svg(form, cls='ap'))
                    opening_bits.append(_shape_svg(form, cls='mo'))
            for g, f in c['copper_graphics']:
                if f == face:
                    mask_bits.append(_graphic_svg(g, APERTURE_GOLD))
            for g, f in c['mask_graphics']:
                if f == face:
                    opening_bits.append(_graphic_ring_svg(g, ' class="mo"'))
            for x, y, r, f in c['holes']:
                if f == face:
                    hole_bits.append('<circle cx="%.3f" cy="%.3f" r="%.3f"/>' % (x, y, r))
            for form, f in c.get('slots', []):
                if f == face:
                    hole_bits.append(_shape_svg(form, style=' style="fill:#000;stroke:none"'))
            # Copper and holes can span faces; assembly graphics and click
            # targets belong only to the component's actual mounted face.
            if c['side'] != face:
                continue
            b = c['body']
            for poly in b:
                bodies.append('<polygon class="body" points="%s"/>'
                              % ' '.join('%.3f,%.3f' % p for p in poly))
            # No body graphics -> no body: the board's footprints carry no
            # Fab/Courtyard shapes (Fusion-imported libraries rarely do), and
            # the old rect fallback drew a "body" across each part's OWN PADS
            # -- measured 2026-10-31: with the fallback removed, the gold
            # aperture carpet shows through.  Silk carries the outline; the
            # 3D view shows the real bodies; inventing extents is exactly
            # what this view refuses to do.
            for it in c['silk']:
                if it['kind'] == 'text':
                    # positioned by the viewer from the data attrs (translate,
                    # rotate(-r), counter-mirrored on the bottom view), the
                    # same mechanism as the .reference labels
                    silk_bits.append('<text class="silktext" data-x="%.3f" data-y="%.3f" '
                                     'data-r="%.1f" font-size="%.3f" fill="%s" x="0" y="0"'
                                     '>%s</text>'
                                     % (it['pos'][0], it['pos'][1], it['rot'], it['size'], SILK,
                                        _esc(it['text'])))
                elif it['kind'] == 'circle':
                    silk_bits.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="none" stroke="%s" '
                                     'stroke-width="%.3f"/>' % (it['pos'][0], it['pos'][1], it['size'],
                                                                SILK, it['width']))
                else:
                    silk_bits.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.3f"/>'
                                     % ('M' + 'L'.join('%.3f %.3f' % p for p in it['pts']), SILK, it['width']))
            bb = c['bounds']
            refs.append('<text class="reference" data-x="%.3f" data-y="%.3f" x="0" y="0">%s</text>'
                        % ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2, _esc(c['reference'])))
            hits.append('<g class="hit" data-ref="%s" data-selection-source="%s">%s</g>'
                        % (_esc(c['reference']),c['selection_source'],c['selection_svg']))
        # Gold via annuli: the mask opening shows the copper ring; the black
        # drill on top of it completes the annulus, as the fabricated board reads.
        for x, y, _drill_r, annulus_r, faces in vias_drill:
            if face in faces:
                mask_bits.append('<circle cx="%.3f" cy="%.3f" r="%.3f"/>' % (x, y, annulus_r))
                hole_bits.append('<circle cx="%.3f" cy="%.3f" r="%.3f"/>' % (x, y, _drill_r))
        cutout_bits = ['<circle cx="%.3f" cy="%.3f" r="%.3f"><title>%s</title></circle>'
                       % (cut['x'], cut['y'], cut['diameter_mm'] / 2,
                          _esc('Cut-out in the outline, not a drill: %.3f mm%s'
                               % (cut['diameter_mm'],
                                  ' (' + cut['reference'] + ')' if cut['reference'] else '')))
                       for cut in cutouts]
        return ('<g data-face="%s">' % face
                + '<g data-layer="mask" class="mask">%s</g>' % ''.join(mask_bits)
                + '<g data-layer="mask-openings" class="mask-openings">%s</g>' % ''.join(opening_bits)
                + '<g data-layer="cutouts" class="cutouts">%s</g>' % ''.join(cutout_bits)
                + '<g data-layer="holes" class="holes">%s</g>' % ''.join(hole_bits)
                + '<g data-layer="bodies" class="bodies">%s</g>' % ''.join(bodies)
                + '<g data-layer="silk" class="silk">%s</g>' % ''.join(silk_bits)
                + '<g data-layer="references">%s</g>' % ''.join(refs)
                + '<g class="hits" pointer-events="all">%s</g>' % ''.join(hits)
                + '</g>')

    substrate_d = ''.join('M' + 'L'.join('%.3f %.3f' % sh(p) for p in loop) + 'Z' for loop in loops)
    if substrate_d:
        substrate = '<path d="%s" fill="%s" fill-rule="evenodd"/>' % (substrate_d, SUBSTRATE_GREEN)
        outline = '<path d="%s" fill="none" stroke="#8bb6a1" stroke-width=".25"/>' % substrate_d
    else:
        substrate = '<rect x="-3" y="-3" width="%.3f" height="%.3f" fill="%s"/>' % (width + 6, height + 6, SUBSTRATE_GREEN)
        outline = ''
    return {
        'schema_version': 1,
        'width': width, 'height': height, 'fit_view': [-3, -3, width + 6, height + 6],
        'components': parts, 'routes': routes, 'pours': pours,
        'keepouts': keepout_view_rows(root, (x0, y0)),
        # largest poured area first (the board's planes), then by name: read from the board
        'pour_order': sorted(pour_area, key=lambda n: (-round(pour_area[n], 3), n)),
        'faces': {'top': face_svg('top'), 'bottom': face_svg('bottom')},
        'substrate': substrate,
        'outline': outline,
        'origin': [x0, y0],
        'cutouts': cutouts,
        'hole_counts': {'pad_drills': pad_drills, 'slots': slot_count, 'vias': via_holes,
                        'outline_cutouts': len(cutouts)},
        'verification': {
            'schema_version': 1,
            'substrate': {'source': 'Edge.Cuts closed loops; the build refuses an open outline '
                                    'instead of inventing a rectangle', 'loops': len(loops)},
            'silk': {'source': 'native silkscreen graphics and text positions; text is a '
                               'browser monospace substitute for the engine stroke glyphs'},
            'mask': {'source': 'pad apertures grown by the declared solder_mask_margin '
                               '(mask-face inclusion), plus gold via annuli; no refill',
                     'via_tenting': 'the engine stores per-via tenting outside the board file; '
                                    'annuli are shown for every via per the artwork convention '
                                    '(sibling parity), tented vias not discriminated'},
            'pours': {'source': 'copper zones only; saved fills or the unfilled zone boundary; rule areas excluded'},
            'keepouts': {'source': 'board and footprint rule-area boundaries with native restrictions; not copper'},
            'graphics': {'source': 'graphics drawn on the outer copper layers and their mask '
                                   'layers, in footprints and on the board, with their own '
                                   'stroke width and fill; text on copper is not drawn',
                         'copper_graphics': copper_graphic_count,
                         'mask_graphics': mask_graphic_count},
            'holes': {'source': 'drilled holes are pad drills, slots and vias; a circle on the '
                                'outline layer, inside a footprint or inside the board, is a '
                                'cut-out in the outline and not a drill: it is in no drill file',
                      'pad_drills': pad_drills, 'slots': slot_count, 'vias': via_holes,
                      'outline_cutouts': len(cutouts)},
            'disclosed_approximations': [
                'custom/trapezoid pads render their declared primitives; unsupported '
                'shapes fall back to rect; such pads: %d' % approximation_notes,
                'bottom-face text shows in top-view coordinates, as placed',
                'text glyph strokes use a browser monospace face, not the engine font',
            ],
            'counts': {'pads': pad_count, 'via_holes': via_holes, 'slot_holes': slot_count,
                       'components': len(parts), 'approximated_pads': approximation_notes,
                       'body_graphics': sum(1 for c in parts if c['body']),
                       'open_body_loops': body_open_count},
            'selection_sources':{name:sum(c['selection_source']==name for c in parts)
                                 for name in ('footprint_body','step_body_projection','graphic_bounds','pad_bounds')},
            'body_coverage': 'bodies are the closed Fab outlines (the import\'s mapping of '
                             'the original Fusion tDocu documentation drawings), or the '
                             'reviewed silk/document proxies for named packages; pin-marker '
                             'circles under 0.785 mm2 are not bodies; the rest show silk + '
                             'apertures, their real bodies live in the 3D view (%d of %d '
                             'covered)'
                            % (sum(1 for c in parts if c['body']), len(parts)),
        },
    }
