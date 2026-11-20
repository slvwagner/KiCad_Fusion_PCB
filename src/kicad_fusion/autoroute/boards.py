"""Board-side operations for the autorouter bridge, run through the engine.

The host interpreter never imports pcbnew: each operation is spawned as
``worker.py`` under KiCad's bundled python (``env.kicad_python()``), the same
way the rest of the package reaches the engine through subprocesses, and its
result comes back as a JSON file -- stdout is unusable for this because pcbnew
prints SWIG teardown noise at interpreter exit.  A worker failure (exit 3 with
its message on stderr) is raised as :class:`AutorouteError` with the message
attached; nothing half-done is presented as done.

Nothing here hardcodes a board: pin counts, layer identities, net widths and
netclasses are all read from the board actually in hand.  Where the source
scripts baked in one installation's ``kicad-cli`` path, this port resolves the
CLI through :mod:`kicad_fusion.env` (or takes it as ``cli``).

Adapted from a measured pipeline; see vendor/PROVENANCE.md.
"""

import collections
import json
import math
import subprocess
import tempfile
from pathlib import Path

from .. import env
from ..fab import gate as gate_module
from . import AutorouteError
from . import dsn as dsn_module
from .ses import PATH as SES_PATH
from .text import matching_paren

WORKER = Path(__file__).with_name('worker.py')


def _run_worker(op, *args, timeout=900):
    """Run the worker under KiCad's python; return its JSON result.

    The result travels by file, not stdout, because the engine's interpreter
    ends by printing teardown warnings that would corrupt a streamed answer.
    """
    with tempfile.TemporaryDirectory() as tmp:
        result_path = Path(tmp) / 'result.json'
        command = [str(env.kicad_python()), '-I', '-X', 'utf8', str(WORKER), op,
                   '--result', str(result_path)] + [str(arg) for arg in args]
        # A hidden child that hits an OS error box (critical error, fault,
        # "cannot open file") waits on it forever, using no CPU -- measured on
        # a six-layer board's session import, intermittently.  The box is
        # suppressed so the child fails and says so instead.
        run = env.run_hidden(command, timeout=timeout, crash_dialogs_suppressed=True)
        if run.returncode != 0:
            # An engine crash can leave stderr empty (a hard abort carries
            # nothing through the pipe); an empty message taught nothing and
            # hid the diagnosis -- stdout's tail is the next evidence, and
            # the exit code always reports.
            detail = run.stderr.strip() or run.stdout.strip()[-2000:]
            raise AutorouteError(
                f'autoroute worker {op} failed with exit {run.returncode}: '
                f'{detail or "(no engine output)"}')
        if not result_path.is_file():
            raise AutorouteError(f'autoroute worker {op} wrote no result')
        return json.loads(result_path.read_text(encoding='utf-8'))


def unconnected_count(board_path):
    """The engine's uncapped unconnected count -- the number that moves.

    Not the DRC report's ``unconnected_items`` list: that list is capped and
    reshuffles (see ``fab.gate``'s cap flags), so a count read from it can sit
    unchanged across a real reconnection.
    """
    return _run_worker('unconnected', board_path)['unconnected']


def refill_and_count(board_path):
    """Refill the pours against rebuilt connectivity, save, and count the opens.

    The worker half of :func:`verify`, without its DRC run.  Every routing
    gate runs its own DRC with a refill straight afterwards and took only the
    open count from ``verify`` -- so that first DRC was computed and thrown
    away on every check (measured: 4.0 of 14.8 s per check on a six-layer
    board, 1.5 of 5.5 s on a two-layer one).  Returns ``{'unconnected': n}``.
    """
    return _run_worker('verify', board_path)


def verify(board_path):
    """Refill and re-measure a candidate in place, with its DRC.

    No routing gate calls this any more: they call :func:`refill_and_count`
    and run their own DRC with a refill.  Kept for callers that want both
    numbers from one call.

    Two steps, one truth: the worker refills pours against rebuilt
    connectivity and saves the board (a fill computed from stale
    connectivity lies about joins), then kicad-cli's own DRC counts the
    violations on the refilled file.  Returns
    {'unconnected': int, 'drc_objects': int}.
    """
    import tempfile
    verdict = _run_worker('verify', board_path)
    from ..fab import gate
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / 'drc.json'
        gate.run_drc(board_path, report_path)
        doc = json.loads(report_path.read_text(encoding='utf-8'))             if report_path.is_file() else {}
    verdict['drc_objects'] = len(doc.get('violations') or [])
    return verdict


