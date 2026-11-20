"""KiCad operations run headless by ``kfr_native_ops`` -- first of them, zone fill.

``native/ops/kfr_native_ops.cpp`` links the real pcbnew objects (unlike the
router adapter, whose QA mocks stub part of ``ZONE_FILLER``) and is built by
``autoroute.pns_windows`` beside the router.  An op reads a board and its
project, writes a new board and a report that names the sha256 of every input.

``fill`` refills every zone by kicad-cli's own path (``FillAllZones``
headless: teardrops, then fill) and reports the unconnected count.  It is an
instrument until :func:`fill_equivalence` shows it fills like
``kicad-cli pcb drc --refill-zones --save-board`` -- the multiset of filled
polygons per zone and layer, not areas or counts.  Every board a gate
*accepts* is still judged by kicad-cli; the native check may only refuse a
candidate earlier (``pns.native_precheck``), and that use is audited.

The exe runs under empty, throwaway KiCad settings: it never reads the user's
configuration, and so it does not see the user's global footprint libraries
or advanced settings either.  On a board that depends on those, its DRC
differs from kicad-cli's by a constant (library findings) -- which is why its
verdicts are only ever compared with its own reading of another board, and
why :func:`judge_equivalence` is run on the boards it is to judge.

:func:`check` (the exe's ``judge`` op) is one whole candidate check in one process: the same refill, the
uncapped open count, every net's copper cluster count, and kicad-cli's own
DRC run written by KiCad's own report writer.  The routing gates get those
three answers today from three separate engine processes that each load the
board (``boards.refill_and_count``, ``campaign._drc``,
``boards.net_clusters``).  :func:`judge_equivalence` puts both on one board
and compares them as multisets; like the fill, the native check is an
instrument until that comparison holds on the boards it is to judge.

    python -m kicad_fusion.autoroute.native_ops fill <board> <out_dir>
    python -m kicad_fusion.autoroute.native_ops fill-equivalence <board> <work>
    python -m kicad_fusion.autoroute.native_ops judge-equivalence <board> <work>
    python -m kicad_fusion.autoroute.native_ops judge-corpus <work> <board>...
"""

import hashlib
import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from . import AutorouteError


def binary(root=None):
    """``(exe, dll_dirs)`` of the built ops exe; raises when it is not built."""
    from . import pns_windows
    exe, dirs = pns_windows.native_binary(root)          # also checks the root is set
    # build/qa/tools/pns/pns_route_probe.exe -> build/qa/tools/pcbnew_tools/
    ops = exe.parents[1] / 'pcbnew_tools' / 'kfr_native_ops.exe'
    if not ops.is_file():
        raise AutorouteError('kfr_native_ops.exe is not built (%s); run '
                             '"python -m kicad_fusion.autoroute.pns_windows build"' % ops)
    from .. import toolchain
    asset = toolchain._record().get('kfr_native_ops_windows')
    if not asset:
        raise AutorouteError('no kfr_native_ops_windows in toolchain.json; build and record it')
    if hashlib.sha256(ops.read_bytes()).hexdigest() != asset['sha256']:
        raise AutorouteError('kfr_native_ops.exe changed since it was recorded: %s' % ops)
    return ops, dirs


def run(board, request, out_dir, timeout=600, root=None):
    """Run one op: ``(exit_code, report, output_board)``.

    ``out_dir`` must not hold a previous result; the input is never written.
    A window opened by the exe or a timeout raises (tooling failure), as for
    the router (``pns_windows.route_native``).
    """
    import tempfile
    from . import pns_windows
    board, out_dir = Path(board).resolve(), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_board, report = out_dir / board.name, out_dir / 'report.json'
    for path in (out_board, report):
        if path.exists():
            raise AutorouteError('output exists: %s' % path)
    project = board.with_suffix('.kicad_pro')
    if project.is_file():                                # the result stays a project
        shutil.copyfile(project, out_board.with_suffix('.kicad_pro'))
    request_path = out_dir / 'request.json'
    request_path.write_text(json.dumps(request, indent=2) + '\n', encoding='utf-8')
    exe, dirs = binary(root)
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(str(d) for d in dirs) + os.pathsep + env.get('PATH', '')
    with tempfile.TemporaryDirectory() as cfg, tempfile.TemporaryDirectory() as doc:
        env['KICAD_CONFIG_HOME'], env['KICAD_DOCUMENTS_HOME'] = cfg, doc
        began = time.perf_counter()
        try:
            code, err = pns_windows._run_watched(
                [str(exe), str(board), str(request_path), str(out_board), str(report)], env, timeout)
        except pns_windows.NativeDialogError as error:
            raise AutorouteError(str(error))
        seconds = time.perf_counter() - began
    data = (json.loads(report.read_text(encoding='utf-8')) if report.is_file()
            else {'error': err[-800:]})
    data['wall_s'] = round(seconds, 3)
    data['exe_sha256'] = hashlib.sha256(exe.read_bytes()).hexdigest()
    if report.is_file():
        report.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return code, data, (out_board if out_board.is_file() else None)


