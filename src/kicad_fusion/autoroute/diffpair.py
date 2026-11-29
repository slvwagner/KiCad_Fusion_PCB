"""Route differential pairs as pairs, through KiCad's own diff-pair router.

The adapter's ``diff_pair`` operation (``native/pns``) takes the partner net
from the board (KiCad's net-name suffix rule) and the width and gap from the
board's rules (``ImportSizes``) -- never from here, so nothing is relaxed.
Connectors rarely put a pair's far pads side by side, so the pair is routed
*coupled* from the end where its pads sit together towards a breakout point,
and each net finishes single-ended from where the coupled copper ends -- all
in one adapter call, one candidate.

The pair is built as a person builds it, click by click: one long move
commits nothing (measured).  The clicks follow a maze corridor searched with
one fat track as wide as the pair -- at the sizes the router itself reports
for this pair -- started outside the near part's pins, with a click every
``CLICK_STEP_MM`` of corridor length.

Breakout points along the line between the two ends are each a candidate.
A candidate's new dangling stubs are peeled, then it must pass the gate
(:func:`judge`): opens fall, non-silkscreen DRC does not rise, no net's
copper splits, and neither an open item nor a non-silkscreen violation is
new (a split pour can hide behind a falling total).  Among the candidates
that pass, the one with the most coupled length wins (:func:`coupling`); ties
keep the candidate order, so the result does not depend on which process
finished first.  Diff-pair shove mode is refused by the adapter (measured:
past 300 s where walkaround took 3.5 s).  The two nets may end with different
lengths; matching them is tuning's job.

    python -m kicad_fusion.autoroute.diffpair <board> <work> <out_board> [--net NAME]
"""

import json
import math
import shutil
import sys
from pathlib import Path

from . import AutorouteError, boards, campaign, stack


def partner(name):
    """The partner net name by KiCad's rule (``BOARD::MatchDpSuffix``), or ``None``.

    Scanning from the end, digits and underscores are skipped; the first other
    character must be ``+``/``-`` or ``P``/``N`` and is swapped -- so
    ``LINK_DP1`` pairs with ``LINK_DN1`` and ``D+_1`` with ``D-_1``.
    """
    swap = {'+': '-', '-': '+', 'P': 'N', 'N': 'P'}
    for i in range(len(name) - 1, -1, -1):
        ch = name[i]
        if ch in '0123456789_':
            continue
        if ch in swap:
            return name[:i] + swap[ch] + name[i + 1:]
        return None
    return None


def find_pairs(board):
    """``[(net, partner)]``: point-to-point nets (two pads each) with a partner net."""
    from .pns import _board_pads
    by_net = {}
    for label, net, x, y, layers in _board_pads(board):
        by_net.setdefault(net, []).append((label, x, y, layers))
    pairs = []
    for net in sorted(by_net):
        other = partner(net)
        if other in by_net and net < other and len(by_net[net]) == 2 and len(by_net[other]) == 2:
            pairs.append((net, other))
    return pairs, by_net


def plan(net, other, by_net, layers):
    """Orientation, layers and breakout points of one pair -- pure geometry.

    ``from`` is the end where the two nets' pads sit closest together (the
    coupled start); breakouts lie on the line from the far end's midpoint
    towards the near end's, 1, 1.5, 2 and 3 far-pad spreads out.
    """
    a, b = by_net[net], by_net[other]
    best = None
    for i in (0, 1):
        near_p = a[i]
        near_n = min(b, key=lambda r: math.hypot(r[1] - near_p[1], r[2] - near_p[2]))
        far_p, far_n = a[1 - i], [r for r in b if r is not near_n][0]
        spread_near = math.hypot(near_p[1] - near_n[1], near_p[2] - near_n[2])
        if best is None or spread_near < best[0]:
            best = (spread_near, near_p, near_n, far_p, far_n)
    _s, near_p, near_n, far_p, far_n = best
    far_mid = ((far_p[1] + far_n[1]) / 2, (far_p[2] + far_n[2]) / 2)
    near_mid = ((near_p[1] + near_n[1]) / 2, (near_p[2] + near_n[2]) / 2)
    length = math.hypot(near_mid[0] - far_mid[0], near_mid[1] - far_mid[1])
    spread = max(1.0, math.hypot(far_p[1] - far_n[1], far_p[2] - far_n[2]))
    breakouts = []
    for k in (1.0, 1.5, 2.0, 3.0):
        d = spread * k
        if length > 0 and d < length:
            t = d / length
            breakouts.append((far_mid[0] + (near_mid[0] - far_mid[0]) * t,
                              far_mid[1] + (near_mid[1] - far_mid[1]) * t))
    shared = [layer for layer in layers
              if _on(near_p[3], layer) and _on(near_n[3], layer) and _on(far_p[3], layer) and _on(far_n[3], layer)]
    return {'from': near_p[0], 'to': far_p[0], 'partner_from': near_n[0], 'partner_to': far_n[0],
            'length_mm': round(length, 3), 'far_spread_mm': round(spread, 3),
            'near_mid': near_mid, 'far_mid': far_mid,
            'layers': shared, 'breakouts': breakouts}


