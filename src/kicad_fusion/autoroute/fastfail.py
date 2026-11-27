"""Fail fast: refuse a routing candidate in milliseconds, before the engine check.

The engine check of a candidate (refill, DRC, copper clusters) costs tens of
seconds, and most candidates fail it.  Before paying that, compare the
candidate with the board it came from and check only the copper that is new or
moved -- the routed track and every neighbour a push-and-shove router moved --
against the maze model's exact clearances (``maze.BoardModel``: true pad
shapes, hole clearance, edge, keepouts).

The pre-check only ever *refuses*; it never accepts.  A candidate that passes
still goes to the engine, which stays the judge.  Its value is how many bad
candidates it removes early, and it is only safe if it never refuses one the
engine would have accepted -- :func:`replay` measures exactly that on the
recorded trials of earlier runs.

**Measured verdict (2026-11-18): not qualified as a router pre-check; not used by the routers.**  Replayed on 788
recorded native-router candidates (327 engine-accepted), at 0.1-0.3 s each
against 30-90 s for the engine:

| pre-check | wrongly refused (of 327 good) | caught (of 461 bad) |
|---|---|---|
| exact clearance of new copper | 4 | 6 |
| + thermal-spoke corridors | 292 | 461 |
| + "fewer pad-holding pieces" join test | (never fired) | -- |

The engine rejects for two reasons almost only: the open count did not fall
(318, usually a pour split elsewhere) and a new ``starved_thermal`` (370 of
371 non-silk findings).  Both appear only after the engine refills the pours;
a geometric corridor ring cannot tell a starved pad from a fine one.  So the
lever is parallel candidates, not a pre-check.  Kept as the instrument that
measured this; ``replay`` re-runs it on any future run's reports.
"""

import json
import math
from collections import Counter
from pathlib import Path

from . import campaign, maze


def _key(o):
    r = lambda v: round(v, 4)
    if o['kind'] == 'wire':
        a, b = sorted([(r(o['start'][0]), r(o['start'][1])), (r(o['end'][0]), r(o['end'][1]))])
        return ('wire', o.get('net'), o['layer'], a, b, r(o['width']))
    return ('via', o.get('net'), r(o['x']), r(o['y']), r(o.get('size') or 0))


def new_copper(before, after):
    """Wires and vias in ``after`` that ``before`` does not have (multiset)."""
    from ..verify import copper
    old = Counter(_key(o) for o in copper.read_copper(before) if o['kind'] in ('wire', 'via'))
    out, seen = [], Counter()
    for o in copper.read_copper(after):
        if o['kind'] not in ('wire', 'via'):
            continue
        k = _key(o)
        if k[0] == 'via' and k in seen:          # a via is read once per layer it spans
            continue
        seen[k] += 1
        if seen[k] > old.get(k, 0):
            out.append(o)
    return out


def _without_via(model, via):
    import copy
    other = copy.copy(model)
    other.vias = [v for v in model.vias if not (v.net == via['net'] and abs(v.x - via['x']) < 1e-4
                                                and abs(v.y - via['y']) < 1e-4)]
    other._index = other._build_index()
    return other