def fill(board, out_dir, timeout=600, root=None):
    """Refill every zone of ``board`` into ``out_dir``: ``(exit_code, report, board)``."""
    return run(board, {'op': 'fill'}, out_dir, timeout, root)


def check(board, out_dir, timeout=900, root=None, save=True):
    """One candidate check in one process; the input is never written.

    Returns ``{'unconnected', 'clusters', 'open_edges', 'drc', 'board',
    'timing_s'}``: the engine's uncapped open count, ``{net: clusters}``,
    ``{net: missing connections}`` (uncapped, unlike the DRC list), the DRC
    report as kicad-cli writes it (a dict), the refilled board in ``out_dir``
    (``None`` with ``save=False``) and the time spent.  A failure raises: a check that
    did not run has no verdict.
    """
    code, report, out_board = run(board, {'op': 'judge', 'save': bool(save)}, out_dir, timeout, root)
    drc_path = Path((report.get('drc') or {}).get('path') or '')
    if code != 0 or not drc_path.is_file():
        raise AutorouteError('native judge failed: %s' % (report.get('error') or 'exit %s' % code))
    return {'unconnected': report['unconnected'], 'clusters': report['clusters'],
            'open_edges': report.get('open_edges') or {},
            'drc': json.loads(drc_path.read_text(encoding='utf-8')), 'board': out_board,
            'timing_s': {'wall': report.get('wall_s'), 'fill': round(report.get('fill_ms', 0) / 1000.0, 3),
                         'drc': round(report.get('drc_ms', 0) / 1000.0, 3)},
            'exe_sha256': report.get('exe_sha256')}


def open_nets(drc):
    """Multiset of the nets a DRC report's unconnected rows name, one entry per row.

    Not the rows themselves: *which* two items KiCad names for a missing
    connection is not repeatable.  Measured: three kicad-cli runs on one
    unchanged board gave three different lists (23 of 499 rows differed
    between two of them), and so did three runs of the native check, while
    the nets named, the counts and every violation were the same each time.
    """
    import re
    return Counter(tuple(sorted({n for item in row.get('items') or []
                                 for n in re.findall(r'\[([^\]]+)\]', item.get('description', ''))}))
                   for row in (drc or {}).get('unconnected_items') or [])


def drc_rows(drc):
    """A DRC report's violations and parity rows as one multiset, for comparing two reports.

    Each row is keyed by its list, type, severity, description and its items'
    descriptions and positions -- not by date, file name or the order KiCad
    happened to write them in.  Unconnected rows are compared by
    :func:`open_nets` instead.
    """
    out = Counter()
    for section in ('violations', 'schematic_parity'):
        for row in (drc or {}).get(section) or []:
            items = tuple(sorted((i.get('description', ''), round((i.get('pos') or {}).get('x', 0.0), 4),
                                  round((i.get('pos') or {}).get('y', 0.0), 4)) for i in row.get('items') or []))
            out[(section, row.get('type'), row.get('severity'), row.get('description'),
                 bool(row.get('excluded')), items)] += 1
    return out