def _on(pad_layers, layer):
    return layer in pad_layers or '*.Cu' in pad_layers


_PAIR = '__pair__'
START_OFFSET_MM = 2.0


def router_sizes(board_path, geometry, layer, work):
    """``{'width', 'gap'}`` in mm that KiCad's router will use for this pair.

    Asked of the adapter itself (``sizes_only``: ``ImportSizes`` on the pair's
    own net -- its netclass and any custom diff-pair rule), so the corridor is
    searched and coupling is measured with the router's numbers, not with a
    guess from one netclass.  Nothing is routed.
    """
    from ..review.playground import copy_electronics
    from . import pns
    probe = Path(work) / 'sizes'
    if probe.exists():
        shutil.rmtree(probe)
    copy_electronics(Path(board_path).parent, probe)
    (rf, pf), (rt, pt) = geometry['from'].rsplit('.', 1), geometry['to'].rsplit('.', 1)
    request = probe / 'request.json'
    request.write_text(json.dumps({
        'operation': 'diff_pair', 'sizes_only': True, 'layer': layer, 'mode': 'walkaround',
        'from': {'reference': rf, 'pad': pf}, 'to': {'reference': rt, 'pad': pt}}, indent=2), encoding='utf-8')
    candidate = probe / ('candidate-' + Path(board_path).name)
    candidate.unlink(missing_ok=True)      # a stray candidate of an earlier pass, in this private copy
    _code, run = pns.route(probe / Path(board_path).name, request, candidate, probe / 'run.json')
    sizes = run.get('sizes_nm')
    if not run.get('sizes_only') or not sizes:
        raise AutorouteError('the router gave no pair sizes: %s' % (run.get('error') or 'no sizes in its report'))
    return {'width': sizes['width'] / 1e6, 'gap': sizes['gap'] / 1e6,
            'width_source': sizes.get('width_source'), 'gap_source': sizes.get('gap_source')}


def leave_box(p, toward, box):
    """Where the ray from ``p`` towards ``toward`` leaves ``box`` (x0, y0, x1, y1).

    ``p`` itself when it is not inside the box; never beyond ``toward``.
    """
    x0, y0, x1, y1 = box
    if not (x0 < p[0] < x1 and y0 < p[1] < y1):
        return p
    dx, dy = toward[0] - p[0], toward[1] - p[1]
    exits = []
    if dx:
        exits.append(((x1 if dx > 0 else x0) - p[0]) / dx)
    if dy:
        exits.append(((y1 if dy > 0 else y0) - p[1]) / dy)
    t = min([e for e in exits if e > 0] + [1.0])
    return (p[0] + dx * t, p[1] + dy * t)


