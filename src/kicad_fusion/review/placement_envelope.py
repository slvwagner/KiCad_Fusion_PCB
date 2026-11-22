"""Measure a proposed footprint envelope against a retained board without editing it.

This is a conservative rectangle/courtyard packing check, not routing or 3D
qualification. Existing pad/body bounds and drill diameters are occupied. Copper
tracks, fills, keepouts and enclosure clearance still require native PCB work.
"""
from html import escape
import json
import hashlib
from pathlib import Path

from ..ir.sexpr import parse, children, child, value
from .boarddata import board_view_blob, _board_pt, _edge_primitives, _close_loops


def bounds(footprint, placement, allow_empty=False):
    x, y, angle = placement.get('x', 0), placement.get('y', 0), placement.get('angle', 0)
    points = []
    for item in footprint:
        if not isinstance(item, list): continue
        if value(item, 'layer') == 'F.CrtYd':
            for key in ('start', 'end', 'mid', 'center'):
                p = child(item, key)
                if p is not None: points.append(_board_pt(x, y, angle, float(p[1]), float(p[2])))
        if item[0] == 'pad':
            at, size = child(item, 'at'), child(item, 'size')
            if at is None or size is None: continue
            w, h = float(size[1]), float(size[2]); pa = float(at[3]) if len(at)>3 else 0
            drill = child(item, 'drill')
            if drill is not None:
                sizes = [float(v) for v in drill[1:] if isinstance(v, str) and v!='oval']
                if sizes: w, h = max(w,sizes[0]), max(h,sizes[-1])
                offset = child(drill, 'offset')
                if offset is not None: raise ValueError('Offset drill envelope is not supported')
            for dx, dy in ((-w/2,-h/2),(-w/2,h/2),(w/2,-h/2),(w/2,h/2)):
                local = _board_pt(float(at[1]), float(at[2]), pa, dx, dy)
                points.append(_board_pt(x, y, angle, *local))
    if not points:
        if allow_empty: return None
        raise ValueError('Footprint lacks a measurable courtyard/pad envelope')
    return [min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)]


def overlap(a, b):
    return min(a[2],b[2])-max(a[0],b[0])>1e-6 and min(a[3],b[3])-max(a[1],b[1])>1e-6


def build(board, project, recipe, output):
    output = Path(output); data = board_view_blob(board); existing = []
    # The check presently supports a rectangular outline only; never infer a
    # usable rectangle for a board with cut-outs or a non-rectangular perimeter.
    tree = parse(Path(board).read_text(encoding='utf-8-sig'))
    loops, opened = _close_loops(_edge_primitives(tree))
    if opened or len(loops)!=1: raise ValueError('Envelope check requires one closed rectangular outline')
    loop=loops[0]; xs=[p[0] for p in loop]; ys=[p[1] for p in loop]
    xmin,xmax,ymin,ymax=min(xs),max(xs),min(ys),max(ys)
    if any(not (abs(a[0]-b[0])<1e-6 or abs(a[1]-b[1])<1e-6) for a,b in zip(loop,loop[1:])) or any(not (min(abs(x-xmin),abs(x-xmax))<1e-6 or min(abs(y-ymin),abs(y-ymax))<1e-6) for x,y in loop):
        raise ValueError('Nonrectangular outline requires a polygon placement check')
    fps={next(str(p[2]) for p in children(f,'property') if p[1]=='Reference'):f for f in children(tree,'footprint')}
    for c in data['components']:
        b, s = c['bounds'], c['selection_bounds']
        body=recipe.get('existing_body_bounds', {}).get(c['reference'], s)
        s=[min(s[0],body[0]),min(s[1],body[1]),max(s[2],body[2]),max(s[3],body[3])]
        fp=fps[c['reference']]; at=child(fp,'at'); extra=bounds(fp,dict(x=float(at[1])-data['origin'][0],y=float(at[2])-data['origin'][1],angle=float(at[3]) if len(at)>3 else 0),allow_empty=True) or b
        existing.append(dict(reference=c['reference'], side=c['side'], bounds=[min(b[0],s[0],extra[0]),min(b[1],s[1],extra[1]),max(b[2],s[2],extra[2]),max(b[3],s[3],extra[3])]))
    measured = []; by_ref = {p['ref']: p for p in recipe['parts'] if p.get('footprint')}
    for ref, placement in recipe.get('placement_envelope', {}).items():
        part = by_ref[ref]; nick, name = part['footprint'].split(':',1)
        path = Path(project)/'RevisionFootprints.pretty'/(nick+'_'+name+'.kicad_mod')
        fp = parse(path.read_text(encoding='utf-8-sig')); b = bounds(fp, placement)
        measured.append(dict(reference=ref, value=part['value'], side=placement.get('side','top'), bounds=b))
    collisions = [(a['reference'],b['reference']) for i,a in enumerate(measured) for b in measured[i+1:]+existing if a['side']==b['side'] and overlap(a['bounds'],b['bounds'])]
    outside = [p['reference'] for p in measured if not (0<=p['bounds'][0]<p['bounds'][2]<=data['width'] and 0<=p['bounds'][1]<p['bounds'][3]<=data['height'])]
    report = dict(scope='Conservative courtyard/pad rectangle packing only; not a routed layout or mechanical qualification.',
                  board_sha256=hashlib.sha256(Path(board).read_bytes()).hexdigest(),
                  recipe_sha256=hashlib.sha256(json.dumps(recipe,sort_keys=True).encode()).hexdigest(),
                  components=measured, collisions=collisions, outside_rectangular_extent=outside,
                  unplaced=sorted(set(by_ref)-{r['reference'] for r in measured}),
                  existing_missing_body_outlines=[c['reference'] for c in data['components'] if c.get('selection_source') in ('pad_bounds','graphic_bounds') and c['reference'] not in recipe.get('existing_body_bounds', {})],
                  copper_clearance='not_verified', plane_returns='not_verified', enclosure='not_verified',
                  board_width_mm=data['width'], board_height_mm=data['height'])
    (output/'placement-envelope.json').write_text(json.dumps(report,indent=2)+'\n')
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 -7 {data["width"]+2} {data["height"]+10}">',
         '<rect x="-1" y="-7" width="100%" height="100%" fill="#0d1117"/>',
         '<text x="0" y="-4.5" fill="white" font-family="sans-serif" font-size="1.8">Component envelope proposal - NOT ROUTED</text>',
         '<text x="0" y="-1.8" fill="#bbb" font-family="sans-serif" font-size="1.2">Green: proposed top-side parts. Gray: existing parts on either side. Copper and enclosure clearance remain unverified.</text>',
         f'<rect x="0" y="0" width="{data["width"]}" height="{data["height"]}" fill="#15382c" stroke="#8bb6a1" stroke-width=".2"/>']
    for row in existing+measured:
        a,b,c,d=row['bounds']; new=row in measured; color='#72e2af' if new else '#8b939e'
        svg.append(f'<rect x="{a}" y="{b}" width="{c-a}" height="{d-b}" fill="none" stroke="{color}" stroke-width=".15"/>')
        svg.append(f'<text x="{(a+c)/2}" y="{(b+d)/2+.3}" fill="{color}" text-anchor="middle" font-family="sans-serif" font-size=".8">{escape(row["reference"])}</text>')
    svg.append('</svg>'); (output/'placement-envelope.svg').write_text(''.join(svg),encoding='utf-8')
    return report
