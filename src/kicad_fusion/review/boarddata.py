"""Board-view data: .kicad_pcb -> the geometry blob the review page draws.

The interactive findings page consumes one JSON blob (``DATA``) describing the
board: outline, per-face display groups, components with bounds, per-layer
copper routes, saved pours, and the surface rectangle.  It is produced from the
bound board bytes alone -- the viewer never opens CAD, and the page re-hashes
every byte before serving it.

Geometry conventions match the viewer contract the review assets follow
(copied by contract, not by code, from the sibling viewer; see
``vendor/PROVENANCE.md``): board-origin millimetres, y-up, so the top face
reads correctly once the projection flips y; the viewer mirrors x for the
bottom face.  Pad-corner math honours true footprint+pad rotation the same
way ``autoroute/maze.py`` does (verified there against KiCad DRC).
"""
import math
from pathlib import Path

from ..ir.sexpr import parse as sexpr_parse
from ..ir.sexpr import children


def _child(node, tag, default=None):
    cs = children(node, tag)
    return cs[0] if cs else default

COPPER = ('F.Cu', 'In1.Cu', 'In2.Cu', 'In3.Cu', 'In4.Cu', 'B.Cu')
LAYER_COLORS = {'F.Cu': '#e8503a', 'In1.Cu': '#e0b13c', 'In2.Cu': '#6adecf',
                'In3.Cu': '#7fb5ff', 'In4.Cu': '#c084fc', 'B.Cu': '#57c96b'}
POUR_PALETTE = ['#4c8df6', '#e8563a', '#3fbf7f', '#d4a02a', '#8a63d9', '#3ab5b5', '#e866a8']


def _num(node, i, default=0.0):
    try:
        return float(node[i])
    except (IndexError, TypeError, ValueError):
        return default


def _xy(node):
    return (_num(node, 1), _num(node, 2))


def _esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def _outline_segments(root):
    segs = []
    for n in children(root, 'gr_line') + children(root, 'gr_arc') + children(root, 'gr_rect'):
        layer = _child(n, 'layer')
        if not layer or 'Edge.Cuts' not in layer[1]:
            continue
        if n[0] == 'gr_line':
            st, en = _xy(_child(n, 'start')), _xy(_child(n, 'end'))
            segs.append([st[0], st[1], en[0], en[1]])
        elif n[0] == 'gr_arc':
            pts = [p for p in (_child(n, 'start'), _child(n, 'mid'), _child(n, 'end')) if p]
            for a, b in zip(pts, pts[1:]):
                segs.append([_xy(a)[0], _xy(a)[1], _xy(b)[0], _xy(b)[1]])
        else:
            (x1, y1), (x2, y2) = _xy(_child(n, 'start')), _xy(_child(n, 'end'))
            segs += [[x1, y1, x2, y1], [x2, y1, x2, y2], [x2, y2, x1, y2], [x1, y2, x1, y1]]
    for n in children(root, 'gr_poly'):
        layer = _child(n, 'layer')
        if not layer or 'Edge.Cuts' not in layer[1]:
            continue
        verts = children(_child(n, 'pts') or [], 'xy')
        verts = [_xy(v) for v in verts]
        for a, b in zip(verts, verts[1:] + verts[:1]):
            segs.append([a[0], a[1], b[0], b[1]])
    return segs


def _pad_corners(fx, fy, fr, px, py, pr, w, h):
    fr_r, pr_r = math.radians(fr), math.radians(pr)
    corners = []
    for ox, oy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        lx = px + ox * math.cos(pr_r) - oy * math.sin(pr_r)
        ly = py + ox * math.sin(pr_r) + oy * math.cos(pr_r)
        corners.append((fx + lx * math.cos(fr_r) - ly * math.sin(fr_r),
                        fy + lx * math.sin(fr_r) + ly * math.cos(fr_r)))
    return corners


def _pad_centre(fx, fy, fr, px, py):
    fr_r = math.radians(fr)
    return (fx + px * math.cos(fr_r) - py * math.sin(fr_r),
            fy + px * math.sin(fr_r) + py * math.cos(fr_r))