def corridor(board, layer, start, end, width, gap, step=0.25, max_seconds=60, near_ref=None):
    """Centreline (mm) for the whole pair on ``layer`` from near ``start`` to near ``end``, or ``None``.

    One fat track as wide as the pair (two widths and the gap, plus the
    mitre allowance bundles measured) searched by the maze.  Both ends may be
    moved to the nearest point where the pair fits; the returned path's own
    first and last points are the ones to use.
    """
    from ..ir.sexpr import parse
    from . import maze
    rules = campaign.project_rules(board)
    fat = (width + gap) / math.cos(math.radians(22.5)) + width

    def base(w):
        return maze.Profile(track_width=w, clearance=rules['clearance'],
                            hole_clearance=rules['hole_clearance'], drill_clearance=rules['hole_to_hole'],
                            via_drill=rules['via_drill'], via_diameter=rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))
    model = maze.BoardModel(parse(Path(board).read_text(encoding='utf-8')),
                            {'Default': base(rules['track_width']), 'Pair': base(fat)},
                            class_of={_PAIR: 'Pair'})

    def clear_near(p, toward):
        # the nearest point where the whole pair fits: outwards along the
        # heading first, then turned by 45 and 90 degrees
        if model.segment_clear(_PAIR, layer, p, p, fat):
            return p
        heading = math.atan2(toward[1] - p[1], toward[0] - p[0])
        for dist in [0.5 * k for k in range(1, 21)]:
            for turn in (0, 45, -45, 90, -90):
                a = heading + math.radians(turn)
                q = (p[0] + math.cos(a) * dist, p[1] + math.sin(a) * dist)
                if model.segment_clear(_PAIR, layer, q, q, fat):
                    return q
        return None
    if near_ref:
        # a coupled pair does not fit between a header's pins (measured: 29
        # cells, enclosed); it couples outside the part, so the corridor
        # starts where the ray towards the end leaves that part's pad box
        ref_pads = [q for q in model.pads if q.label.rsplit('.', 1)[0] == near_ref]
        if ref_pads:
            margin = fat / 2 + rules['clearance']
            start = leave_box(start, end, (min(q.x for q in ref_pads) - margin, min(q.y for q in ref_pads) - margin,
                                           max(q.x for q in ref_pads) + margin, max(q.y for q in ref_pads) + margin))
    start, end = clear_near(start, end), clear_near(end, start)
    if start is None or end is None:
        return None
    route, _diag = maze.connect(model, _PAIR, [maze.Terminal(start[0], start[1], layer, None, step)],
                                [maze.Terminal(end[0], end[1], layer, None, step)],
                                step=step, max_seconds=max_seconds, layers=[layer])
    if route is None:
        return None
    pts = maze.clean_points([start] + [p for _l, path in route.paths for p in path] + [end])
    return maze.octilinear(pts, lambda p, q: model.segment_clear(_PAIR, layer, p, q, fat))


# A click every 3 mm of corridor length: corner clicks alone coupled 11 of 82
# mm (measured on a two-layer encoder pair); docs/findings.md has the rest.
CLICK_STEP_MM = 3.0
# No click closer than this to the breakout: a last short stretch did not fit
# (measured: clicks after a 0.5 mm and a 1 mm jog committed nothing).
MIN_END_MM = 2.0


def clicks_along(path, step=CLICK_STEP_MM, min_end=MIN_END_MM):
    """Points every ``step`` of length *along* ``path``, its start first.

    Every click lies on the corridor (corners are walked, not cut), neighbours
    are exactly ``step`` apart along it, and none is within ``min_end`` of the
    path's end -- the breakout, which is not a click.
    """
    total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
    out, walked, target = [path[0]], 0.0, step
    for a, b in zip(path, path[1:]):
        length = math.dist(a, b)
        while length and target <= walked + length + 1e-9 and target <= total - min_end + 1e-9:
            t = (target - walked) / length
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            target += step
        walked += length
    return out


def coupling(board, p_net, n_net, pitch, tolerance=0.02, sample=0.1):
    """``{'p_mm', 'n_mm', 'coupled_mm'}``: how much of the pair actually runs coupled.

    A sample of the P track is coupled when the nearest N track on the same
    layer lies at the pair's centre pitch (width + gap) within ``tolerance``.
    The measure behind calling a route a diff pair at all -- an op that
    connects both nets mostly single-ended would pass every gate.
    """
    from ..verify import copper
    wires = [o for o in copper.read_copper(board) if o['kind'] == 'wire']
    p = [o for o in wires if o.get('net') == p_net]
    n = [o for o in wires if o.get('net') == n_net]
    coupled = sum(coupled_part(o, n, pitch, tolerance, sample) for o in p)
    return {'p_mm': round(sum(math.dist(o['start'], o['end']) for o in p), 2),
            'n_mm': round(sum(math.dist(o['start'], o['end']) for o in n), 2),
            'coupled_mm': round(coupled, 2)}