def precheck(before, after, net=None):
    """``(ok, report)``: does the new copper of ``after`` keep the exact clearances?"""
    from ..ir.sexpr import parse
    rules = campaign.project_rules(after)
    profile = maze.Profile(rules['track_width'], rules['clearance'], rules['hole_clearance'],
                           rules['hole_to_hole'], rules['via_drill'], rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))
    model = maze.BoardModel(parse(Path(after).read_text(encoding='utf-8')), {'Default': profile})
    fresh = new_copper(before, after)
    problems = []
    for o in fresh:
        if o['kind'] == 'wire':
            a, b = tuple(o['start']), tuple(o['end'])
            if math.dist(a, b) < 1e-6:
                continue
            if not model.segment_clear(o['net'], o['layer'], a, b, o['width']):
                problems.append({'kind': 'track', 'net': o['net'], 'layer': o['layer'],
                                 'at': [round(v, 3) for v in a + b]})
        elif not _without_via(model, o).via_clear(o['net'], o['x'], o['y']):
            # via_clear asks "may a new via go here?" -- the candidate's via is
            # already in the model and must not collide with itself (measured:
            # every new via of an engine-accepted candidate refused that way)
            problems.append({'kind': 'via', 'net': o['net'], 'at': [round(o['x'], 3), round(o['y'], 3)]})
    # 2. thermal spokes: new copper of another net inside a thermal pad's
    # corridor starves it -- 370 of 371 non-silk refusals of recorded
    # candidates were starved_thermal
    rings = _spoke_rings(after)
    if rings is not None:
        from shapely.geometry import LineString, Point
        for o in fresh:
            shape = (LineString([o['start'], o['end']]).buffer(o['width'] / 2)
                     if o['kind'] == 'wire' else Point(o['x'], o['y']).buffer((o.get('size') or 0) / 2))
            hit = [net for net, ring in rings if net != o['net'] and shape.intersects(ring)]
            if hit:
                problems.append({'kind': 'spoke corridor', 'net': o['net'], 'pad_net': hit[0]})
                break
    # 3. did it close anything?  The routed net must have fewer pad-holding
    # copper pieces than before (318 refusals: the open count did not fall)
    if net is not None and not _fewer_pieces(before, after, net):
        problems.append({'kind': 'no join', 'net': net})
    return (not problems), {'new_objects': len(fresh), 'problems': problems[:10],
                            'problem_count': len(problems)}


def _pieces(board, net):
    from ..verify import copper, route_quality
    model = route_quality.net_graph(copper.read_copper(board), net)
    adj, edges = model['adj'], model['edges']
    seen, count = set(), 0
    for node in [n for n in adj if n[0] == 'pad']:
        if node in seen:
            continue
        count += 1
        todo = [node]
        while todo:
            cur = todo.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for i in adj[cur]:
                e = edges[i]
                todo.append(e['z'] if e['a'] == cur else e['a'])
    return count + sum(1 for o in copper.read_copper(board)
                       if o['kind'] == 'pad' and o.get('net') == net
                       and ('pad', o['reference'] + '.' + o['name']) not in adj)


def _fewer_pieces(before, after, net):
    return _pieces(after, net) < _pieces(before, net)


def _spoke_rings(board):
    """``[(net, ring)]`` around thermal-relief pads of poured nets (corridor law)."""
    from shapely.geometry import Point
    from ..ir.sexpr import child, children, parse
    from ..verify import copper
    from . import stack
    poured = set(stack.poured_nets(board))
    if not poured:
        return None
    margin = campaign.spoke_corridor(board, poured, campaign.project_rules(board)['clearance'])['margin_mm']
    if margin <= 0:
        return None
    tree = parse(Path(board).read_text(encoding='utf-8'))
    solid = set()
    for fp in children(tree, 'footprint'):
        ref = next((str(p[2]).strip('"') for p in children(fp, 'property')
                    if len(p) > 2 and str(p[1]).strip('"') == 'Reference'), '')
        for pad in children(fp, 'pad'):
            zc = child(pad, 'zone_connect')
            if zc is not None and str(zc[1]) in ('0', '2'):
                solid.add((ref, str(pad[1]).strip('"')))
    return [(o['net'], Point(o['x'], o['y']).buffer(max(o['w'] or 0, o['h'] or 0) / 2 + margin, 12))
            for o in copper.read_copper(board)
            if o['kind'] == 'pad' and o.get('net') in poured
            and (o['reference'], o['name']) not in solid]


