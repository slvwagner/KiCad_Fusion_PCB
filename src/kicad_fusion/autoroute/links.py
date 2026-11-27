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

#: The retry grid is the net's own grid divided by this; a fixed 0.1 mm retry equalled the
#: default grid and retried nothing.
FINE_GRID_DIVISOR = 2


def _seeds(layers, grid_step):
    """Every copper layer at the net's grid, then every layer at a finer grid.

    The layers are the board's own (``stack.copper_layers``); a two-layer list
    was hard-coded before, which a multi-layer board would never get past.
    ``grid_step`` is the net's profile grid; the retry runs at a fraction of it.
    """
    fine = grid_step / FINE_GRID_DIVISOR
    return [(layer, None) for layer in layers] + [(layer, fine) for layer in layers]


@telemetry.routing_pass('autoroute.maze_links')
def close(board_path, work, out_board, profile, max_seconds=300.0, protected=()):
    """Gate-accept maze links for every open pair; return ``(code, report)``.

    ``protected`` -- nets whose open rows are left open (a differential pair
    is not finished single-ended); each is listed as skipped.
    """
    from ..ir.sexpr import dumps, parse
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the linked board must not overwrite its input')
    rules = campaign.project_rules(board_path)
    from . import stack
    layers = stack.copper_layers(board_path)
    ground = set(stack.ground_nets(profile, board_path))
    corridor = campaign.spoke_corridor(board_path, ground, rules['clearance'])['margin_mm']
    power = set(profile.get('power_nets') or [])
    power_width = campaign.power_width(profile, rules)
    # one profile per netclass in use (campaign.net_classes), power nets only widened
    profiles, class_of = campaign.class_profiles(board_path, rules, power, power_width)
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, drc = _measure(current, current.parent / 'drc.json')
    report = {'schema_version': 1, 'rules': rules, 'profile': profile,
              'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'baseline': state, 'links': []}
    protected = set(protected)
    for row in _open_rows(drc):
        if row['net'] in protected:
            report['links'].append({'net': row['net'], 'skipped': 'protected'})
            continue
        tree = parse(current.read_text(encoding='utf-8'))
        model = maze.BoardModel(tree, profiles, class_of=class_of)
        net = row['net']
        if net not in ground:
            model.keepouts.extend(spoke_rings(model, ground, corridor))
        width = model.profile_of(net).track_width
        a, b = (_terminal(model, net, p, layers) for p in row['ends'])
        alt_a, alt_b = (_nearby_pads(model, net, p, layers) + _side_copper(model, net, p)
                        for p in row['ends'])
        attempt = {'net': net, 'ends': row['ends'], 'tries': []}
        route = None
        for layer, step in _seeds(layers, model.profile_of(net).grid_step):
            starts = [_seeded(a, layer)] + alt_a
            ends = [_seeded(b, layer)] + alt_b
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
        after, trial_drc = _measure(trial, trial.parent / 'drc.json')
        clusters = boards.clusters_differ(boards.net_clusters(current), boards.net_clusters(trial))
        if after['unconnected'] >= state['unconnected'] and net in clusters['closed']                 and ground and _pour_rows(trial_drc, ground):
            # The link closed its gap but cut a pour into a stranded piece --
            # the move a designer finishes with a stitching via (measured: a
            # +24V link split the bottom GND pour; the hand fix added a GND
            # via).  Re-stitch with gated contact vias and judge the combined
            # move, as the native link pass does.
            from . import contact_via
            stitched = trial.parent / 'stitched' / trial.name
            copy_electronics(trial.parent, stitched.parent)
            _code, stitch = contact_via.stitch.__wrapped__(
                trial, trial.parent / 'stitch', stitched, net=sorted(_pour_rows(trial_drc, ground))[0])
            attempt['stitch'] = {'kept_vias': stitch['kept_vias'], 'verdict': stitch['verdict']}
            if stitch['kept_vias']:
                trial = stitched
                after, _ = _measure(trial, trial.parent / 'drc.json')
                clusters = boards.clusters_differ(boards.net_clusters(current),
                                                  boards.net_clusters(trial))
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
        campaign.write_output(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = ('complete' if not state['unconnected'] else
                         'improved' if kept else 'no_link_closed')
    (work / 'links.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                     encoding='utf-8')
    return (0 if not state['unconnected'] else 5), report


def spoke_rings(model, ground, margin_mm, steps=16):
    """No-track, no-via rings around every drilled pad of a poured net.

    A track or via that passes inside a ground pad's spoke corridor cuts its
    thermal spokes off the pour: the engine reports a starved thermal and the
    gate refuses the link (measured: a maze link past a connector's GND pin
    left "1 spoke connected to isolated island").  The general-router pass
    already keeps this corridor (``dsn_keepouts.ground_pad_rings``, the same
    ``thermal_gap + min_thickness + clearance`` law); these are its maze
    form.  Not a rule: a keepout the search respects, nothing in the board.
    """
    rings = []
    for pad in model.pads:
        if pad.net not in ground or pad.drill_r <= 0 or margin_mm <= 0:
            continue
        # circumscribed: the polygon's edges touch the circle, so the whole corridor is kept out
        r = (max(pad.size_x, pad.size_y) / 2 + margin_mm) / math.cos(math.pi / steps)
        poly = tuple((pad.x + r * math.cos(2 * math.pi * i / steps),
                      pad.y + r * math.sin(2 * math.pi * i / steps)) for i in range(steps))
        rings.append(maze.Keepout(layers=frozenset(), polygons=(poly,),
                                  no_tracks=True, no_vias=True))
    return rings


def _pour_rows(drc, ground):
    """Poured nets whose fill is reported split (zone-to-zone open rows)."""
    import re
    nets = set()
    for row in drc.get('unconnected_items') or []:
        for item in row.get('items') or []:
            m = re.match(r'Zone \[([^\]]+)\]', item.get('description', ''))
            if m and m.group(1) in ground:
                nets.add(m.group(1))
    return nets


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


def _nearby_pads(model, net, end, layers, reach_mm=3.0):
    """Same-net pads near a *track* end, as extra terminals (every layer they are on).

    DRC names the nearest copper of each side, often a track corner beside the
    pad.  Aiming only at that corner made the maze drop a via next to a
    connector and cut the pour around its ground pin (measured: a starved
    thermal); the hand fix ended on the pad itself.  The pad is the same
    side's copper, so reaching it closes the same gap -- the gate still judges.
    A pad end needs no alternative.
    """
    if 'pad ' in end['description'].lower():
        return []
    out = []
    for pad in model.pads:
        if pad.net != net or math.hypot(pad.x - end['x'], pad.y - end['y']) > reach_mm:
            continue
        for layer in layers:
            if layer in pad.layers or '*.Cu' in pad.layers:
                out.append(maze.Terminal(pad.x, pad.y, layer, pad))
    return out


def _side_copper(model, net, end, spacing_mm=1.0, limit=80):
    """Points along the tracks connected to an open end, as extra terminals.

    The hand fix of a stalled board tapped the existing track part-way along
    (a T-junction), not the point DRC named nor a pad -- the corridor was
    there, not at the end.  The side's copper is found geometrically: the
    net's tracks joined end to end (and through via sites), starting from the
    track the end lies on.  Any point of it closes the same gap; the gate
    still judges the board.
    """
    tracks = [t for t in model.tracks if t.net == net]
    if not tracks:
        return []
    key = lambda p: (round(p[0], 3), round(p[1], 3))
    start = [i for i, t in enumerate(tracks)
             if maze._seg_point(t.a, t.b, (end['x'], end['y'])) <= t.width / 2 + 0.01]
    if not start:
        return []
    by_point = {}
    for i, t in enumerate(tracks):
        for p in (t.a, t.b):
            by_point.setdefault(key(p), []).append(i)
    seen, todo = set(start), list(start)
    while todo:
        t = tracks[todo.pop()]
        for p in (t.a, t.b):
            for j in by_point.get(key(p), []):
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
    out = []
    for i in sorted(seen):
        t = tracks[i]
        length = math.dist(t.a, t.b)
        n = max(1, int(length / spacing_mm))
        for k in range(n + 1):
            f = k / n
            out.append(maze.Terminal(t.a[0] + (t.b[0] - t.a[0]) * f,
                                     t.a[1] + (t.b[1] - t.a[1]) * f, t.layer, None, t.width / 2))
            if len(out) >= limit:
                return out
    return out


def _seeded(terminal, layer):
    """A through-hole pad reaches both faces, so it seeds on ``layer``; an SMD
    pad or a track end only exists on its own layer."""
    if terminal.pad is not None and terminal.pad.drill_r:
        return maze.Terminal(terminal.x, terminal.y, layer, terminal.pad, terminal.radius)
    return terminal


def _measure(board, drc_path):
    verdict = boards.refill_and_count(board)
    drc = campaign._drc(board, drc_path)
    return ({'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
             'drc_objects': len(drc.get('violations') or [])}, drc)