def board_view_blob(board):
    """Parsed board tree (or path to .kicad_pcb) -> ready-to-embed DATA dict."""
    root = sexpr_parse(Path(board).read_text(encoding='utf-8')) \
        if isinstance(board, (str, Path)) else board
    parts = []
    for fp in children(root, 'footprint'):
        layer = _child(fp, 'layer')
        face = 'bottom' if layer and 'B.Cu' in layer[1] else 'top'
        at = _child(fp, 'at')
        fx, fy, frot = _num(at, 1), _num(at, 2), _num(at, 3)
        ref, val = '?', ''
        for t in children(fp, 'fp_text') + children(fp, 'property'):
            if len(t) > 2 and t[1] in ('reference', 'Reference'):
                ref = t[2]
            elif len(t) > 2 and t[1] in ('value', 'Value'):
                val = t[2]
        pkg = str(fp[1]).split(':', 1)[1] if len(fp) > 1 and ':' in str(fp[1]) else str(fp[1]) if len(fp) > 1 else ''
        corners, holes, land = [], [], []
        for pad in children(fp, 'pad'):
            pat = _child(pad, 'at', [None, 0, 0, 0])
            size = _child(pad, 'size', [None, .6, .6])
            w = _num(size, 1, .6) or .6
            h = _num(size, 2, .6) or .6
            cs = _pad_corners(fx, fy, frot, _num(pat, 1), _num(pat, 2), _num(pat, 3), w, h)
            corners += cs
            land.append(cs)
            drill = _child(pad, 'drill')
            if drill and _num(drill, 1):
                cx, cy = _pad_centre(fx, fy, frot, _num(pat, 1), _num(pat, 2))
                holes.append((cx, cy, _num(drill, 1), face))
        if not corners:
            corners = [(fx - .5, fy - .5), (fx + .5, fy - .5), (fx + .5, fy + .5), (fx - .5, fy + .5)]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        parts.append({'reference': ref, 'side': face, 'value': val, 'package': pkg,
                      'bounds': [min(xs), min(ys), max(xs), max(ys)],
                      'markers': [], 'corners': corners, 'holes': holes, 'lands': land})
    segs = _outline_segments(root)
    if not segs and not parts:
        raise ValueError('Board has neither an outline nor components to display')
    x0 = min([s[0] for s in segs] + [p['bounds'][0] for p in parts]) if segs or parts else 0
    y0 = min([s[1] for s in segs] + [p['bounds'][1] for p in parts]) if segs or parts else 0
    x1 = max([s[2] for s in segs] + [p['bounds'][2] for p in parts])
    y1 = max([s[3] for s in segs] + [p['bounds'][3] for p in parts])
    width, height = x1 - x0, y1 - y0

    def sh(p):
        return (p[0] - x0, p[1] - y0)

    for c in parts:
        c['bounds'] = [c['bounds'][0] - x0, c['bounds'][1] - y0,
                       c['bounds'][2] - x0, c['bounds'][3] - y0]
        c['corners'] = [sh(p) for p in c['corners']]
        c['holes'] = [(x - x0, y - y0, r, f) for (x, y, r, f) in c['holes']]
        c['lands'] = [[sh(p) for p in land] for land in c['lands']]

    by_layer = {}
    for seg in children(root, 'segment'):
        layer_node = _child(seg, 'layer', [None, 'F.Cu'])
        layer = layer_node[1] if layer_node else 'F.Cu'
        w = _num(_child(seg, 'width', [None, .15]), 1)
        a, b = sh(_xy(_child(seg, 'start'))), sh(_xy(_child(seg, 'end')))
        by_layer.setdefault(layer, {}).setdefault(round(w, 3), []).append((a, b))
    vias = []
    for via in children(root, 'via'):
        x, y = sh(_xy(_child(via, 'at')))
        r = _num(_child(via, 'size', [None, .5]), 1, .5) / 2
        vias.append((x, y, r, _child(via, 'layers', [None])[1:]))

    routes = []
    for layer in [l for l in COPPER if l in by_layer or any(l in v[3] for v in vias)]:
        color = LAYER_COLORS.get(layer, '#9aaaba')
        chunks = []
        for w, segs_w in sorted(by_layer.get(layer, {}).items()):
            d = ' '.join('M%.3f %.3fL%.3f %.3f' % (a[0], a[1], b[0], b[1]) for a, b in segs_w)
            chunks.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.3f" stroke-linecap="round"/>'
                          % (d, color, w))
        for x, y, r, layers in vias:
            if layer in layers:
                chunks.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="%s"/>' % (x, y, r, color))
        routes.append({'id': 'copper-' + layer, 'layer': layer, 'label': layer,
                       'svg': ''.join(chunks)})

    pours = []
    for i, zone in enumerate(children(root, 'zone')):
        net_child = _child(zone, 'net_name') or _child(zone, 'net')
        net = net_child[1] if net_child else '?'
        layer_node = _child(zone, 'layer') or _child(zone, 'layers')
        layer = layer_node[1] if layer_node else 'F.Cu'
        d = ''
        n_polys = 0
        for poly in children(zone, 'filled_polygon') or [p for p in [_child(zone, 'polygon')] if p]:
            if _child(poly, 'layer') and _child(poly, 'layer')[1] != layer:
                continue
            pts = children(_child(poly, 'pts') or [], 'xy')
            verts = [sh(_xy(v)) for v in pts]
            if len(verts) < 3:
                continue
            d += 'M' + 'L'.join('%.3f %.3f' % v for v in verts) + 'Z'
            n_polys += 1
        if not d:
            continue
        color = '#2f6f4f' if net == 'GND' else POUR_PALETTE[sum(net.encode()) % len(POUR_PALETTE)]
        pours.append({'id': 'pour-%d' % i, 'net': net, 'layer': layer, 'label': layer,
                      'color': color,
                      'svg': '<path d="%s" fill="%s" fill-rule="evenodd"/>' % (d, color),
                      'shapes': n_polys})

    def face_svg(face):
        bodies, refs, hits, hole_bits, lands_bits = [], [], [], [], []
        for c in parts:
            if c['side'] != face:
                continue
            b = c['bounds']
            bodies.append('<rect x="%.3f" y="%.3f" width="%.3f" height="%.3f"/>'
                          % (b[0], b[1], max(b[2] - b[0], .3), max(b[3] - b[1], .3)))
            for land in c['lands']:
                bits = ' '.join('%.3f,%.3f' % p for p in land)
                bodies.append('<polygon points="%s"/>' % bits)
                lands_bits.append('<polygon points="%s"/>' % bits)
            b = c['bounds']
            refs.append('<text class="reference" data-x="%.3f" data-y="%.3f" x="0" y="0">%s</text>'
                        % ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, _esc(c['reference'])))
            hits.append('<g class="hit" data-ref="%s"><rect x="%.3f" y="%.3f" width="%.3f" height="%.3f"/></g>'
                        % (_esc(c['reference']), b[0], b[1], max(b[2] - b[0], .4), max(b[3] - b[1], .4)))
            for x, y, r, _f in c['holes']:
                hole_bits.append('<circle cx="%.3f" cy="%.3f" r="%.3f"/>' % (x, y, r / 2))
        return ('<g data-face="%s">' % face
                + '<g data-layer="mask" class="mask">%s</g>' % ''.join(lands_bits)
                + '<g data-layer="holes" class="holes">%s</g>' % ''.join(hole_bits)
                + '<g data-layer="bodies" class="bodies">%s</g>' % ''.join(bodies)
                + '<g data-layer="silk" class="silk"></g>'
                + '<g data-layer="references">%s</g>' % ''.join(refs)
                + '<g class="hits" pointer-events="all">%s</g>' % ''.join(hits)
                + '</g>')

    outline_d = ''.join('M%.3f %.3fL%.3f %.3f'
                        % (s[0] - x0, s[1] - y0, s[2] - x0, s[3] - y0) for s in segs)
    return {
        'width': width, 'height': height, 'fit_view': [-3, -3, width + 6, height + 6],
        'components': parts, 'routes': routes, 'pours': pours,
        'faces': {'top': face_svg('top'), 'bottom': face_svg('bottom')},
        'substrate': '<rect x="-3" y="-3" width="%.3f" height="%.3f" fill="#0d1411"/>' % (width + 6, height + 6),
        'outline': '<path d="%s" fill="none" stroke="#ffffff" stroke-width=".2"/>' % outline_d,
        'origin': [x0, y0],
        'schema_version': 1,
    }
