"""The whole routing chain as one command: bare board in, gated board out.

Each step is an existing gated pass; this module only orders them, carries
the accepted board (with its project and libraries) from step to step, and
republishes the review after every accepted step when given a playground:

0. differential pairs named in the profile, each routed as a pair
   (``diffpair.route_pair``) -- first, while the board is bare, and before
   the bundles would route their nets as ordinary lines;
1. signal groups as bundles (``bundle.route``), then general-router passes
   on a growing pass schedule, stopping when a pass no longer lowers the
   opens (``campaign.route``);
2. contact vias for stranded pour islands (``contact_via.stitch``);
3. KiCad's own push-and-shove router for each remaining link
   (``pns.close``);
4. one rip-up per net still open (``pns.rip_and_route``);
5. route quality: redundant loops removed (``loops.remove``) and detours
   re-routed shorter with vias (``pns.shorten``);
6. length matching of the routed pairs (``tuning.match_pair``) -- last,
   because a meander is a detour the shortener would remove.

**Protected nets.**  A pair accepted in step 0 (and every net the profile
lists under ``protected_nets``) is handed to each later pass as
``protected``: not routed again, not finished single-ended, not shoved,
ripped, cut or shortened.  The passes' own filters are one line of defence;
the chain checks the outcome too (:func:`same_copper`): a step whose board
moved protected copper is not carried forward.

Nothing here judges a board otherwise: every step carries its own gate, and
a step that does not improve leaves the board as it was.  With none of the
pair keys in the profile the chain is the one it was -- same steps, same
arguments.  The measured order and its reasons are in ``docs/findings.md``.
"""

import json
import math
import shutil
from pathlib import Path

from . import AutorouteError, boards, campaign, contact_via, disk, loops, pns

PAIR_KEYS = {'nets', 'jobs'}
MATCH_KEYS = {'max_skew_mm', 'max_coupled_span_mm'}
COPPER_TOLERANCE_MM = 0.001       # a general-router round trip rounds coordinates to 1 um


def plan(profile):
    """Validate the profile's pair keys: ``{'pairs', 'jobs', 'match', 'protected'}``.

    Raises :class:`AutorouteError` before any step runs -- inside a step a
    wrong key would only show as that step failing.  ``pairs`` is
    ``[(net, partner)]`` in profile order; ``match`` is ``None`` or the
    length-matching settings, whose ``max_skew_mm`` has no default.
    """
    from . import diffpair
    pairs_cfg = profile.get('diff_pairs') or {}
    match_cfg = profile.get('length_match')
    protected = profile.get('protected_nets') or []
    if not isinstance(pairs_cfg, dict) or set(pairs_cfg) - PAIR_KEYS:
        raise AutorouteError('diff_pairs takes only: ' + ', '.join(sorted(PAIR_KEYS)))
    if not isinstance(protected, list) or not all(isinstance(n, str) and n for n in protected):
        # a bare string would otherwise be taken letter by letter
        raise AutorouteError('protected_nets is a list of net names')
    pairs = []
    for net in pairs_cfg.get('nets') or []:
        other = diffpair.partner(net) if isinstance(net, str) else None
        if other is None:
            raise AutorouteError('diff_pairs: %r has no partner by its name' % (net,))
        if any(net in pair for pair in pairs):
            raise AutorouteError('diff_pairs: %s is listed twice (name one net of each pair)' % net)
        if net in protected or other in protected:
            # already-protected copper is not the pair step's to route: the
            # chain's own guard would refuse every attempt
            raise AutorouteError('diff_pairs: %s is also in protected_nets; list a pair in one of them' % net)
        pairs.append((net, other))
    if match_cfg is not None:
        if not isinstance(match_cfg, dict) or set(match_cfg) - MATCH_KEYS:
            raise AutorouteError('length_match takes only: ' + ', '.join(sorted(MATCH_KEYS)))
        skew = match_cfg.get('max_skew_mm')
        if not isinstance(skew, (int, float)) or isinstance(skew, bool) or skew <= 0:
            raise AutorouteError('length_match needs a positive max_skew_mm; there is no default')
        span = match_cfg.get('max_coupled_span_mm', 0.0)
        if not isinstance(span, (int, float)) or isinstance(span, bool) or span < 0:
            raise AutorouteError('length_match: max_coupled_span_mm cannot be negative')
        if not pairs and not protected_pairs(protected):
            raise AutorouteError('length_match needs pairs: diff_pairs, or both nets of a pair in protected_nets')
    if (pairs or protected or match_cfg is not None) and not profile.get('protect_existing', True):
        raise AutorouteError('pairs and protected nets cannot be combined with protect_existing: false')
    return {'pairs': pairs, 'jobs': pairs_cfg.get('jobs'), 'match': match_cfg, 'protected': protected}