def coupled_part(segment, others, pitch, tolerance=0.02, sample=0.1):
    """Length (mm) of one track ``segment`` that has a track of ``others`` at ``pitch`` beside it."""
    def seg_dist(q, a, b):
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / L))
        return math.hypot(q[0] - ax - t * dx, q[1] - ay - t * dy)
    a, b = tuple(segment['start']), tuple(segment['end'])
    length = math.dist(a, b)
    steps = max(1, int(length / sample))
    coupled = 0.0
    for k in range(steps):
        t = (k + 0.5) / steps
        q = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        near = min((seg_dist(q, tuple(m['start']), tuple(m['end'])) for m in others
                    if m['layer'] == segment['layer']), default=None)
        if near is not None and abs(near - pitch) <= tolerance:
            coupled += length / steps
    return coupled


OPEN_LIST_CAP = 499           # kicad-cli lists at most this many unconnected rows


def open_items(drc):
    """Multiset of the nets the DRC report's unconnected rows name, one entry per row.

    By net, not by the two items a row names: which items KiCad picks for a
    missing connection differs from run to run on an unchanged board
    (measured: ``native_ops.open_nets``), so a clause comparing them would
    refuse good candidates at random.  A new open still shows: its net's
    count rises.
    """
    from .native_ops import open_nets
    return open_nets(drc)


def open_net_names(items):
    """The net names in a multiset from :func:`open_items`."""
    return {net for key in items for net in key}


def open_counts(board, folder):
    """``{net: missing connections}`` of ``board``, uncapped, from the native check; ``None`` without it.

    The ratsnest's own per-net count: what the DRC report's unconnected list
    would give if it were not capped and its rows were repeatable.
    """
    from collections import Counter
    from . import native_ops, pns
    try:
        if pns.backend() != 'windows':
            return None
        native_ops.binary()
        if Path(folder).exists():
            shutil.rmtree(folder)
        return Counter(native_ops.check(board, folder, save=False)['open_edges'])
    except Exception:
        return None


def new_opens(base_drc, drc, entry=None, base_counts=None, counts=None):
    """The opens the candidate has and the base did not, by net; ``None`` when that cannot be read.

    From the native check's uncapped per-net counts when both are given.
    Otherwise from the two DRC lists -- unless one of them is at kicad-cli's
    cap: a capped list is a sample, nothing can be read from the difference
    of two samples, and the answer is ``None``.  The clause is then *not
    verified* (never a pass), and the entry says so (``open_list_capped``).
    """
    from collections import Counter
    if base_counts is not None and counts is not None:
        return Counter({(net,): n for net, n in (Counter(counts) - Counter(base_counts)).items()})
    if open_list_capped(base_drc) or open_list_capped(drc):
        if entry is not None:
            entry['open_list_capped'] = True
        return None
    return open_items(drc) - open_items(base_drc)


def open_list_capped(drc):
    """Is the report's unconnected list at kicad-cli's cap?  Then it is a
    sample, and "no new open" cannot be read from it."""
    return len((drc or {}).get('unconnected_items') or []) >= OPEN_LIST_CAP


def violation_items(drc):
    """Multiset of the DRC report's non-silkscreen violations: type and sorted descriptions."""
    from collections import Counter
    return Counter((str(v.get('type', '')), tuple(sorted(i.get('description', '') for i in v.get('items', []))))
                   for v in (drc or {}).get('violations') or []
                   if not str(v.get('type', '')).startswith('silk'))


def _nets_of(items):
    import re
    return {m for key in items for d in key for m in re.findall(r'\[([^\]]+)\]', d)}


def judge(state, after, new_opens, new_violations, clusters):
    """The gate's clauses for one candidate; it passes when all are true.

    Counts and multisets both: the open count must fall and the non-silk
    count must not rise, *and* no open item and no non-silk violation may be
    new -- a split pour hid behind a falling total (measured), and one
    violation fixed can hide one made.
    """
    return {'unconnected_falls': after['unconnected'] < state['unconnected'],
            'non_silk_held': after['non_silk'] <= state['non_silk'],
            'no_net_opened': not clusters['opened'] and not clusters['only_before'],
            # None: the open lists could not be compared (capped, and no
            # native count) -- not verified, which is not a pass
            'no_new_open': None if new_opens is None else not new_opens,
            'no_new_violation': not new_violations}