def export_dsn(board_path, out, tolerance_mm=0.01):
    """Export a board to Specctra DSN, then prove what the router was given.

    The DSN is the router's whole world: a truncated export routes a different,
    smaller problem and reports success over it.  So the export is verified
    against the board in hand -- pin counts, and per-layer copper length (the
    board's *own* layer names supply the mapping; nothing is assumed).  Wires
    in a DSN merge collinear tracks into polylines, so the comparison is
    length, not count.

    Raises :class:`AutorouteError` when the export is refused, when a board
    with netted pads exports zero nets/pins, or when any layer's copper length
    moves more than ``tolerance_mm``.  Returns the measured stats.
    """
    stats = _run_worker('stats', board_path)
    _run_worker('export', board_path, out)
    text = Path(out).read_text(encoding='utf-8')

    net_blocks = list(dsn_module.NET_WITH_PINS.finditer(text))
    pins = 0
    for match in net_blocks:
        block = match.group(0)
        block = block[block.index('(pins') + len('(pins'):-2]
        pins += len(block.split())
    stats['dsn_nets'] = len(net_blocks)
    stats['dsn_pins'] = pins
    if stats['netted_pads'] > 0 and (not net_blocks or not pins):
        raise AutorouteError(
            f'board has {stats["netted_pads"]} netted pads but the DSN holds '
            f'{len(net_blocks)} nets / {pins} pins -- the export is truncated, '
            f'not clean')

    # Per-layer copper: only the (wiring ...) section counts -- the outline and
    # keepouts are (path ...) shapes too, on non-copper layer tokens.  DSN
    # lengths are in micrometres.
    dsn_length = collections.Counter()
    wiring_at = text.find('(wiring')
    if wiring_at >= 0:
        wiring = text[wiring_at:matching_paren(text, wiring_at)]
        for match in SES_PATH.finditer(wiring):
            layer = match.group(1) if match.group(1) is not None else \
                match.group(2)
            nums = [float(v) for v in match.group(4).split()]
            pts = list(zip(nums[0::2], nums[1::2]))
            dsn_length[layer] += sum(
                math.hypot(b[0] - a[0], b[1] - a[1])
                for a, b in zip(pts, pts[1:])) / 1000.0
    drift = {}
    board_length = stats['copper_mm_by_layer']
    for layer in set(board_length) | set(dsn_length):
        delta = abs(board_length.get(layer, 0.0) - dsn_length.get(layer, 0.0))
        if delta > tolerance_mm:
            drift[layer] = {'board_mm': board_length.get(layer, 0.0),
                            'dsn_mm': dsn_length.get(layer, 0.0)}
    if drift:
        raise AutorouteError(f'DSN copper does not match the board: {drift}')
    return stats


def import_ses(board_path, ses_path, out):
    """Bring a session's routing back into the board -- or fail, never half-save.

    The source script printed ``ImportSpecctraSES: False``, saved the partially
    imported board as the next stage's input, and exited 0.  Here a refused
    import raises before anything is written: a stage that did not import is a
    stage that did not happen, and the previous board stays the input.

    Zones are refilled *after* ``BuildConnectivity()``: the filler works from
    the connectivity it is given, and filling from what the board held at load
    pours the old layout over the new copper (measured: 168 false "new copper
    against filled zone" findings from one such fill).

    Returns before/after track and via counts -- measured numbers, so the
    caller compares copper instead of trusting the log.
    """
    # The refill after import grows with the pours: a six-layer board with 488
    # zones outran a flat 15-minute limit (measured).  The limit scales; the
    # worker reports how long the import and the refill each took.
    board = Path(board_path)
    # count zone *nodes*, not the substring: every pad's (zone_connect ...)
    # also contains "(zone" (measured: the limit came out in hours)
    import re
    zones = len(re.findall(r'\(zone[\s\n]', board.read_text(encoding='utf-8'))) \
        if board.is_file() else 0
    # The import normally takes ~10 s on a 505-zone board, but it can hang
    # without using CPU (measured: one of five identical runs, never in four
    # parallel probes or a hidden launch).  A tight limit plus a retry turns
    # a hang into minutes, not hours.
    limit = 120 + 0.5 * zones
    for attempt in range(3):
        try:
            return _run_worker('import', board_path, ses_path, out, timeout=limit)
        except subprocess.TimeoutExpired:
            if attempt == 2:
                raise