def compare_checks(reference, native):
    """The verdict fields of one check comparison: ``agrees`` only when all three answers match.

    ``reference`` and ``native`` are ``{'unconnected', 'clusters', 'drc'}``.
    """
    ref_rows, native_rows = drc_rows(reference['drc']), drc_rows(native['drc'])
    only_ref, only_native = ref_rows - native_rows, native_rows - ref_rows
    ref_opens, native_opens = open_nets(reference['drc']), open_nets(native['drc'])
    clusters_differ = sorted(n for n in set(reference['clusters']) | set(native['clusters'])
                             if reference['clusters'].get(n) != native['clusters'].get(n))
    same = {'unconnected': reference['unconnected'] == native['unconnected'],
            'clusters': not clusters_differ,
            'drc': not only_ref and not only_native,
            'open_nets': ref_opens == native_opens}
    out = {'same': same, 'status': 'agrees' if all(same.values()) else 'differs',
           'unconnected': [reference['unconnected'], native['unconnected']],
           'drc_rows': [sum(ref_rows.values()), sum(native_rows.values())],
           'open_rows': [sum(ref_opens.values()), sum(native_opens.values())],
           'nets': len(reference['clusters'])}
    if ref_opens != native_opens:
        out['open_nets_differ'] = [list(k) for k in list((ref_opens - native_opens) + (native_opens - ref_opens))[:5]]
    if clusters_differ:
        out['clusters_differ'] = clusters_differ[:10]
    if only_ref or only_native:
        by_type = lambda rows: dict(Counter(key[1] for key in rows.elements()))
        out['only_reference'] = by_type(only_ref)
        out['only_native'] = by_type(only_native)
        out['examples'] = [{'side': side, 'type': key[1], 'severity': key[2], 'items': [i[0] for i in key[5]][:2]}
                           for side, rows in (('reference', only_ref), ('native', only_native))
                           for key in list(rows)[:3]]
    return out