def check_nets(todo, board_nets):
    """Every net the profile names must be a net of the board: a misspelt
    name would otherwise protect nothing and say nothing."""
    named = [n for pair in todo['pairs'] for n in pair] + list(todo['protected'])
    missing = sorted(set(named) - set(board_nets))
    if missing:
        raise AutorouteError('the profile names nets the board does not have: ' + ', '.join(missing))


def protected_pairs(protected):
    """``[(net, partner)]`` for every pair that has both nets in ``protected``, each once."""
    from . import diffpair
    names, out = set(protected), []
    for net in protected:
        other = diffpair.partner(net)
        if other in names and (other, net) not in out:
            out.append((net, other))
    return out


def protected_copper(board, protected):
    """The wires and vias on protected nets, as plain dicts for :func:`same_copper`."""
    from ..verify import copper
    protected = set(protected)
    return [o for o in copper.read_copper(board)
            if o['kind'] in ('wire', 'via') and o.get('net') in protected]


def same_copper(before, after, tolerance=COPPER_TOLERANCE_MM):
    """Is the protected copper the same, however it is cut into segments or named?

    A general-router round trip gives every track a new uuid, may merge or
    split collinear segments and rounds coordinates to about 1 um, so neither
    uuids nor exact segment lists can be compared.  Compared instead, per net
    and layer: points along each side's wires (ends, and every half
    millimetre between) lie on wires *of the same width* on the other side
    within ``tolerance``, the total lengths agree, and the vias pair off by
    position, pad size, drill and layer.
    """
    def by_key(objects, kind):
        out = {}
        for o in objects:
            if o['kind'] == kind:
                # a via is listed once per layer it spans: the layer in the
                # key makes a changed span a difference
                out.setdefault((o.get('net'), o.get('layer')), []).append(o)
        return out

    def on_some(point, width, wires):
        for w in wires:
            if abs(w['width'] - width) > tolerance:
                continue                      # another width is another copper
            (ax, ay), (bx, by) = w['start'], w['end']
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / length2))
            if math.hypot(point[0] - ax - t * dx, point[1] - ay - t * dy) <= tolerance:
                return True
        return False

    def covered(wires, others):
        for w in wires:
            a, b = w['start'], w['end']
            pieces = max(2, int(math.dist(a, b) / 0.5) + 1)
            for k in range(pieces + 1):
                p = (a[0] + (b[0] - a[0]) * k / pieces, a[1] + (b[1] - a[1]) * k / pieces)
                if not on_some(p, w['width'], others):
                    return False
        return True

    wires_a, wires_b = by_key(before, 'wire'), by_key(after, 'wire')
    if set(wires_a) != set(wires_b):
        return False
    for key, mine in wires_a.items():
        theirs = wires_b[key]
        length = lambda ws: sum(math.dist(w['start'], w['end']) for w in ws)
        if abs(length(mine) - length(theirs)) > tolerance * (len(mine) + len(theirs)):
            return False
        if not covered(mine, theirs) or not covered(theirs, mine):
            return False
    vias_a, vias_b = by_key(before, 'via'), by_key(after, 'via')
    if set(vias_a) != set(vias_b):
        return False
    for key, mine in vias_a.items():
        left = list(vias_b[key])
        if len(left) != len(mine):
            return False
        for v in mine:
            match = next((u for u in left if math.hypot(u['x'] - v['x'], u['y'] - v['y']) <= tolerance
                          and abs((u.get('size') or 0) - (v.get('size') or 0)) <= tolerance
                          and abs((u.get('drill') or 0) - (v.get('drill') or 0)) <= tolerance), None)
            if match is None:
                return False
            left.remove(match)
    return True


def exit_code(summary):
    """The chain's exit code from its summary: 0, 5, 6 or 2 -- never 5 or 6 folded into 0.

    2 the chain stopped on low disk space, or a pair or length-matching
    step failed as tooling; 6 a length could not
    be confirmed; 5 opens remain, or a requested pair is not routed as a
    pair, is open, or is not matched; 0 otherwise.
    """
    pairs = summary.get('pairs') or []
    matches = summary.get('length_match') or []
    if summary.get('stopped'):
        return 2                                # stopped before the disk filled: tooling
    if any(p.get('status') == 'failed' for p in pairs) or any(m.get('status') == 'failed' for m in matches):
        return 2
    if any(m.get('status') == 'not_verified' for m in matches) or any(p.get('unverified') for p in pairs):
        return 6
    if summary.get('opens') or any(p.get('status') != 'coupled' for p in pairs) \
            or any(m.get('status') != 'matched' for m in matches):
        return 5
    return 0