def net_clusters(board_path):
    """net name -> number of separate copper clusters the engine sees.

    A net with one cluster is connected; a net with three needs two more joins.
    Walking the engine's own connectivity groups tracks T-junctions and pads
    inside a zone the same way KiCad does -- a coordinate comparison cannot.
    """
    return _run_worker('clusters', board_path)['clusters']


def cluster_members(board_path):
    """net name -> list of pad groups (``"REF.N"`` labels) the engine sees joined.

    Same walk as :func:`net_clusters`; the groups say *which* pads are apart,
    so a link pass can aim at a pad in another group instead of guessing.
    """
    return _run_worker('clusters', board_path, 'members')['members']


def clusters_differ(before, after):
    """Compare two :func:`net_clusters` maps, symmetrically.

    The source computed one direction with ``before.get(n, 0)`` and the other
    with ``after.get(n, 1)``: a net present in only one map was reported as a
    loss of zero on one side and a gain of one on the other.  Here nets present
    on one side only are named outright, and the deltas use one convention.
    """
    keys = set(before) | set(after)
    closed = {n: before[n] - after[n] for n in keys
              if n in before and n in after and after[n] < before[n]}
    opened = {n: after[n] - before[n] for n in keys
              if n in before and n in after and after[n] > before[n]}
    return {
        'closed': closed,
        'opened': opened,
        'only_before': sorted(set(before) - set(after)),
        'only_after': sorted(set(after) - set(before)),
        'joins_needed_before': sum(c - 1 for c in before.values()),
        'joins_needed_after': sum(c - 1 for c in after.values()),
    }


def strip_copper(board_path, out, keep_pours=False):
    """Delete every track and via -- and every copper pour unless
    ``keep_pours`` -- leaving the bare board a route starts from.

    Pads, footprint geometry, board art and rule areas (keepouts) are left in
    place: pads carry the netlist the router must satisfy, and a keepout is a
    constraint rather than copper.  ``keep_pours`` keeps the pour outlines
    unfilled: the pour plan is design intent that precedes routing, and only
    a refill against rebuilt connectivity may claim what it joins.

    ``after`` is measured, not asserted: a second engine process reads the
    saved board back (``stats``), so "the board is bare" is the engine's own
    census of the written file.  ``out`` must differ from ``board_path``: the
    source board is the bound input of the trial and is never overwritten.
    """
    board_path, out = str(board_path), str(out)
    if Path(board_path).resolve() == Path(out).resolve():
        raise AutorouteError('strip_copper refuses to overwrite its input')
    report = _run_worker('strip-copper', board_path, out,
                         'keep-pours' if keep_pours else 'all')
    stats = _run_worker('stats', out)
    report['after'] = {key: stats[key] for key in
                       ('tracks', 'vias', 'zones', 'netted_pads', 'footprints', 'pads')}
    report['unconnected'] = stats['unconnected']
    if report['after']['tracks'] or report['after']['vias']:
        raise AutorouteError('strip_copper wrote a board that still carries '
                             'routed copper: %s' % report['after'])
    return report


