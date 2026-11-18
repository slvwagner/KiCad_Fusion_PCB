"""Route quality, read-only: detours against a 45-degree reference, and redundant loops.

Ported from the sibling project's ``routing_findings.py`` (see
``vendor/PROVENANCE.md``), which measured Fusion/EAGLE XML copper; here the
same method runs on :func:`kicad_fusion.verify.copper.read_copper`:

- every net's tracks become a graph; same-layer same-net crossings and pad
  contacts split segments; a via joins its layers at its centre;
- a *path* runs between fixed nodes (pads, vias, junctions of three or more,
  width changes) and is measured against the obstacle-free 45-degree
  reference between its ends: ``excess_mm`` and ``detour_ratio`` -- the
  reference ignores obstacles, so a detour is a review prompt, never proof
  that a shorter legal route exists;
- added here: a **redundant loop** is copper that closes a cycle in a net's
  graph (independent cycles = edges - nodes + components).  Two copper paths
  between the same points are usually a leftover of an incremental router
  laying a new link beside an old stub -- measured on a routed board, where a
  power link doubled an existing stub into a U.  Ground is skipped: pours,
  not tracks, carry it.

Nothing is repaired; the report states what was measured.
"""

import math
from collections import defaultdict

EPS = 1e-6


def _key(layer, point):
    return (layer, round(point[0], 4), round(point[1], 4))


def _pad_shape(pad):
    from shapely import affinity
    from shapely.geometry import box
    w, h = pad['w'], pad['h']
    shape = box(pad['x'] - w / 2, pad['y'] - h / 2, pad['x'] + w / 2, pad['y'] + h / 2)
    if pad.get('pad_shape') in ('circle', 'oval', 'roundrect'):
        shape = shape.buffer(-min(w, h) / 2 * 0.99).buffer(min(w, h) / 2 * 0.99)
    return affinity.rotate(shape, -pad.get('degrees', 0.0), origin=(pad['x'], pad['y']))


def _stack(objects):
    """Every concrete copper layer the board's objects use (``*.Cu`` excluded).

    A through-hole pad reaches all of them -- on a multi-layer board that
    includes the inner layers, which a two-layer assumption would miss.
    """
    seen = set()
    for o in objects:
        for layer in [o.get('layer')] + list(o.get('layers') or []):
            if layer and layer.endswith('.Cu') and not layer.startswith('*'):
                seen.add(layer)
    return seen


def _pad_layers(pad, stack=None):
    layers = pad.get('layers') or [pad.get('layer')]
    if any(l == '*.Cu' for l in layers):
        return set(stack or ()) | {'F.Cu', 'B.Cu'}
    return {l for l in layers if l and l.endswith('.Cu')}


def net_graph(objects, net):
    """Split track graph of one net: ``{'edges', 'adj', 'anchors', 'vias'}``."""
    board_layers = _stack(objects)
    from shapely.geometry import LineString, Point
    wires = [o for o in objects if o['kind'] == 'wire' and o['net'] == net]
    vias = [o for o in objects if o['kind'] == 'via' and o['net'] == net]
    pads = [o for o in objects if o['kind'] == 'pad' and o['net'] == net]
    rows = []
    for w in wires:
        rows.append({'w': w, 'line': LineString([w['start'], w['end']]),
                     'cuts': {0.0: tuple(w['start']), 1.0: tuple(w['end'])}})

    def cut(row, point):
        for xy in row['cuts'].values():
            if math.dist(xy, point) <= EPS:
                return xy
        t = row['line'].project(Point(point), normalized=True)
        row['cuts'][t] = tuple(point)
        return tuple(point)

    by_layer = defaultdict(list)
    for row in rows:
        by_layer[row['w']['layer']].append(row)
    for layer_rows in by_layer.values():
        for i, a in enumerate(layer_rows):
            for b in layer_rows[i + 1:]:
                cross = a['line'].intersection(b['line'])
                if not cross.is_empty and cross.geom_type == 'Point':
                    cut(a, cross.coords[0])
                    cut(b, cross.coords[0])
    edges, adj, anchors, via_nodes, links = [], defaultdict(list), defaultdict(set), set(), []
    seen_vias = set()
    for v in vias:
        xy = (round(v['x'], 4), round(v['y'], 4))
        hub = ('via',) + xy
        via_nodes.add(hub)
        if (xy, v['layer']) in seen_vias:
            continue
        seen_vias.add((xy, v['layer']))
        for row in by_layer[v['layer']]:
            if row['line'].distance(Point(v['x'], v['y'])) <= v['size'] / 2:
                nearest = row['line'].interpolate(row['line'].project(Point(v['x'], v['y'])))
                links.append((hub, _key(v['layer'], cut(row, nearest.coords[0]))))
    for p in pads:
        shape = _pad_shape(p)
        hub = ('pad', p['reference'] + '.' + p['name'])
        anchors[hub].add(p['reference'])
        for layer in _pad_layers(p, board_layers):
            for row in by_layer[layer]:
                for end in (row['w']['start'], row['w']['end']):
                    if shape.buffer(EPS).contains(Point(end)):
                        links.append((hub, _key(layer, cut(row, end))))
    def add(a, z, **data):
        if a == z:
            return
        edges.append(dict(a=a, z=z, **data))
        adj[a].append(len(edges) - 1)
        adj[z].append(len(edges) - 1)
    for row in rows:
        ordered = [xy for _t, xy in sorted(row['cuts'].items())]
        for a, z in zip(ordered, ordered[1:]):
            add(_key(row['w']['layer'], a), _key(row['w']['layer'], z), wire=True,
                layer=row['w']['layer'], width=row['w']['width'], length=math.dist(a, z),
                start=a, end=z, uuid=row['w'].get('uuid'))
    for a, z in sorted(set(links)):
        add(a, z, wire=False, layer=None, width=None, length=0.0)
    return {'edges': edges, 'adj': adj, 'anchors': anchors, 'vias': via_nodes}