def pick(entries):
    """The winner among candidates: gate-passing, most coupled; ties keep the order."""
    passed = [e for e in entries if e.get('accepted')]
    return max(passed, key=lambda e: e['coupling']['coupled_mm']) if passed else None


def verdict_of(clauses):
    """``(accepted, unverified)``: accepted when no clause is false; the clauses that are ``None``."""
    return (all(v is not False for v in clauses.values()),
            sorted(k for k, v in clauses.items() if v is None))


def outcome(entries, won, tooling_failure):
    """``(exit_code, verdict)``: 0 routed, 6 routed with a clause not verified, 5 nothing
    passed, 2 when no trial reached the router."""
    if won and won.get('unverified'):
        return 6, 'routed_not_verified'
    if won:
        return 0, 'routed'
    if entries and all(tooling_failure(e) for e in entries):
        return 2, 'tooling_failure'
    return 5, 'no_candidate_passed'


def route_pair(board_path, work, out_board, net=None, jobs=None):
    """Route one differential pair (``net`` or the first found); ``(code, report)``.

    0 = a gated candidate was kept and written to ``out_board``; 5 = no
    candidate passed (a finding); 2 = no trial reached the router (tooling).
    """
    from concurrent.futures import ThreadPoolExecutor
    from ..review.playground import copy_electronics
    from ..verify import copper as copper_reader
    from . import pns
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the input board is never written')
    pairs, by_net = find_pairs(board_path)
    if net:
        pairs = [p for p in pairs if net in p]
    if not pairs:
        raise AutorouteError('no point-to-point differential pair' + (' with net ' + net if net else ''))
    p_net, n_net = pairs[0]
    geometry = plan(p_net, n_net, by_net, stack.copper_layers(board_path))
    work.mkdir(parents=True, exist_ok=True)
    state, base_drc = pns._measure(board_path)
    base_violations = violation_items(base_drc)
    base_counts = open_counts(board_path, work / 'opens-base')
    existing = {o['uuid'] for o in copper_reader.read_copper(board_path)
                if o['kind'] in ('wire', 'via') and o.get('uuid')}
    poured = set(stack.poured_nets(board_path))
    before_clusters = boards.net_clusters(board_path)
    report = {'schema_version': 1, 'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'pair': [p_net, n_net], 'plan': geometry, 'before': state, 'tries': []}
    variants = [(layer, xy) for layer in geometry['layers'] for xy in geometry['breakouts']]
    if not variants:
        report['verdict'] = 'no_variant'
        (work / 'diffpair.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return 5, report
    sizes = router_sizes(board_path, geometry, geometry['layers'][0], work)
    report['sizes_mm'] = sizes
    pitch = sizes['width'] + sizes['gap']

    def corridor_for(layer, xy):
        # the corridor starts just outside the near pads, towards the breakout
        nx, ny = geometry['near_mid']
        dx, dy = xy[0] - nx, xy[1] - ny
        norm = math.hypot(dx, dy) or 1.0
        start = (nx + dx / norm * START_OFFSET_MM, ny + dy / norm * START_OFFSET_MM)
        return corridor(board_path, layer, start, xy, sizes['width'], sizes['gap'],
                        near_ref=geometry['from'].rsplit('.', 1)[0])

    # One after another: the maze is pure Python, and threads sharing the
    # interpreter each got a fraction of the time budget (measured: every
    # corridor ran out in parallel, every one was found in sequence).
    paths = [corridor_for(layer, xy) for layer, xy in variants]

    def trial(index, layer, xy, path):
        trial_dir = work / ('try-%02d' % index)
        copy_electronics(board_path.parent, trial_dir)
        candidate = trial_dir / ('candidate-' + board_path.name)
        shutil.copyfile(board_path.with_suffix('.kicad_pro'), candidate.with_suffix('.kicad_pro'))
        (rf, pf), (rt, pt) = geometry['from'].rsplit('.', 1), geometry['to'].rsplit('.', 1)
        entry = {'trial': trial_dir.name, 'layer': layer, 'breakout_mm': [round(xy[0], 3), round(xy[1], 3)]}
        if path is None:
            return dict(entry, exit=3, failure='no corridor for the whole pair')
        # the corridor's own end: the search may have moved the planned
        # breakout to the nearest point where the pair fits
        end = path[-1]
        clicks = [[int(round(x * 1e6)), int(round(y * 1e6))] for x, y in clicks_along(path)]
        request = trial_dir / 'request.json'
        request.write_text(json.dumps({
            'operation': 'diff_pair', 'from': {'reference': rf, 'pad': pf}, 'to': {'reference': rt, 'pad': pt},
            'layer': layer, 'mode': 'walkaround', 'movable_nets': [],
            'waypoints_nm': clicks,
            'end_at_nm': [int(round(end[0] * 1e6)), int(round(end[1] * 1e6))]}, indent=2), encoding='utf-8')
        code, run = pns.route(trial_dir / board_path.name, request, candidate, trial_dir / 'run.json')
        entry.update(exit=code, corridor_end_mm=[round(end[0], 3), round(end[1], 3)],
                     sizes_nm=run.get('sizes_nm'), legs=run.get('legs'), clicks=len(clicks),
                     committed_clicks=run.get('committed_clicks'), skipped_clicks=run.get('skipped_clicks'),
                     breakout_fixed=run.get('breakout_fixed'),
                     failure=run.get('failure_reason') or run.get('error'))
        if code == 0 and candidate.is_file():
            # coupled copper can run past where a leg joins it; peel new stubs
            # from the geometry as campaign.route does -- copper that was on
            # the board before is never touched
            entry['peel'] = boards.peel_dangling(candidate, candidate, keep=existing)
            after, drc = pns._measure(candidate)
            new = new_opens(base_drc, drc, entry, base_counts, open_counts(candidate, trial_dir / 'opens'))
            if new and poured and all(n in poured for n in open_net_names(new)):
                # the pair cut a pour into islands (measured: a zone-to-zone
                # open after the pair crossed a pour); re-stitch it with gated
                # contact vias, as pns.close does, and judge that board
                from . import contact_via
                stitched = trial_dir / 'stitched' / candidate.name
                copy_electronics(trial_dir, stitched.parent)
                _c, st = contact_via.stitch.__wrapped__(candidate, trial_dir / 'stitch', stitched,
                                                         net=sorted(open_net_names(new))[0])
                entry['stitch'] = {'kept_vias': st.get('kept_vias'), 'verdict': st.get('verdict')}
                if st.get('kept_vias') and stitched.is_file():
                    candidate = stitched
                    after, drc = pns._measure(candidate)
                    new = new_opens(base_drc, drc, entry, base_counts,
                                    open_counts(candidate, trial_dir / 'opens-stitched'))
            new_violations = violation_items(drc) - base_violations
            clusters = boards.clusters_differ(before_clusters, boards.net_clusters(candidate))
            clauses = judge(state, after, new, new_violations, clusters)
            # everything below is about the board that was judged
            accepted, unverified = verdict_of(clauses)
            entry.update(after=after, clauses=clauses, accepted=accepted, unverified=unverified,
                         coupling=coupling(candidate, p_net, n_net, pitch),
                         new_opens=[list(k) for k in (new or {})][:5],
                         new_violations=[[k[0]] + list(k[1]) for k in new_violations.elements()][:5],
                         board=str(candidate), sha256=campaign.sha(candidate))
        return entry
    with ThreadPoolExecutor(max_workers=jobs or pns.parallel_jobs({})) as pool:
        entries = list(pool.map(lambda a: trial(*a),
                                [(i + 1, l, xy, path) for i, ((l, xy), path) in enumerate(zip(variants, paths))]))
    report['tries'] = entries
    won = pick(entries)
    if won:
        campaign.write_output(Path(won['board']), out_board)
        report['kept'] = won['trial']
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    code, report['verdict'] = outcome(entries, won, pns.tooling_failure)
    (work / 'diffpair.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return code, report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    net = None
    if '--net' in argv:
        at = argv.index('--net')
        if at + 1 >= len(argv):
            print(__doc__.strip().splitlines()[-1], file=sys.stderr)
            return 2
        net = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    try:
        code, report = route_pair(argv[0], argv[1], argv[2], net)
    except Exception as error:                       # tooling: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2
    print(json.dumps({k: report.get(k) for k in ('pair', 'verdict', 'kept', 'before', 'sizes_mm')}, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())
