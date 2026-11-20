"""Routing tournament: every strategy on the same bare board, scored the same way.

Which router fits a board is a measured result, not a habit
(``skills/kicad-pcb/references/see-the-route.md``).  Each strategy starts
from the same input board in its own work folder; each result is gated by
the passes themselves and then scored on one scale -- opens, non-silk DRC,
total length, excess over the 45-degree reference, notable detours,
redundant loops, vias -- and rendered (copper without pour fills) so the
ranking can be looked at, not only read.  Budgets are generous by default
and set per strategy; rules and the gate are never relaxed.

    python -m kicad_fusion.autoroute.tournament <bare.kicad_pcb> <profile.json> <work> [strategy ...]
"""

import json
import sys
import time
import traceback
from pathlib import Path

from . import boards, campaign, pipeline, pns

# Search budgets: generous defaults, overridden by the profile's ``search``.
WIDE = {'max_variants': 200, 'max_blockers': 20}


def _budget(profile, key):
    return int(((profile or {}).get('search') or {}).get(key, WIDE[key]))


def _strategies(profile):
    # Layer directions are a per-board hypothesis, so they come only from the
    # profile (one measured board's answer is not every board's default); the
    # 'chain-directions' strategy is offered only when the profile has them.
    defaults = {k: v for k, v in profile.items() if k != 'autoroute_settings'}
    directions = dict(profile) if profile.get('autoroute_settings') else None
    strategies = {
        # General router first (its own default layer directions), then repairs.
        'chain-defaults': lambda b, w: pipeline.run(b, w, defaults),
        # General router with the layer directions set explicitly, then repairs.
        'chain-directions': (lambda b, w: pipeline.run(b, w, directions)) if directions else None,
        # KiCad's push-and-shove router alone, link by link, wide budget.
        'native-wide': lambda b, w: _native(b, w, profile),
        # The same router with a planned order (outside-in variants).
        'native-order-top': lambda b, w: _native(b, w, profile, order='top'),
        'native-order-bottom': lambda b, w: _native(b, w, profile, order='bottom'),
        'native-order-left': lambda b, w: _native(b, w, profile, order='left'),
        'native-order-right': lambda b, w: _native(b, w, profile, order='right'),
    }
    return {name: fn for name, fn in strategies.items() if fn is not None}


def planned_order(board, order):
    """Nets of the open pad pairs, in a geometric order.

    ``top``/``bottom``: the connection nearest that board edge first (the
    outer track of a bus is laid first so later ones nest inside it);
    ``left``/``right``: by the far end's position along the rows.  Which
    order fits a board is the tournament's question, not an assumption.
    """
    from ..fab import gate
    import tempfile
    pads = pns._board_pads(board)
    where = {label: (x, y) for label, _n, x, y, _l in pads}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'drc.json'
        gate.run_drc(board, path, refill_zones=True)
        drc = json.loads(path.read_text(encoding='utf-8'))
    keyed = []
    for row in pns._pad_rows(drc, pads):
        a = where.get('%s.%s' % (row['from']['reference'], row['from']['pad']))
        b = where.get('%s.%s' % (row['to']['reference'], row['to']['pad']))
        if not a or not b:
            continue
        mid_y, far_x = (a[1] + b[1]) / 2, max(a[0], b[0])
        key = {'top': mid_y, 'bottom': -mid_y, 'left': far_x, 'right': -far_x}[order]
        keyed.append((key, row['net']))
    return list(dict.fromkeys(net for _k, net in sorted(keyed)))


def _native(board, work, profile, order=None):
    out = Path(work) / 'accepted' / Path(board).name
    priority = tuple(planned_order(board, order)) if order else ()
    _code, report = pns.close(board, work, out, profile, max_variants=_budget(profile, 'max_variants'),
                              priority=priority)
    final = Path(out) if report.get('output') else Path(board)
    if report.get('output'):
        final = pipeline._carry(board, out, Path(work) / 'board')
    if boards.unconnected_count(final):
        _code, rip = pns.rip_and_route(final, Path(work) / 'ripup', Path(work) / 'ripup' / 'out' / final.name,
                                       profile, _first_open_net(final), max_blockers=_budget(profile, 'max_blockers')) \
            if _first_open_net(final) else (0, {})
        if rip.get('output'):
            final = pipeline._carry(final, rip['output']['path'], Path(work) / 'board-ripped')
    return {'output': str(final), 'opens': boards.unconnected_count(final)}


def _first_open_net(board):
    from ..fab import gate
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'drc.json'
        gate.run_drc(board, path, refill_zones=True)
        rows = json.loads(path.read_text(encoding='utf-8')).get('unconnected_items') or []
    for row in rows:
        found = [pns._PAD.search(i.get('description', '')) for i in row.get('items') or []]
        if found and all(found):
            return found[0].group(2)
    return None


def score(board, image_dir=None, name=None):
    """One scale for every candidate; renders a PNG-ready SVG when asked."""
    from ..verify import copper, route_quality
    totals = route_quality.analyze(copper.read_copper(board))['totals']
    drc_path = Path(board).with_suffix('.score-drc.json')
    drc = campaign._drc(board, drc_path)
    result = {'opens': boards.unconnected_count(board), 'non_silk': campaign.non_silk(drc),
              'track_mm': totals['track_mm'], 'excess_mm': totals['excess_mm_total'],
              'detours': totals['notable_detours'], 'loops': totals['redundant_loops'],
              'vias': totals['vias'], 'layers_mm': totals['track_mm_by_layer'],
              'sha256': campaign.sha(board)}
    if image_dir:
        from ..review import snapshot
        result['svg'] = str(snapshot.copper_svg(board, Path(image_dir) / (name + '.svg')))
    return result


def rank_key(s):
    """Completion first, then clean DRC, then copper quality."""
    return (s['opens'], s['non_silk'], s['detours'] + s['loops'], s['excess_mm'], s['vias'])


def run(board, profile, work, names=None):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    strategies = _strategies(profile)
    rows = []
    for name in names or list(strategies):
        began = time.time()
        row = {'strategy': name}
        try:
            result = strategies[name](board, work / name)
            final = Path(result['output'])
            row.update(score(final, work / 'images', name), output=str(final))
        except Exception as error:      # a crashed strategy is a result, not a stop
            row.update(error=str(error), trace=traceback.format_exc()[-1500:])
        row['seconds'] = round(time.time() - began, 1)
        rows.append(row)
        (work / 'tournament.json').write_text(json.dumps(
            {'input': str(board), 'rows': rows}, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({k: row.get(k) for k in ('strategy', 'opens', 'non_silk', 'excess_mm',
                                                     'detours', 'loops', 'vias', 'seconds', 'error')}),
              flush=True)
    ranked = sorted((r for r in rows if 'error' not in r), key=rank_key)
    summary = {'input': str(board), 'rows': rows, 'ranking': [r['strategy'] for r in ranked]}
    (work / 'tournament.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    return summary


if __name__ == '__main__':
    args = sys.argv[1:]
    if len(args) < 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        raise SystemExit(2)
    result = run(args[0], campaign.load_profile(args[1], chain=True), args[2], args[3:] or None)
    print(json.dumps({'ranking': result['ranking']}))