def _paths(model):
    edges, adj = model['edges'], model['adj']
    seen, out = set(), []

    def fixed(node):
        widths = {edges[i]['width'] for i in adj[node] if edges[i]['wire']}
        return (len(adj[node]) != 2 or node[0] in ('pad', 'via') or len(widths) > 1)

    def walk(start, first):
        node, idx, steps, nodes = start, first, [], [start]
        while idx not in seen:
            seen.add(idx)
            e = edges[idx]
            steps.append(idx)
            node = e['z'] if node == e['a'] else e['a']
            nodes.append(node)
            if fixed(node):
                break
            idx = next((i for i in adj[node] if i != idx), None)
            if idx is None:
                break
        if any(edges[i]['wire'] for i in steps):
            out.append((nodes, steps))

    for node in sorted(adj, key=str):
        if fixed(node):
            for idx in adj[node]:
                if idx not in seen:
                    walk(node, idx)
    for idx, e in enumerate(edges):
        if idx not in seen:
            walk(e['a'], idx)
    return out


def _reference(a, z):
    dx, dy = abs(a[0] - z[0]), abs(a[1] - z[1])
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


def _describe(model, net, nodes, steps):
    segs = [model['edges'][i] for i in steps if model['edges'][i]['wire']]
    xy = [n[-2:] for n in nodes if n[0] != 'pad']
    if not segs or len(xy) < 2:
        return None
    a, z = xy[0], xy[-1]
    length = sum(s['length'] for s in segs)
    ref = _reference(a, z)
    corners = 0
    for s, t in zip(segs, segs[1:]):
        if s['layer'] == t['layer']:
            u = (s['end'][0] - s['start'][0], s['end'][1] - s['start'][1])
            v = (t['end'][0] - t['start'][0], t['end'][1] - t['start'][1])
            if abs(u[0] * v[1] - u[1] * v[0]) > EPS:
                corners += 1
    refs = sorted({r for n in nodes for r in model['anchors'].get(n, [])})
    return {'net': net, 'length_mm': round(length, 3), 'reference_length_mm': round(ref, 3),
            'excess_mm': round(length - ref, 3),
            'detour_ratio': round(length / ref, 3) if ref > EPS else None,
            'layers': sorted({s['layer'] for s in segs}), 'via_count': len(set(nodes) & model['vias']),
            'corners': corners, 'references': refs,
            # Pad labels at the path's two ends (None where it ends on a via or
            # junction): a pad-to-pad section can be re-routed on its own.
            'ends': [n[1] if n[0] == 'pad' else None for n in (nodes[0], nodes[-1])],
            'segments': [{'start': list(s['start']), 'end': list(s['end']), 'layer': s['layer'],
                          'width_mm': s['width'], 'uuid': s.get('uuid')} for s in segs]}


def _loops(model):
    """Independent cycles of the net graph (E - V + C) with the edges that close them."""
    edges = model['edges']
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    closing = []
    for idx, e in enumerate(edges):
        ra, rz = find(e['a']), find(e['z'])
        if ra == rz:
            closing.append(idx)
        else:
            parent[ra] = rz
    return [edges[i] for i in closing if edges[i]['wire']]