def dedupe_rule_areas(board_path, out):
    """Remove rule areas (keepouts) that repeat another one exactly.

    A repair for boards an earlier conversion damaged, and nothing more than
    that: a rule area goes only when another one with the same owner (the board,
    or the same footprint), name, layers, five rules and outline -- at the
    engine's own resolution, one nanometre -- stays.  The constraint set of the
    board is therefore unchanged by construction.  Nothing is *guessed*: a
    keepout that differs in one layer, one rule or one vertex is a different
    keepout and is kept, and a keepout that is missing is not put back.

    One thing an exact repeat cannot say is where it came from.  Two footprints
    stacked on one position each carry their own keepout, and an export writes
    both at board level; once there, the pair is indistinguishable from a
    conversion duplicate and one of them goes.  The constraints are the same
    either way, but the result then holds one rule area where a fresh import of
    the source holds two (measured: one via keepout per position after the
    repair, two in the source) -- which is why every removal is reported and not
    merely counted.

    The decision is made here from the file (:func:`verify.keepouts.duplicates`)
    and the engine deletes exactly the uuids it is given; the saved board is then
    read back, and the result is refused unless every distinct rule area of the
    input is in it exactly once.  ``out`` must differ from ``board_path``: the
    input is evidence of what the conversion did and is never written.

    Returns what was removed (uuid, the uuid it duplicated, kind, layers, rules,
    bounding box) and the rule-area counts before and after.
    """
    from ..verify import keepouts
    board_path, out = str(board_path), str(out)
    if Path(board_path).resolve() == Path(out).resolve():
        raise AutorouteError('dedupe_rule_areas refuses to overwrite its input')
    before = keepouts.read(board_path)
    doomed = keepouts.duplicates(before)
    if not doomed:
        import shutil
        shutil.copyfile(board_path, out)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            uuids_path = Path(tmp) / 'uuids.json'
            uuids_path.write_text(json.dumps(sorted(row['uuid'] for row in doomed)),
                                  encoding='utf-8')
            _run_worker('delete-rule-areas', board_path, out, uuids_path)
    after = keepouts.read(out)
    wanted = collections.Counter(dict.fromkeys(
        (keepouts.key(row, owner=True) for row in before), 1))
    found = collections.Counter(keepouts.key(row, owner=True) for row in after)
    if found != wanted:
        raise AutorouteError(
            'dedupe_rule_areas wrote a board whose rule areas are not the distinct '
            'rule areas of its input: %d distinct before, %d rule areas after'
            % (len(wanted), len(after)))
    return {'rule_areas_before': len(before), 'rule_areas_after': len(after),
            'removed': doomed, 'out': out}


def peel_dangling(board_path, out, keep=()):
    """Delete every dangling stub in one pass, from the geometry.

    The DRC-driven cleanup removes only the outer end of each stub per round,
    and kicad-cli lists at most 199 findings per type: a six-layer general-
    router result needed 31 rounds (one DRC run each) to remove ~3,000 pieces
    (measured).  Here each net's track graph is peeled to a fixpoint in Python
    -- the law of :func:`pns.detour_rip_set` (ends that are not a pad or a
    junction go, a via left on one layer goes; poured nets are skipped because
    a track ending in a pour is connected) -- and everything is deleted in one
    worker call.  ``keep`` -- uuids on the board before the pass -- is never
    touched.  The DRC rounds then only confirm.  Returns ``{'removed': n}``.
    """
    from ..verify import copper
    from .pns import detour_rip_set
    objects = copper.read_copper(board_path)
    keep = {str(k).strip('{}').lower() for k in keep}
    nets = sorted({o['net'] for o in objects if o['kind'] in ('wire', 'via') and o.get('net')})
    doomed = []
    for net in nets:
        doomed += [u for u in detour_rip_set(objects, net, [])
                   if str(u).strip('{}').lower() not in keep]
    if not doomed:
        if str(board_path) != str(out):
            import shutil
            shutil.copyfile(board_path, out)
        return {'removed': 0}
    with tempfile.TemporaryDirectory() as tmp:
        uuids_path = Path(tmp) / 'uuids.json'
        uuids_path.write_text(json.dumps(sorted(set(doomed))), encoding='utf-8')
        result = _run_worker('clean-dangling', board_path, out, uuids_path)
    return {'removed': result.get('removed', 0), 'removed_vias': result.get('removed_vias', 0)}


