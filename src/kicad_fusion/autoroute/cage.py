"""Diagnose a caged or stranded terminal: what encloses it, and what would free it.

Product ledger RO-5.  "No path" is not a diagnosis.  For a pad that cannot reach
its partner, a designer asks two questions: which copper walls it in, and does
moving any of it open a corridor?  This answers both on the board's own copper,
with the exact clearance tests of the maze model (``autoroute/maze.py``):

1. **Escape.**  Flood the cells the pad reaches -- every copper layer, vias
   allowed -- inside a window of ``radius_mm`` around it.  Reaching the
   window's edge means the terminal is not caged (a cage is local; whether the
   far partner is reachable is the router's question).  A flood that hits its
   cell limit first is ``not_verified``, never a verdict -- measured: an A*
   search to a partner 80 mm away ran out of time and had been read as caged.
2. **Cage.**  Otherwise name the copper on the rim of the region: per blocking
   net, how many rim cells it walls off and on which layers.  Fixed walls
   (other nets' pads, edge, keepouts) are reported apart from movable ones
   (tracks and vias).
3. **Corridor test.**  For each movable blocking net, worst first, flood again
   with that net's tracks and vias removed.  "Moving X opens a corridor" is a
   measured yes or no, never a guess.

Nothing is written to the board.  CLI:
``python -m kicad_fusion.autoroute.cage <board> <REF.PAD> [--radius MM] [--out report.json]``.
"""

import json
import math
import sys
from collections import Counter, deque
from pathlib import Path

from . import AutorouteError, campaign, maze, stack


def _model(board):
    from ..ir.sexpr import parse
    rules = campaign.project_rules(board)
    profile = maze.Profile(rules['track_width'], rules['clearance'], rules['hole_clearance'],
                           rules['hole_to_hole'], rules['via_drill'], rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))
    return maze.BoardModel(parse(Path(board).read_text(encoding='utf-8')), {'Default': profile})


def _pad(model, label):
    found = [p for p in model.pads if p.label == label]
    if not found:
        raise AutorouteError('no pad %s on this board' % label)
    return found[0]


def _layers_of(model, pad):
    if '*.Cu' in pad.layers:
        return list(model.layers)
    return [l for l in model.layers if l in pad.layers]


def _flood(model, pad, window, step, max_cells):
    """Cells the pad reaches (per layer, vias allowed) and the rim cells that stop it."""
    width = model.profile_of(pad.net).track_width
    layers = list(model.layers)
    ox, oy = pad.x, pad.y

    def point(ix, iy):
        return ox + ix * step, oy + iy * step

    def inside(ix, iy):
        x, y = point(ix, iy)
        return window[0] <= x <= window[2] and window[1] <= y <= window[3]

    seen, rim = set(), set()
    escaped = False
    queue = deque()
    reach = math.ceil(max(pad.size_x, pad.size_y) / 2 / step) + 1
    for li, layer in enumerate(layers):
        if layer not in _layers_of(model, pad):
            continue
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                x, y = point(dx, dy)
                if maze._dist_to_pad((x, y), pad) <= width / 2 and \
                        model.point_clear(pad.net, layer, x, y, width):
                    queue.append((li, dx, dy))
                    seen.add((li, dx, dy))
    while queue and len(seen) < max_cells and not escaped:
        li, ix, iy = queue.popleft()
        x, y = point(ix, iy)
        nexts = [(li, ix + dx, iy + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        if model.via_clear(pad.net, x, y):
            nexts += [(other, ix, iy) for other in range(len(layers)) if other != li]
        for node in nexts:
            if not inside(node[1], node[2]):
                escaped = True
                continue
            if node in seen or node in rim:
                continue
            nx, ny = point(node[1], node[2])
            if model.point_clear(pad.net, layers[node[0]], nx, ny, width):
                seen.add(node)
                queue.append(node)
            else:
                rim.add(node)
    return seen, rim, point, layers, escaped, (not escaped and len(seen) >= max_cells)


def diagnose(board, label, radius_mm=5.0, step=None, max_cells=200000, test_nets=5):
    """The diagnosis dict for pad ``label`` (``REF.PAD``)."""
    model = _model(board)
    pad = _pad(model, label)
    if not pad.net:
        raise AutorouteError('pad %s has no net' % label)
    step = step or max(model.profile_of(pad.net).track_width / 2, 0.05)
    window = (pad.x - radius_mm, pad.y - radius_mm, pad.x + radius_mm, pad.y + radius_mm)
    names = stack.layer_names(board)
    report = {'schema_version': 1, 'board': {'path': str(board), 'sha256': campaign.sha(board)},
              'pad': label, 'net': pad.net, 'radius_mm': radius_mm, 'step_mm': step}
    seen, rim, point, layers, escaped, capped = _flood(model, pad, window, step, max_cells)
    report.update(region_cells=len(seen), escaped=escaped)
    if escaped:
        report['verdict'] = 'not_caged'
        return report
    if capped:
        report['verdict'] = 'not_verified'
        report['reason'] = 'flood reached its %d-cell limit before the window edge' % max_cells
        return report
    width = model.profile_of(pad.net).track_width
    walls, fixed, layers_by_net = Counter(), Counter(), {}
    for li, ix, iy in rim:
        x, y = point(ix, iy)
        for kind, obj in model.point_blockers(pad.net, layers[li], x, y, width):
            if kind in ('track', 'via'):
                walls[obj.net] += 1
                layers_by_net.setdefault(obj.net, set()).add(layers[li])
            elif kind == 'pad':
                fixed['pad ' + (obj.label or obj.net)] += 1
            else:
                fixed[kind] += 1
    report.update(
        rim_cells=len(rim),
        movable=[{'net': n, 'rim_cells': c,
                  'layers': sorted(names.get(l, l) for l in layers_by_net[n])}
                 for n, c in walls.most_common()],
        fixed=[{'what': w, 'rim_cells': c} for w, c in fixed.most_common(12)])
    tests = []
    for entry in report['movable'][:test_nets]:
        freed = model.without_nets([entry['net']])
        _s, _r, _p, _l, out, capped2 = _flood(freed, pad, window, step, max_cells)
        tests.append({'net': entry['net'],
                      'opens_corridor': True if out else (None if capped2 else False)})
    report['corridor_tests'] = tests
    report['moving_opens_corridor'] = [t['net'] for t in tests if t['opens_corridor']]
    report['verdict'] = 'caged_movable' if report['moving_opens_corridor'] else 'caged'
    return report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    radius = float(argv[argv.index('--radius') + 1]) if '--radius' in argv else 5.0
    out = argv[argv.index('--out') + 1] if '--out' in argv else None
    try:
        report = diagnose(argv[0], argv[1], radius_mm=radius)
    except (AutorouteError, OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2)
    if out:
        Path(out).write_text(text + '\n', encoding='utf-8')
    print(text)
    return 0 if report['verdict'] == 'not_caged' else 5


if __name__ == '__main__':
    sys.exit(main())