def analyze(objects, *, ratio_limit=1.5, excess_limit=2.0, skip_nets=None):
    """Per-net route measures, notable detours and redundant loops for one board."""
    nets = sorted({o['net'] for o in objects if o['kind'] == 'wire' and o['net']})
    paths, detours, loops, per_net = [], [], [], {}
    # Poured nets are carried by their pours, not by point-to-point tracks;
    # read them from the board's fills instead of assuming a name.
    if skip_nets is not None:
        skip = set(skip_nets)
    else:
        skip = {o['net'] for o in objects if o['kind'] == 'fill' and o.get('net')}
    for net in nets:
        if net in skip:
            continue
        model = net_graph(objects, net)
        rows = [r for r in (_describe(model, net, n, s) for n, s in _paths(model)) if r]
        paths.extend(rows)
        detours.extend(r for r in rows if r['excess_mm'] > excess_limit
                       and (r['detour_ratio'] is None or r['detour_ratio'] > ratio_limit))
        closing = _loops(model)
        for e in closing:
            loops.append({'net': net, 'layer': e['layer'], 'at': list(e['start']),
                          'length_mm': round(e['length'], 3)})
        per_net[net] = {'length_mm': round(sum(e['length'] for e in model['edges'] if e['wire']), 3),
                        'vias': len(model['vias']), 'redundant_loops': len(closing)}
    detours.sort(key=lambda r: -r['excess_mm'])
    wires = [o for o in objects if o['kind'] == 'wire']
    by_layer = defaultdict(float)
    for w in wires:
        by_layer[w['layer']] += math.dist(w['start'], w['end'])
    via_xy = {(round(o['x'], 4), round(o['y'], 4)) for o in objects if o['kind'] == 'via'}
    return {
        'schema_version': 1,
        'thresholds': {'detour_ratio': ratio_limit, 'excess_mm': excess_limit},
        'totals': {'track_mm': round(sum(by_layer.values()), 1),
                   'track_mm_by_layer': {k: round(v, 1) for k, v in sorted(by_layer.items())},
                   'vias': len(via_xy), 'paths': len(paths),
                   'excess_mm_total': round(sum(max(0.0, r['excess_mm']) for r in paths), 1),
                   'notable_detours': len(detours), 'redundant_loops': len(loops)},
        'per_net': per_net, 'detours': detours, 'loops': loops,
        'scope': 'Reference lengths ignore obstacles; a detour is a review prompt, not a '
                 'verified shorter route. Ground is skipped (carried by pours). Nothing repaired.',
    }


def _cli():
    import argparse
    import json
    from pathlib import Path
    from .copper import read_copper
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('board', type=Path, nargs='+')
    args = parser.parse_args()
    for board in args.board:
        report = analyze(read_copper(board))
        print(json.dumps({'board': str(board), **report['totals']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(_cli())


def loop_branches(objects, net):
    """Each redundant loop of ``net`` as its removable branches.

    A loop is the cycle a closing edge makes with the rest of the graph; it
    is cut into branches between fixed nodes (pads, vias, junctions).  Every
    branch lists its segment ``uuids`` and length -- deleting any single
    branch of a cycle keeps the net connected by construction; which branch
    to delete is the caller's (gated) choice.
    """
    from collections import deque
    model = net_graph(objects, net)
    edges, adj = model['edges'], model['adj']
    parent, closing = {}, []

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for idx, e in enumerate(edges):
        ra, rz = find(e['a']), find(e['z'])
        if ra == rz:
            closing.append(idx)
        else:
            parent[ra] = rz
    loops = []
    for c in closing:
        start, goal = edges[c]['a'], edges[c]['z']
        prev = {start: None}
        queue = deque([start])
        while queue and goal not in prev:
            node = queue.popleft()
            for idx in adj[node]:
                if idx == c:
                    continue
                e = edges[idx]
                other = e['z'] if e['a'] == node else e['a']
                if other not in prev:
                    prev[other] = (node, idx)
                    queue.append(other)
        if goal not in prev:
            continue
        cycle, node = [c], goal
        while prev[node] is not None:
            node, idx = prev[node]
            cycle.append(idx)
        cycle_nodes = {n for i in cycle for n in (edges[i]['a'], edges[i]['z'])}
        def fixed(node):
            return node[0] in ('pad', 'via') or len(adj[node]) > 2
        # Walk the cycle into branches between fixed nodes.
        branches, seen = [], set()
        for i in cycle:
            if i in seen:
                continue
            branch, frontier = [i], [edges[i]['a'], edges[i]['z']]
            seen.add(i)
            while frontier:
                node = frontier.pop()
                if fixed(node):
                    continue
                for j in adj[node]:
                    if j in cycle and j not in seen:
                        seen.add(j)
                        branch.append(j)
                        frontier.extend([edges[j]['a'], edges[j]['z']])
            wires = [edges[j] for j in branch if edges[j]['wire']]
            if wires:
                branches.append({'uuids': [w['uuid'] for w in wires if w.get('uuid')],
                                 'length_mm': round(sum(w['length'] for w in wires), 3),
                                 'layer': wires[0]['layer']})
        loops.append({'net': net, 'nodes': len(cycle_nodes), 'branches':
                      sorted(branches, key=lambda b: -b['length_mm'])})
    return loops