def judge_equivalence(board, work, timeout=900, root=None):
    """Is the native check the check the gates run today?  Both on copies of one board.

    Reference: the three engine calls of a routing gate, in their order --
    the worker's refill and open count, kicad-cli's DRC with a refill, the
    worker's cluster read.  Native: :func:`judge`.  Writes and returns
    ``judge-equivalence.json`` with the hashes of the input and of both
    executables' results, the three comparisons and both timings.
    """
    from ..review.playground import copy_electronics
    from . import boards, campaign
    original, work = Path(board).resolve(), Path(work).resolve()
    project = original.parent
    if work == project or project in work.parents or work in project.parents:
        raise AutorouteError('work %s must not be, hold or sit inside the project %s' % (work, project))
    if work.exists():
        if any(work.iterdir()) and not (work / 'judge-equivalence.json').is_file():
            raise AutorouteError('work %s is not empty and not an earlier judge-equivalence run' % work)
        shutil.rmtree(work)
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    reference_dir = work / 'reference'
    copy_electronics(project, reference_dir)
    ref_board = reference_dir / original.name
    began = time.perf_counter()
    opens = boards.refill_and_count(ref_board)['unconnected']
    drc = campaign._drc(ref_board, work / 'reference-drc.json')
    clusters = boards.net_clusters(ref_board)
    reference_s = time.perf_counter() - began
    began = time.perf_counter()
    native = check(original, work / 'native', timeout, root)
    native_s = time.perf_counter() - began
    result = {'input': {'path': str(original), 'sha256': sha(original)},
              'reference': {'seconds': round(reference_s, 3), 'board_sha256': sha(ref_board)},
              'native': {'seconds': round(native_s, 3), 'timing_s': native['timing_s'],
                         'exe_sha256': native['exe_sha256'],
                         'board_sha256': sha(native['board']) if native['board'] else None}}
    result.update(compare_checks({'unconnected': opens, 'clusters': clusters, 'drc': drc}, native))
    (work / 'judge-equivalence.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def judge_corpus(boards_to_check, work, timeout=900, root=None):
    """:func:`judge_equivalence` over many boards: ``{'boards', 'agree', 'differ', 'failed', 'rows'}``.

    Meant for routed candidates, rejected ones included -- the boards the
    check has to judge.  A board whose comparison could not run counts as
    ``failed``, never as agreement.  Also written to ``judge-corpus.json``.
    """
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, board in enumerate(boards_to_check):
        row = {'board': str(board)}
        try:
            result = judge_equivalence(board, work / ('%03d' % index), timeout, root)
            row.update(status=result['status'], same=result['same'], unconnected=result['unconnected'],
                       drc_rows=result['drc_rows'], reference_s=result['reference']['seconds'],
                       native_s=result['native']['seconds'], input_sha256=result['input']['sha256'])
            for key in ('only_reference', 'only_native', 'clusters_differ'):
                if result.get(key):
                    row[key] = result[key]
        except Exception as error:
            # the end of the message: an engine's own words come last
            row.update(status='failed', error='%s: %s' % (type(error).__name__, str(error)[-400:]))
        rows.append(row)
    count = lambda status: sum(1 for r in rows if r['status'] == status)
    done = [r for r in rows if r['status'] != 'failed']
    result = {'boards': len(rows), 'agree': count('agrees'), 'differ': count('differs'), 'failed': count('failed'),
              'reference_s': round(sum(r['reference_s'] for r in done), 1),
              'native_s': round(sum(r['native_s'] for r in done), 1), 'rows': rows}
    (work / 'judge-corpus.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def filled_polygons(board):
    """Multiset of ``(zone uuid, net, layer, island, points)`` per saved ``filled_polygon``.

    The zone's identity and the island flag are part of the key: fills swapped
    between two zones of one net, or an outline classified differently as an
    island (plotted separately), must not compare equal.
    """
    from ..ir.sexpr import child, children, parse
    tree = parse(Path(board).read_text(encoding='utf-8'))
    out = Counter()
    for zone in children(tree, 'zone'):
        net = child(zone, 'net_name') or child(zone, 'net')
        net_name = str(net[-1]).strip('"') if net is not None and len(net) > 1 else ''
        uuid = child(zone, 'uuid')
        zone_id = str(uuid[1]).strip('"') if uuid is not None else ''
        for poly in children(zone, 'filled_polygon'):
            layer = child(poly, 'layer')
            island = child(poly, 'island')
            pts = child(poly, 'pts')
            points = tuple((str(xy[1]), str(xy[2])) for xy in children(pts, 'xy')) if pts is not None else ()
            is_island = island is not None and (len(island) < 2 or str(island[1]) != 'no')
            out[(zone_id, net_name, str(layer[1]).strip('"') if layer is not None else '',
                 is_island, points)] += 1
    return out


def strip_fills(board):
    """Remove every saved ``filled_polygon`` from ``board`` in place; return how many."""
    from ..ir.sexpr import children, dumps, parse
    path = Path(board)
    tree = parse(path.read_text(encoding='utf-8'))
    removed = 0
    for zone in children(tree, 'zone'):
        keep = [item for item in zone if not (isinstance(item, list) and item and str(item[0]) == 'filled_polygon')]
        removed += len(zone) - len(keep)
        zone[:] = keep
    path.write_text(dumps(tree) + '\n', encoding='utf-8')
    return removed


def fill_equivalence(board, work, timeout=900, root=None):
    """Does the native fill equal ``kicad-cli --refill-zones --save-board``?

    Both fill a copy of the same project; the saved ``filled_polygon`` sets are
    compared as multisets of exact point lists per net and layer.  Writes and
    returns ``equivalence.json`` with the sha256 of the input and both results.
    """
    import tempfile
    from ..fab import gate
    from ..review.playground import copy_electronics
    original, work = Path(board).resolve(), Path(work).resolve()
    project = original.parent
    if work == project or project in work.parents or work in project.parents:
        raise AutorouteError('work %s must not be, hold or sit inside the project %s' % (work, project))
    if work.exists():
        if any(work.iterdir()) and not (work / 'equivalence.json').is_file():
            raise AutorouteError('work %s is not empty and not an earlier equivalence run' % work)
        shutil.rmtree(work)
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    # Both engines start from a board whose saved fills are removed: on a board
    # whose fill is already current, "no change" on both sides agrees
    # trivially (measured: both outputs had the input's sha256).
    copy_electronics(original.parent, work / 'input')
    board = work / 'input' / original.name
    stripped = strip_fills(board)
    cli_dir = work / 'kicad-cli'
    copy_electronics(board.parent, cli_dir)           # --save-board writes in place
    cli_board = cli_dir / board.name
    began = time.perf_counter()
    with tempfile.TemporaryDirectory() as cfg:       # both sides on empty KiCad settings
        cli_code, _out, cli_err = gate.run_drc(cli_board, work / 'kicad-cli-drc.json', refill_zones=True,
                                               save_board=True, kicad_config_home=cfg)
    cli_s = time.perf_counter() - began
    code, report, native_board = fill(board, work / 'native', timeout, root)
    result = {'input': {'path': str(original), 'sha256': sha(original), 'fills_removed': stripped,
                        'stripped_sha256': sha(board)},
              'kicad_cli': {'exit': cli_code, 'wall_s': round(cli_s, 3), 'sha256': sha(cli_board),
                            'stderr': (cli_err or '')[-300:]},
              'native': {'exit': code, 'wall_s': report.get('wall_s'), 'fill_ms': report.get('fill_ms'),
                         'exe_sha256': report.get('exe_sha256'),
                         'sha256': sha(native_board) if native_board else None,
                         'error': report.get('error')}}
    result.update(judge(result, cli_board, native_board, code))
    if result['status'] == 'not_verified' and result['reason'] == 'native op did not finish':
        work.mkdir(parents=True, exist_ok=True)
        (work / 'equivalence.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        raise AutorouteError('native fill failed: %s' % (report.get('error') or 'exit %s' % code))
    work.mkdir(parents=True, exist_ok=True)
    (work / 'equivalence.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def judge(result, cli_board, native_board, native_code):
    """The verdict fields of one equivalence run: never ``agrees`` on nothing.

    ``not_verified`` when a side did not run or did not save (kicad-cli exits 0
    or 5 after saving, and its board must differ from the stripped input), or
    when neither side has one filled polygon -- then nothing was measured.
    """
    cli = result['kicad_cli']
    if native_code != 0 or native_board is None:
        return {'status': 'not_verified', 'reason': 'native op did not finish'}
    if cli['exit'] not in (0, 5) or cli['sha256'] == result['input']['stripped_sha256']:
        return {'status': 'not_verified', 'reason': 'kicad-cli did not refill and save the board'}
    a, b = filled_polygons(cli_board), filled_polygons(native_board)
    if not a and not b:
        return {'status': 'not_verified', 'reason': 'no filled polygon on either side'}
    out = {'polygons_cli': sum(a.values()), 'polygons_native': sum(b.values()),
           'only_cli': sum((a - b).values()), 'only_native': sum((b - a).values()),
           'status': 'agrees' if a == b else 'differs'}
    if a != b:
        out['examples'] = [{'zone': k[0], 'net': k[1], 'layer': k[2], 'island': k[3],
                            'points': len(k[4]), 'side': side}
                           for side, diff in (('kicad-cli', a - b), ('native', b - a))
                           for k in list(diff)[:3]]
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 3 and argv[0] == 'judge-corpus':
        try:
            result = judge_corpus(argv[2:], argv[1])
        except Exception as error:                   # tooling: exit 2, named
            print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
            return 2
        print(json.dumps({k: v for k, v in result.items() if k != 'rows'}, indent=2))
        # a board that could not be compared is not verified; a difference is a finding
        return 5 if result['differ'] else 6 if result['failed'] else 0
    if len(argv) != 3 or argv[0] not in ('fill', 'fill-equivalence', 'judge-equivalence'):
        print('\n'.join(line.strip() for line in __doc__.strip().splitlines()[-4:]), file=sys.stderr)
        return 2
    try:
        if argv[0] == 'fill':
            code, report, _board = fill(argv[1], argv[2])
            print(json.dumps({k: v for k, v in report.items() if k != 'zones'}, indent=2))
            return 0 if code == 0 else 2
        result = (judge_equivalence if argv[0] == 'judge-equivalence' else fill_equivalence)(argv[1], argv[2])
    except Exception as error:                       # any tooling failure: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in result.items() if k != 'examples'}, indent=2))
    return {'agrees': 0, 'differs': 5, 'not_verified': 6}[result['status']]


if __name__ == '__main__':
    sys.exit(main())