def clean_dangling_round(board_path, out, kinds=('track_dangling', 'via_dangling'),
                         refill_zones=True, cli=None, keep=()):
    """Delete copper that reaches nothing -- exactly one round.

    One round per call: the engine cannot load a board twice in one process
    after a save (the second handle is dead), so the fixpoint loop belongs to
    the caller, which re-reads the returned count.  Removing a dangling via
    exposes the track that ended on it, so several rounds are expected; drive
    until ``findings`` is 0.

    The finding source is KiCad's own DRC (``fab.gate.run_drc``), by default
    with zone refills on: a dangling verdict measured against a stale pour is a
    false positive, and ``kinds`` names which finding types count as cleanup
    (the parameter that carries what the source hardcoded).  Zones themselves
    are never touched -- ``isolated_copper`` points at a fill, and reshaping a
    pour is a design change, not cleanup.

    ``keep`` -- uuids that were on the board before the pass: a pass cleans its
    own leftovers, never copper that was there by design (measured: a BGA's
    escape vias, dangling until routed, were deleted by the cleanup).
    """
    board_path, out = str(board_path), str(out)
    keep = {str(k).strip('{}').lower() for k in keep}
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / 'drc.json'
        gate_module.run_drc(board_path, report_path, cli=cli,
                            refill_zones=refill_zones)
        if not report_path.is_file():
            raise AutorouteError('DRC produced no report; nothing can be '
                                 'called dangling')
        report = json.loads(report_path.read_text(encoding='utf-8'))

    found = {}
    for violation in report.get('violations') or []:
        if violation.get('type') in kinds:
            for item in violation.get('items') or []:
                key = (item.get('uuid') or '').strip('{}').lower()
                if key and key not in keep:
                    found[key] = violation['type']

    with tempfile.TemporaryDirectory() as tmp:
        uuids_path = Path(tmp) / 'uuids.json'
        uuids_path.write_text(json.dumps(sorted(found)), encoding='utf-8')
        result = _run_worker('clean-dangling', board_path, out, uuids_path)
    return {'findings': len(found), **result}


def widen_below(board_path, out, min_width_mm=None):
    """Bring any track narrower than its net's minimum width up to it.

    ``min_width_mm`` is the floor for every track when given.  When omitted the
    floor comes from the board's own netclasses -- each track is judged against
    the class *its net* belongs to, so a two-class board keeps two floors; the
    class widths live in the project beside the board, which the engine loads
    with it.  A net without a resolvable class width raises (naming the nets)
    rather than guessing: the source hardcoded one board's minimum, which
    silently under-widens any board with a finer class.

    Widening is only ever upward -- a track already wider than its floor is
    left alone.  And widening is mechanical, not checked: a widened trace can
    now violate clearance to a neighbour, so the check is a DRC after the
    change, never the absence of an exception from this function.
    """
    if min_width_mm is not None:
        plan = {'floor_nm': int(round(min_width_mm * 1e6))}
    else:
        resolved = _run_worker('netclass-widths', board_path)
        if resolved['missing']:
            raise AutorouteError(
                f'no netclass track width for {resolved["missing"][:10]} '
                f'-- pass min_width_mm explicitly')
        plan = {'floor_by_net': resolved['floor_by_net']}
    with tempfile.TemporaryDirectory() as tmp:
        plan_path = Path(tmp) / 'plan.json'
        plan_path.write_text(json.dumps(plan), encoding='utf-8')
        return _run_worker('widen', board_path, out, plan_path)


USAGE = 'usage: python -m kicad_fusion.autoroute.boards dedupe-rule-areas <board> <out>'


def main(argv=None):
    """``dedupe-rule-areas <board> <out>``: :func:`dedupe_rule_areas` from a shell.

    Prints the report -- every removed rule area with the one it repeated -- and
    exits ``0`` when the board held no exact repeat (``out`` is then a copy),
    ``5`` when rule areas were removed and ``out`` is the repaired board, ``2``
    when nothing usable was written: bad arguments, an unreadable board, ``out``
    the same file as the input, or a result that failed its own read-back.

    Removing something is exit 5 and not 0 on purpose.  The input held findings,
    and which of two identical rule areas was a conversion's leftover and which a
    second footprint's own is not something this can tell (see
    :func:`dedupe_rule_areas`); the list is for a person to read.
    """
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3 or argv[0] != 'dedupe-rule-areas':
        print(USAGE, file=sys.stderr)
        return 2
    try:
        report = dedupe_rule_areas(argv[1], argv[2])
    except (AutorouteError, OSError, ValueError) as error:
        print('dedupe-rule-areas: %s' % error, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 5 if report['removed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