def replay(trial_dirs):
    """Run the pre-check on recorded trials and score it against the engine.

    Each item is ``(before_board, candidate_board, engine_accepted)``.  Returns
    counts: ``refused_but_accepted`` must be 0 for the pre-check to be safe;
    ``refused_and_rejected`` is the time it saves.
    """
    score = Counter()
    rows = []
    for before, after, accepted, *rest in trial_dirs:
        ok, report = precheck(before, after, rest[0] if rest else None)
        score[('pass' if ok else 'refuse', 'accepted' if accepted else 'rejected')] += 1
        rows.append({'candidate': str(after), 'engine_accepted': accepted, 'precheck_ok': ok,
                     'problems': report['problems'][:3]})
    return {'refused_but_accepted': score[('refuse', 'accepted')],
            'refused_and_rejected': score[('refuse', 'rejected')],
            'passed_and_accepted': score[('pass', 'accepted')],
            'passed_but_rejected': score[('pass', 'rejected')], 'rows': rows}


def recorded_trials(pns_report):
    """``[(before, candidate, engine_accepted)]`` from a native-link pass report.

    Each candidate's own ``try-NN`` folder (named by its ``board`` path, also
    under ``stitched/``) holds the board it was made from.  Counting report
    entries does not work: a parallel batch's trials after the winner are on
    disk but not in the report, which shifts every later number (found in
    review, 2026-11-20).  Trials the router refused (no candidate) are
    skipped -- the pre-check sees only written candidates.
    """
    report = json.loads(Path(pns_report).read_text(encoding='utf-8'))
    name = Path(report['input']['path']).name
    out = []
    for link in report.get('links') or []:
        for entry in link.get('tries') or []:
            board = entry.get('board')
            if entry.get('exit') != 0 or not board or not Path(board).is_file():
                continue
            trial = Path(board).parent
            if trial.name == 'stitched':
                trial = trial.parent
            before = trial / name
            if before.is_file():
                out.append((before, Path(board), bool(entry.get('accepted')), link.get('net')))
    return out


def _one(item):
    before, after, accepted, net = item
    import time
    began = time.perf_counter()
    try:
        ok, report = precheck(before, after, net)
    except Exception as error:                       # a candidate we cannot read: say so
        return {'candidate': str(after), 'engine_accepted': accepted, 'precheck_ok': None,
                'error': str(error)[:200]}
    return {'candidate': str(after), 'engine_accepted': accepted, 'precheck_ok': ok,
            'seconds': round(time.perf_counter() - began, 3), 'problems': report['problems'][:3]}


def replay_parallel(items, jobs=8):
    """:func:`replay`, spread over ``jobs`` processes (the machine's cores)."""
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(_one, items, chunksize=4))
    score = Counter((('error' if r['precheck_ok'] is None else 'pass' if r['precheck_ok'] else 'refuse'),
                     'accepted' if r['engine_accepted'] else 'rejected') for r in rows)
    return {'candidates': len(rows),
            'refused_but_accepted': score[('refuse', 'accepted')],
            'refused_and_rejected': score[('refuse', 'rejected')],
            'passed_and_accepted': score[('pass', 'accepted')],
            'passed_but_rejected': score[('pass', 'rejected')],
            'unreadable': score[('error', 'accepted')] + score[('error', 'rejected')],
            'mean_seconds': round(sum(r.get('seconds') or 0 for r in rows) / max(1, len(rows)), 3),
            'rows': rows}


def main(argv=None):
    """``python -m kicad_fusion.autoroute.fastfail replay <out.json> <pns.json>... [--jobs N]``"""
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3 or argv[0] != 'replay':
        print(main.__doc__, file=sys.stderr)
        return 2
    jobs = int(argv[argv.index('--jobs') + 1]) if '--jobs' in argv else 8
    reports = [a for a in argv[2:] if a.endswith('.json')]
    items = [t for r in reports for t in recorded_trials(r)]
    result = replay_parallel(items, jobs)
    Path(argv[1]).write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'rows'}))
    return 0 if result['refused_but_accepted'] == 0 else 5


if __name__ == '__main__':
    import sys
    sys.exit(main())