def _carry(previous, produced, folder):
    """The accepted board beside a copy of its project and libraries."""
    from ..review.playground import copy_board_project
    folder = Path(folder)
    copy_board_project(previous, folder)
    target = folder / Path(previous).name
    shutil.copyfile(produced, target)
    return target


def _tag(net):
    return net.replace('+', 'p').replace('-', 'n').replace('/', '-')


def run(board, work, profile, publish_root=None, distro=pns.DEFAULT_DISTRO, log=print):
    """Route ``board`` through the chain; return the summary dict."""
    from ..review import playground
    todo = plan(profile)                       # bad pair keys stop here, before any step
    if todo['pairs'] or todo['protected']:
        from . import groups
        check_nets(todo, groups.pads_by_net(board))
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    current = Path(board)
    steps = []
    protected = set(todo['protected'])
    guard = {'copper': protected_copper(current, protected) if protected else []}
    last = {}
    floor_gb = disk.min_free(profile)
    stopped = {}

    def step(name, fn, *args, guarded=True, **kwargs):
        nonlocal current
        if stopped:
            # the disk ran low: no later step writes, each is listed as skipped
            steps.append({'step': name, 'verdict': 'skipped_disk_space', 'accepted': False})
            last.update(code=2, report={'verdict': 'skipped_disk_space'}, accepted=False)
            return False, stopped['opens']
        folder = work / ('%02d-%s' % (len(steps) + 1, name))
        out = folder / 'accepted' / current.name
        code, published = None, None
        try:
            disk.require_space(work, floor_gb)
            code, report = fn(current, folder, out, *args, **kwargs)
        except disk.DiskSpaceError as error:
            # not one step's verdict: every later step would hit it too.  The
            # chain stops here with the last accepted board (exit 2).
            stopped.update(error=str(error), opens=boards.unconnected_count(current))
            steps.append({'step': name, 'verdict': 'stopped_disk_space', 'accepted': False,
                          'error': str(error), 'opens': stopped['opens']})
            last.update(code=2, report={'verdict': 'stopped_disk_space', 'error': str(error)},
                        accepted=False)
            log(json.dumps(steps[-1]))
            return False, stopped['opens']
        except Exception as error:
            # One step failing (a worker timeout, a refused input) is that
            # step's verdict, not the end of the chain: the board it was given
            # stays the input of the next step (measured: a pour-stitch site
            # search timeout ended a six-layer chain after its first step).
            report = {'verdict': 'failed', 'error': '%s: %s' % (type(error).__name__,
                                                               str(error)[:300])}
        accepted = bool(report.get('output'))
        if accepted and guarded and protected:
            try:
                unchanged = same_copper(guard['copper'], protected_copper(report['output']['path'], protected))
            except Exception as error:            # an unreadable result is not carried either
                unchanged = False
                report = dict(report, error='guard: %s: %s' % (type(error).__name__, str(error)[:200]))
            if not unchanged:
                # the pass's own gate accepted it, but it moved copper it was
                # told to leave alone: the board is not carried forward
                accepted = False
                report = dict(report, verdict='protected_copper_changed')
        if accepted:
            current = _carry(current, report['output']['path'], folder / 'board')
            if publish_root:
                try:
                    playground.promote(publish_root, current, folder)
                except Exception as error:
                    # the board is routed and carried; a page that could not
                    # be updated is said, not allowed to end the chain
                    published = '%s: %s' % (type(error).__name__, str(error)[:200])
        opens = boards.unconnected_count(current)
        steps.append({'step': name, 'verdict': report.get('verdict'), 'accepted': accepted,
                      'opens': opens, **({'error': report['error']} if report.get('error') else {}),
                      **({'publish_error': published} if published else {})})
        last.update(code=code, report=report, accepted=accepted)
        log(json.dumps(steps[-1]))
        return accepted, opens

    def prot():
        """The keyword for a pass -- absent when nothing is protected, so a
        profile without pair keys calls every pass exactly as before."""
        return {'protected': sorted(protected)} if protected else {}

    opens = boards.unconnected_count(current)
    pair_rows = []
    for net, other in todo['pairs']:
        # each pair is judged against the pairs before it, then joins them
        accepted, opens = step('pair-' + _tag(net), _route_pair, net, todo['jobs'])
        row = {'net': net, 'partner': other, 'verdict': last['report'].get('verdict')}
        if accepted:
            protected.update((net, other))
            guard['copper'] = protected_copper(current, protected)
            row['status'] = 'coupled'
            if row['verdict'] == 'routed_not_verified':
                row['unverified'] = True       # routed and kept, with a gate clause not checked
        elif last['report'].get('verdict') == 'failed' or last['code'] == 2:
            row.update(status='failed', error=last['report'].get('error'))
        else:
            row['status'] = 'not_coupled'      # left to the general passes, and reported
        pair_rows.append(row)
    if opens and profile.get('bundle', True):
        # signal groups first, as a designer does: each group's nets run as
        # one parallel bundle (autoroute/bundle.py); the general passes then
        # route the rest around protected bundles
        from . import bundle
        _, opens = step('bundle', bundle.route, profile,
                        **({'exclude': sorted(protected)} if protected else {}))
    for passes in profile.get('pass_schedule', [8, 20, 50]):
        if not opens:
            break
        accepted, after = step('freerouting-%d' % passes, campaign.route,
                               dict(profile, passes=passes), **prot())
        if not accepted or after >= opens:
            opens = after
            break
        opens = after
    from . import stack
    poured = stack.ground_nets(profile, current)
    ground = poured[0] if poured else None
    if opens and ground:
        _, opens = step('stitch', contact_via.stitch, net=ground)
    if opens:
        _, opens = step('native-links', pns.close, profile, distro=distro, **prot())
    if opens:
        from ..fab import gate
        report_path = work / 'open-nets-drc.json'
        gate.run_drc(current, report_path, refill_zones=True)
        rows = json.loads(report_path.read_text(encoding='utf-8')).get('unconnected_items') or []
        nets = sorted({n for row in rows for n in pns._PAD.findall(json.dumps(row))
                       for n in [n[1]]} - protected)
        if not nets:
            # rows with no pad (a gap between two track pieces) are not the
            # rip-up's -- it reroutes pad pairs; the maze closer joins any two
            # copper ends (measured: a lone track-to-track +24V gap left open)
            from . import links
            _, opens = step('maze-links', links.close, profile, **prot())
        for net in nets:
            if not opens:
                break
            try:
                _, opens = step('ripup-' + net.replace('+', 'p').replace('/', '-'),
                                pns.rip_and_route, profile, net, distro=distro, **prot())
            except Exception as error:      # a net with no pad pair: listed, not fatal
                steps.append({'step': 'ripup-' + net, 'error': str(error)})
    step('remove-loops', loops.remove, **prot())
    step('shorten', pns.shorten, profile, distro=distro, **prot())
    match_rows = []
    if todo['match'] is not None:
        from . import tuning
        coupled = [(r['net'], r['partner']) for r in pair_rows if r['status'] == 'coupled']
        clusters = boards.net_clusters(current)
        for net, other in coupled + [p for p in protected_pairs(todo['protected']) if p not in coupled]:
            row = {'pair': [net, other]}
            if clusters.get(net) != 1 or clusters.get(other) != 1:
                # a pair with an open cannot be measured, let alone matched
                row['status'] = 'pair_open'
                match_rows.append(row)
                continue
            accepted, opens = step('tune-' + _tag(net), tuning.match_pair, todo['match']['max_skew_mm'],
                                   net=net, guarded=False,
                                   max_coupled_span_mm=todo['match'].get('max_coupled_span_mm', 0.0))
            verdict = last['report'].get('verdict')
            row['verdict'] = verdict
            if verdict in ('matched', 'already_matched'):
                row['status'] = 'matched'       # already_matched writes no board; it is still a match
            elif verdict == 'failed':
                row.update(status='failed', error=last['report'].get('error'))
            elif verdict in ('not_verified', 'matched_not_verified'):
                row['status'] = 'not_verified'
            else:
                row['status'] = 'not_matched'
            if accepted:
                guard['copper'] = protected_copper(current, protected)
            match_rows.append(row)
    summary = {'schema_version': 1, 'input': str(board), 'output': str(current),
               'opens': boards.unconnected_count(current), 'steps': steps}
    if stopped:
        summary['stopped'] = {'reason': 'disk_space', 'error': stopped['error']}
    if todo['pairs'] or protected:
        summary['pairs'] = pair_rows
        summary['protected_nets'] = sorted(protected)
    if todo['match'] is not None:
        summary['length_match'] = match_rows
    (work / 'pipeline.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    return summary


def _route_pair(board, work, out, net, jobs):
    from . import diffpair
    return diffpair.route_pair(board, work, out, net=net, jobs=jobs)
