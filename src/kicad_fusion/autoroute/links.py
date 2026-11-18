"""Close the last open links one at a time with the short-link maze, each gated.

The repository-side form of the trial's single-link closer (archived,
hash-pinned: ``vendor/trial-tooling-20261102.zip``, ``files/place3/
enc_link.py``; see ``vendor/PROVENANCE.md``), generalized from one named net
to every open row of the engine's own DRC report.  Its measured laws are
kept: a through-hole pad seeds on the layer the route will use, so both
faces are tried; narrow corridors are invisible at the coarse raster, so a
finer grid is tried next (``docs/findings.md``: the general router stalls,
the last opens close on short-link work).

Each candidate is judged like a routing pass -- the engine's unconnected
count strictly falls, non-silk DRC objects do not rise, no net's copper
clusters open -- and only an accepted link becomes the next input.  Net
widths come from the routing profile (power nets) and the board's project
rules; nothing here relaxes a rule.  The input is never written.
"""

import json
import math
import shutil
from pathlib import Path

from . import AutorouteError, boards, campaign, maze
from .. import telemetry

def _seeds(layers):
    """Every copper layer at the default grid, then every layer at a fine grid.

    The layers are the board's own (``stack.copper_layers``); a two-layer list
    was hard-coded before, which a multi-layer board would never get past.
    """
    return [(layer, None) for layer in layers] + [(layer, 0.1) for layer in layers]


@telemetry.routing_pass('autoroute.maze_links')
def close(board_path, work, out_board, profile, max_seconds=300.0):
    """Gate-accept maze links for every open pair; return ``(code, report)``."""
    from ..ir.sexpr import dumps, parse
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the linked board must not overwrite its input')
    rules = campaign.project_rules(board_path)
    from . import stack
    layers = stack.copper_layers(board_path)
    power = set(profile.get('power_nets') or [])
    power_width = float(profile.get('power_width_mm') or rules['track_width'])
    profiles = {name: maze.Profile(track_width=width, clearance=rules['clearance'],
                                   hole_clearance=rules['hole_clearance'],
                                   drill_clearance=rules['hole_to_hole'],
                                   via_drill=rules['via_drill'],
                                   via_diameter=rules['via_diameter'])
                for name, width in (('Default', rules['track_width']), ('Power', power_width))}
    class_of = {n: 'Power' for n in power}
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, drc = _measure(current, current.parent / 'drc.json')
    report = {'schema_version': 1, 'rules': rules, 'profile': profile,
              'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'baseline': state, 'links': []}
    for row in _open_rows(drc):
        tree = parse(current.read_text(encoding='utf-8'))
        model = maze.BoardModel(tree, profiles, class_of=class_of)
        net = row['net']
        width = model.profile_of(net).track_width
        a, b = (_terminal(model, net, p, layers) for p in row['ends'])
        attempt = {'net': net, 'ends': row['ends'], 'tries': []}
        route = None
        for layer, step in _seeds(layers):
            starts = [_seeded(a, layer)]
            ends = [_seeded(b, layer)]
            route, diag = maze.connect(model, net, starts, ends, step=step, max_seconds=max_seconds)
            attempt['tries'].append({'seed': layer, 'step': step, 'result': diag.get('result')})
            if route is not None:
                break
        if route is None:
            attempt['accepted'] = False
            report['links'].append(attempt)
            continue
        trial = work / ('link-%02d' % len(report['links'])) / board_path.name
        copy_electronics(current.parent, trial.parent)
        model.write_route(tree, route, net, width)
        trial.write_text(dumps(tree) + '\n', encoding='utf-8')
        after, _ = _measure(trial, trial.parent / 'drc.json')
        clusters = boards.clusters_differ(boards.net_clusters(current), boards.net_clusters(trial))
        clauses = {'unconnected_falls': after['unconnected'] < state['unconnected'],
                   'non_silk_held': after['non_silk'] <= state['non_silk'],
                   'no_net_opened': not clusters['opened'] and not clusters['only_before']}
        attempt.update(after=after, clauses=clauses, accepted=all(clauses.values()),
                       vias=len(route.vias), board=str(trial), sha256=campaign.sha(trial))
        report['links'].append(attempt)
        if attempt['accepted']:
            current, state = trial, after
    report['final'] = state
    kept = sum(1 for link in report['links'] if link.get('accepted'))
    report['kept_links'] = kept
    if kept:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = ('complete' if not state['unconnected'] else
                         'improved' if kept else 'no_link_closed')
    (work / 'links.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                     encoding='utf-8')
    return (0 if not state['unconnected'] else 5), report


def _open_rows(drc):
    """Open pairs from the DRC report; zone rows are the stitcher's, not the maze's."""
    import re
    rows = []
    for row in drc.get('unconnected_items') or []:
        items = row.get('items') or []
        if len(items) != 2 or any(i.get('description', '').startswith('Zone ') for i in items):
            continue
        nets = {n for i in items for n in re.findall(r'\[([^\]]+)\]', i.get('description', ''))}
        if len(nets) != 1:
            continue
        rows.append({'net': nets.pop(), 'ends': [
            {'x': i['pos']['x'], 'y': i['pos']['y'], 'description': i['description']}
            for i in items]})
    return rows


def _terminal(model, net, end, layers=('F.Cu', 'B.Cu')):
    """The end as maze copper: its pad when one sits there, else a bare point."""
    # The end's layer is the one the engine names in its description ("on
    # In2.Cu"); a pad on one layer only is on that layer.
    named = [l for l in layers if 'on ' + l in end['description']]
    layer = named[0] if named else layers[-1]
    pads = [p for p in model.pads if p.net == net
            and math.hypot(p.x - end['x'], p.y - end['y']) < 0.05]
    if pads:
        pad = pads[0]
        own = [l for l in layers if l in pad.layers]
        if own and '*.Cu' not in pad.layers and layer not in own:
            layer = own[0]
        return maze.Terminal(pad.x, pad.y, layer, pad)
    return maze.Terminal(end['x'], end['y'], layer, None,
                         model.profile_of(net).track_width / 2)


def _seeded(terminal, layer):
    """A through-hole pad reaches both faces, so it seeds on ``layer``; an SMD
    pad or a track end only exists on its own layer."""
    if terminal.pad is not None and terminal.pad.drill_r:
        return maze.Terminal(terminal.x, terminal.y, layer, terminal.pad, terminal.radius)
    return terminal


def _measure(board, drc_path):
    verdict = boards.verify(board)
    drc = campaign._drc(board, drc_path)
    return ({'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
             'drc_objects': len(drc.get('violations') or [])}, drc)
