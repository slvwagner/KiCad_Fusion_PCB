"""KiCad's own push-and-shove router (PNS), built from pinned source, gated here.

The adapter (``native/pns/pns_route_probe.cpp``) links upstream KiCad
10.0.6 ``pnsrouter`` and routes one same-net pad pair per process, shoving
only nets the request names as movable; every other item is locked for the
call and restored before save.  It was measured in the sibling project
(``vendor/PROVENANCE.md``): a cartridge gap closed in ~8 ms with no new DRC
finding; a router "success" never stands alone -- the candidate is judged by
the same two-truths gate as every pass here.

The binary is built inside WSL from the source archive pinned in
``toolchain.json`` (``kicad_source``) with this repository's adapter -- never
taken from another checkout -- and its sha256 is checked before every run
against ``toolchain.json`` (``pns_route_probe``).

    python -m kicad_fusion.autoroute.pns build [--distro Ubuntu-24.04]
"""

import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import AutorouteError, boards, campaign, stack
from .. import telemetry

REPO = Path(__file__).resolve().parents[3]
BUILD_HOME = '~/.cache/kfr-pns-10.0.6'
DEFAULT_DISTRO = 'Ubuntu-24.04'
_PAD = re.compile(r'\bpad (\S+) \[([^\]]+)\] of (\S+)', re.IGNORECASE)


def _record():
    from .. import toolchain
    return toolchain._record()


def linux_paths(distro, *paths):
    """Windows paths as WSL sees them, answered by WSL's own ``wslpath``.

    The mount layout is the distribution's configuration, not ours to write
    down (``tests/test_no_literals.py``), so WSL is asked rather than assumed.
    """
    resolved = [str(Path(p).resolve()) for p in paths]
    script = ''.join("wslpath -u '%s'\n" % p.replace("'", "'\\''") for p in resolved)
    code, out, err = _wsl(distro, script, timeout=60)
    lines = out.splitlines()
    if code != 0 or len(lines) != len(resolved):
        raise AutorouteError('wslpath could not map the paths: ' + (err or out)[-400:])
    return lines


def _wsl(distro, script, timeout):
    # The script travels on stdin: wsl.exe mangles a multi-line argument
    # (measured: only fragments of the first build script ran).
    # Bytes, not text: Windows text mode turns '\n' into '\r\n' on stdin.
    run = subprocess.run(['wsl.exe', '-d', distro, '--', 'bash', '-s'],
                         input=script.replace('\r\n', '\n').encode('utf-8'),
                         capture_output=True, timeout=timeout)
    return (run.returncode, run.stdout.decode('utf-8', 'replace'),
            run.stderr.decode('utf-8', 'replace'))


def build(distro=DEFAULT_DISTRO, jobs=6):
    """Fetch the pinned KiCad source in WSL, attach the adapter, build, hash.

    Returns ``{'binary', 'sha256'}``; the caller records the hash in
    ``toolchain.json``.  Refuses a source archive whose hash differs.
    """
    source = _record()['kicad_source']
    attach = linux_paths(distro, REPO / 'native' / 'pns' / 'attach.cmake')[0]
    script = f'''set -euo pipefail
home={BUILD_HOME}; mkdir -p "$home"; cd "$home"
archive=kicad-10.0.6.tar.gz
[ -f "$archive" ] || curl -sSL -o "$archive" "{source['url']}"
echo "{source['sha256']}  $archive" | sha256sum -c -
[ -d src ] || {{ mkdir src && tar -xzf "$archive" -C src --strip-components=1; }}
cmake_file=src/qa/tools/pns/CMakeLists.txt
grep -q 'kfr native PNS adapter' "$cmake_file" || printf '\\n# kfr native PNS adapter\\ninclude("{attach}")\\n' >> "$cmake_file"
cmake -S src -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DKICAD_BUILD_QA_TESTS=ON \\
  -DKICAD_BUILD_PNS_DEBUG_TOOL=ON -DKICAD_SCRIPTING_WXPYTHON=OFF -DKICAD_USE_SENTRY=OFF \\
  -DKICAD_BUILD_I18N=OFF -DKICAD_IPC_API=OFF -DKICAD_SPICE_QA=OFF \\
  -DKICAD_SIGNAL_INTEGRITY=OFF -DKICAD_WAYLAND=OFF > configure.log 2>&1
cmake --build build --target pns_route_probe -j {int(jobs)} > build.log 2>&1
binary="$(cd build/qa/tools/pns && pwd)/pns_route_probe"
echo "BINARY $binary"; sha256sum "$binary"
'''
    code, out, err = _wsl(distro, script, timeout=7200)
    if code != 0:
        raise AutorouteError('PNS build failed (exit %d): %s' % (code, (err or out)[-1500:]))
    binary = re.search(r'^BINARY (\S+)$', out, re.M).group(1)
    digest = re.search(r'^([0-9a-f]{64})\s', out, re.M).group(1)
    return {'binary': binary, 'sha256': digest, 'distro': distro}


def resolve(distro=DEFAULT_DISTRO):
    """The recorded binary path, re-hashed in WSL now; raises if it moved."""
    asset = _record().get('pns_route_probe')
    if not asset:
        raise AutorouteError('no pns_route_probe in toolchain.json; run '
                             '"python -m kicad_fusion.autoroute.pns build"')
    code, out, _err = _wsl(distro, 'sha256sum ' + asset['install'], timeout=120)
    if code != 0 or not out.startswith(asset['sha256']):
        raise AutorouteError('pns_route_probe missing or changed in WSL: ' + asset['install'])
    return asset['install']


def route(board, request, candidate, report, distro=DEFAULT_DISTRO, timeout=120):
    """Run the adapter once; return ``(exit_code, report_dict)``.

    0 = candidate written, 3 = did not reach the target, 2 = refused/error.
    The board's ``.kicad_pro`` must sit beside it (the adapter requires it).
    """
    binary = resolve(distro)
    args = linux_paths(distro, board, request, candidate, report)
    # Throwaway KiCad config/documents homes per run: the engine never reads
    # or writes the user's own KiCad settings.
    command = ('cfg=$(mktemp -d); doc=$(mktemp -d)\n'
               'xvfb-run -a env KICAD_CONFIG_HOME="$cfg" KICAD_DOCUMENTS_HOME="$doc" '
               '"%s" "%s" "%s" "%s" "%s"\nrc=$?\nrm -rf "$cfg" "$doc"\nexit $rc\n'
               % ((binary,) + tuple(args)))
    code, out, err = _wsl(distro, command, timeout=timeout)
    data = json.loads(Path(report).read_text(encoding='utf-8')) if Path(report).is_file() \
        else {'error': (err or out)[-800:]}
    return code, data


@telemetry.routing_pass('autoroute.pns_links')
def close(board_path, work, out_board, profile, distro=DEFAULT_DISTRO, max_variants=40,
          priority=()):
    """Gate-accept native PNS routes for every open pad pair; ``(code, report)``.

    Per open row: both pads on a shared copper layer are tried in ``shove``
    then ``walkaround`` mode, with every routed signal net movable except the
    ground nets (pours, not tracks) -- the gate refuses anything that opens a
    net or adds a non-silk DRC object, so a generous movable set is safe.
    """
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the routed board must not overwrite its input')
    rules = campaign.project_rules(board_path)
    power = set(profile.get('power_nets') or [])
    ground = set(stack.ground_nets(profile, board_path))
    _use_layers(board_path, profile)
    power_width = float(profile.get('power_width_mm') or rules['track_width'])
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, drc = _measure(current)
    report = {'schema_version': 1, 'input': {'path': str(board_path),
              'sha256': campaign.sha(board_path)}, 'baseline': state, 'links': []}
    attempt_no = 0
    pads = _board_pads(current)
    from . import maze
    maze_profiles = {name: maze.Profile(width_mm, rules['clearance'], rules['hole_clearance'],
                                        rules['hole_to_hole'], rules['via_drill'],
                                        rules['via_diameter'])
                     for name, width_mm in (('Default', rules['track_width']),
                                            ('Power', power_width))}
    rows = _pad_rows(drc, pads)
    # Nets named in ``priority`` go first: after a rip-up the target link
    # must claim the freed corridor before the ripped nets come back.
    # ``priority`` is an ORDER: listed nets go first, in the listed order
    # (a planned outside-in order is what a link-by-link router needs --
    # measured: report order boxed the second connector group in).
    rank = {net: i for i, net in enumerate(priority)}
    rows.sort(key=lambda r: rank.get(r['net'], len(rank)))
    for row in rows:
        snap = _via_snapper(current, {'profiles': maze_profiles,
                                      'class_of': {n: 'Power' for n in power}})
        net = row['net']
        width = power_width if net in power else rules['track_width']
        tracked = _track_nets(current)
        movable = sorted(n for n in tracked if n not in ground and n != net)
        link = {'net': net, 'from': row['from'], 'to': row['to'], 'tries': []}
        for variant in list(_variants(row, pads, snap=snap))[:max_variants]:
            for mode in ('shove', 'walkaround'):
                attempt_no += 1
                trial_dir = work / ('try-%02d' % attempt_no)
                copy_electronics(current.parent, trial_dir)
                trial = trial_dir / ('candidate-' + board_path.name)
                shutil.copyfile(current.with_suffix('.kicad_pro'), trial.with_suffix('.kicad_pro'))
                request = trial_dir / 'request.json'
                request.write_text(json.dumps(dict(
                    variant, width_nm=int(round(width * 1e6)), movable_nets=movable, mode=mode,
                    via_diameter_nm=int(round(rules['via_diameter'] * 1e6)),
                    via_drill_nm=int(round(rules['via_drill'] * 1e6))), indent=2),
                    encoding='utf-8')
                code, run = route(trial_dir / board_path.name, request, trial,
                                  trial_dir / 'run.json', distro)
                entry = {'layer': variant['layer'], 'mode': mode, 'exit': code,
                         'from': variant['from'], 'transitions': variant.get('transitions', []),
                         'failure': run.get('failure_reason') or run.get('error'),
                         'changes': len(run.get('changes') or [])}
                if code == 0:
                    before_clusters = boards.net_clusters(current)
                    after, _ = _measure(trial)
                    clusters = boards.clusters_differ(before_clusters, boards.net_clusters(trial))
                    if after['unconnected'] >= state['unconnected'] and net in clusters['closed'] \
                            and ground:
                        # The link closed but its copper cut a pour into a
                        # stranded piece (measured: a B.Cu route split the GND
                        # pour at two connectors).  Re-stitch the pour with
                        # gated contact vias and judge the *combined* move.
                        from . import contact_via
                        stitched = trial_dir / 'stitched' / trial.name
                        # The stitched board is measured beside its own project
                        # and libraries, like every other candidate.
                        copy_electronics(trial_dir, stitched.parent)
                        # Undecorated: a candidate is not a verified checkpoint yet.
                        _code, stitch = contact_via.stitch.__wrapped__(trial, trial_dir / 'stitch', stitched,
                                                           net=sorted(ground)[0])
                        entry['stitch'] = {'kept_vias': stitch['kept_vias'],
                                           'verdict': stitch['verdict']}
                        if stitch['kept_vias']:
                            trial = stitched
                            after, _ = _measure(trial)
                            clusters = boards.clusters_differ(before_clusters,
                                                              boards.net_clusters(trial))
                    clauses = {'unconnected_falls': after['unconnected'] < state['unconnected'],
                               'non_silk_held': after['non_silk'] <= state['non_silk'],
                               'no_net_opened': not clusters['opened'] and not clusters['only_before']}
                    entry.update(after=after, clauses=clauses, accepted=all(clauses.values()),
                                 board=str(trial), sha256=campaign.sha(trial))
                link['tries'].append(entry)
                if entry.get('accepted'):
                    # The accepted candidate becomes the next input, under the
                    # board's own name so the next run finds its project.
                    nxt = work / ('accepted-%02d' % attempt_no)
                    copy_electronics(current.parent, nxt)
                    shutil.copyfile(trial, nxt / board_path.name)
                    current, state = nxt / board_path.name, entry['after']
                    break
                if code == 2 and 'blocked' not in str(entry['failure']).lower() \
                        and 'rejected' not in str(entry['failure']).lower():
                    break     # a refused request is refused in both modes
            if link['tries'] and link['tries'][-1].get('accepted'):
                break
        link['accepted'] = bool(link['tries'] and link['tries'][-1].get('accepted'))
        report['links'].append(link)
    report['final'] = state
    kept = sum(1 for link in report['links'] if link['accepted'])
    report['kept_links'] = kept
    if kept:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = ('complete' if not state['unconnected'] else
                         'improved' if kept else 'no_link_closed')
    (work / 'pns.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                   encoding='utf-8')
    return (0 if not state['unconnected'] else 5), report


@telemetry.routing_pass('autoroute.pns_shorten')
def shorten(board_path, work, out_board, profile, nets=None, distro=DEFAULT_DISTRO,
            min_saving_mm=1.0):
    """Re-route detoured two-pad nets shorter, vias allowed; keep only real gains.

    For each notable detour (``verify.route_quality``) on a two-pad net,
    worst first: rip that net, let KiCad's router try every request variant
    (direct both ways, via escapes on snapped legal sites, through-hole ends
    on either face), and rank the candidates by the net's new length.  The
    shortest candidate that passes the gate is kept -- opens unchanged, no new
    non-silk DRC object, no net with more clusters, no new redundant loop, and
    at least ``min_saving_mm`` shorter.  The input is never written.
    """
    from ..review.playground import copy_electronics
    from ..verify import copper, route_quality
    from . import maze
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    rules = campaign.project_rules(board_path)
    power = set(profile.get('power_nets') or [])
    ground = set(stack.ground_nets(profile, board_path))
    _use_layers(board_path, profile)
    power_width = float(profile.get('power_width_mm') or rules['track_width'])
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, _drc = _measure(current)
    quality = route_quality.analyze(copper.read_copper(current))
    report = {'schema_version': 1, 'input': {'path': str(board_path),
              'sha256': campaign.sha(board_path)}, 'baseline': state,
              'quality_before': quality['totals'], 'nets': []}
    targets = [d['net'] for d in quality['detours']]
    targets = [n for n in dict.fromkeys(targets) if nets is None or n in nets]
    maze_profiles = {name: maze.Profile(width_mm, rules['clearance'], rules['hole_clearance'],
                                        rules['hole_to_hole'], rules['via_drill'],
                                        rules['via_diameter'])
                     for name, width_mm in (('Default', rules['track_width']),
                                            ('Power', power_width))}
    attempt_no = 0
    for net in targets:
        pads = [p for p in _board_pads(current) if p[1] == net]
        entry = {'net': net, 'pads': [p[0] for p in pads], 'candidates': []}
        if len(pads) != 2:
            # A multi-pad net: rip all of it and let the gated link pass
            # reconnect its pad pairs (this net first); keep the result only
            # when the whole board passes the gate and the net got shorter.
            before_len = route_quality.analyze(copper.read_copper(current))['per_net'][net]['length_mm']
            entry['length_before_mm'] = before_len
            tag = _net_tag(net)
            ripped = work / ('rip-' + tag) / board_path.name
            copy_electronics(current.parent, ripped.parent)
            boards._run_worker('delete-nets', current, ripped, json.dumps([net]))
            _code, routed = close.__wrapped__(ripped, work / ('relink-' + tag),
                                              work / ('relink-' + tag) / 'out' / board_path.name,
                                              profile, distro=distro, priority=(net,))
            if routed.get('output'):
                trial = work / ('judged-' + tag) / board_path.name
                copy_electronics(ripped.parent, trial.parent)
                shutil.copyfile(routed['output']['path'], trial)
                q = route_quality.analyze(copper.read_copper(trial))
                length = q['per_net'].get(net, {}).get('length_mm', float('inf'))
                after, _ = _measure(trial)
                clusters = boards.clusters_differ(boards.net_clusters(current),
                                                  boards.net_clusters(trial))
                clauses = {'opens_not_increased': after['unconnected'] <= state['unconnected'],
                           'non_silk_held': after['non_silk'] <= state['non_silk'],
                           'no_net_opened': not clusters['opened'] and not clusters['only_before'],
                           'shorter': length <= before_len - min_saving_mm,
                           'no_new_loop': q['totals']['redundant_loops']
                           <= quality['totals']['redundant_loops']}
                entry['clauses'] = clauses
                if all(clauses.values()):
                    current, state = trial, after
                    entry.update(accepted=True, length_after_mm=length, mode='relink')
            entry.setdefault('accepted', False)
            report['nets'].append(entry)
            continue
        before_len = route_quality.analyze(copper.read_copper(current))['per_net'][net]['length_mm']
        entry['length_before_mm'] = before_len
        tag = _net_tag(net)
        ripped = work / ('rip-' + tag) / board_path.name
        copy_electronics(current.parent, ripped.parent)
        boards._run_worker('delete-nets', current, ripped, json.dumps([net]))
        (ra, _n, _x, _y, la), (rb, *_rest) = pads[0], pads[1]
        layers_b = pads[1][4]
        row = {'net': net, 'from': dict(zip(('reference', 'pad'), ra.rsplit('.', 1))),
               'to': dict(zip(('reference', 'pad'), rb.rsplit('.', 1))),
               'layers': [l for l in _layers() if _on(la, l) and _on(layers_b, l)]}
        snap = _via_snapper(ripped, {'profiles': maze_profiles,
                                     'class_of': {n: 'Power' for n in power}})
        width = power_width if net in power else rules['track_width']
        movable = sorted(n for n in _track_nets(ripped) if n not in ground and n != net)
        found = []
        for variant in _variants(row, _board_pads(ripped), snap=snap):
            for mode in ('walkaround', 'shove'):
                attempt_no += 1
                trial_dir = work / ('try-%03d' % attempt_no)
                copy_electronics(ripped.parent, trial_dir)
                trial = trial_dir / ('candidate-' + board_path.name)
                shutil.copyfile(ripped.with_suffix('.kicad_pro'), trial.with_suffix('.kicad_pro'))
                request = trial_dir / 'request.json'
                request.write_text(json.dumps(dict(
                    variant, width_nm=int(round(width * 1e6)), movable_nets=movable, mode=mode,
                    via_diameter_nm=int(round(rules['via_diameter'] * 1e6)),
                    via_drill_nm=int(round(rules['via_drill'] * 1e6))), indent=2), encoding='utf-8')
                code, _run = route(trial_dir / board_path.name, request, trial,
                                   trial_dir / 'run.json', distro)
                if code == 0:
                    q = route_quality.analyze(copper.read_copper(trial))
                    found.append((q['per_net'][net]['length_mm'], q['totals']['redundant_loops'],
                                  str(trial), variant, mode))
        found.sort(key=lambda c: c[0])
        entry['candidates'] = [{'length_mm': c[0], 'mode': c[4],
                                'transitions': len(c[3].get('transitions', []))} for c in found[:8]]
        for length, loops, trial, variant, mode in found:
            if length > before_len - min_saving_mm:
                break                          # sorted: nothing shorter follows
            if loops > quality['totals']['redundant_loops']:
                continue
            trial = Path(trial)
            after, _ = _measure(trial)
            clusters = boards.clusters_differ(boards.net_clusters(current),
                                              boards.net_clusters(trial))
            clauses = {'opens_not_increased': after['unconnected'] <= state['unconnected'],
                       'non_silk_held': after['non_silk'] <= state['non_silk'],
                       'no_net_opened': not clusters['opened'] and not clusters['only_before'],
                       'shorter': True}
            if all(clauses.values()):
                nxt = work / ('accepted-' + tag)
                copy_electronics(current.parent, nxt)
                shutil.copyfile(trial, nxt / board_path.name)
                current, state = nxt / board_path.name, after
                entry.update(accepted=True, length_after_mm=length, mode=mode,
                             vias_in_request=len(variant.get('transitions', [])))
                break
        entry.setdefault('accepted', False)
        report['nets'].append(entry)
    report['final'] = state
    report['quality_after'] = route_quality.analyze(copper.read_copper(current))['totals']
    report['kept_links'] = sum(1 for e in report['nets'] if e.get('accepted'))
    if report['kept_links']:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = 'improved' if report['kept_links'] else 'no_detour_shortened'
    (work / 'shorten.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                       encoding='utf-8')
    return 0, report


@telemetry.routing_pass('autoroute.pns_ripup')
def rip_and_route(board_path, work, out_board, profile, net, distro=DEFAULT_DISTRO,
                  band_mm=3.0, max_blockers=6):
    """Close one stubborn link by ripping one blocking net, then re-routing it.

    The doctrine's displacement move (``skills/kicad-pcb/references/
    routing-practice.md``: displace identified generated routes and queue
    every displaced net for reconnection; a temporary rise in opens is not
    completion).  Blockers are the nets whose tracks cross a band around the
    straight line between the open pads, most copper in the band first.
    One at a time: rip it, let :func:`close` route ``net`` first and then
    the ripped net's pad pairs, and keep the result only when the *final*
    board beats the original -- fewer opens, no new non-silk DRC object, no
    net with more copper clusters than before.  Returns ``(code, report)``.
    """
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    ground = set(stack.ground_nets(profile, board_path))
    _use_layers(board_path, profile)
    work.mkdir(parents=True, exist_ok=True)
    start = work / 'input' / board_path.name
    copy_electronics(board_path.parent, start.parent)
    state, drc = _measure(start)
    pads = _board_pads(start)
    row = next((r for r in _pad_rows(drc, pads) if r['net'] == net), None)
    if row is None:
        raise AutorouteError('no open pad pair for net ' + net)
    where = {label: (x, y) for label, _n, x, y, _l in pads}
    a = where['%s.%s' % (row['from']['reference'], row['from']['pad'])]
    b = where['%s.%s' % (row['to']['reference'], row['to']['pad'])]
    blockers = _corridor_nets(start, a, b, band_mm, exclude=ground | {net})[:max_blockers]
    base_clusters = boards.net_clusters(start)
    report = {'schema_version': 1, 'net': net, 'baseline': state,
              'blockers': blockers, 'attempts': []}
    for blocker, inside_mm in blockers:
        tag = _net_tag(blocker)
        trial_root = work / ('rip-' + tag)
        ripped = trial_root / 'ripped' / board_path.name
        copy_electronics(start.parent, ripped.parent)
        deleted = boards._run_worker('delete-nets', start, ripped, json.dumps([blocker]))
        # Undecorated: a ripped intermediate board is not a verified checkpoint.
        _code, routed = close.__wrapped__(ripped, trial_root / 'route',
                                          trial_root / 'out' / board_path.name,
                                          profile, distro=distro, priority=(net,))
        attempt = {'blocker': blocker, 'inside_mm': inside_mm, 'deleted': deleted['deleted'],
                   'links': [(l['net'], l['accepted']) for l in routed['links']]}
        if routed.get('output'):
            final = Path(routed['output']['path'])
            judged = trial_root / 'judged' / board_path.name
            copy_electronics(ripped.parent, judged.parent)
            shutil.copyfile(final, judged)
            after, _ = _measure(judged)
            clusters = boards.clusters_differ(base_clusters, boards.net_clusters(judged))
            clauses = {'unconnected_falls': after['unconnected'] < state['unconnected'],
                       'non_silk_held': after['non_silk'] <= state['non_silk'],
                       'no_net_opened': not clusters['opened'] and not clusters['only_before']}
            attempt.update(after=after, clauses=clauses, accepted=all(clauses.values()),
                           board=str(judged), sha256=campaign.sha(judged))
        report['attempts'].append(attempt)
        if attempt.get('accepted'):
            out_board.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(judged, out_board)
            report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
            report['final'] = attempt['after']
            break
    report.setdefault('final', state)
    report['verdict'] = ('complete' if report['final']['unconnected'] == 0 else
                         'improved' if report.get('output') else 'no_blocker_helped')
    (work / 'ripup.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                     encoding='utf-8')
    return (0 if report['final']['unconnected'] == 0 else 5), report


def _corridor_nets(board, a, b, band_mm, exclude=()):
    """``[(net, mm of track inside the band)]`` around segment ``a``-``b``, most first."""
    text = Path(board).read_text(encoding='utf-8')
    (ax, ay), (bx, by) = a, b
    length = math.hypot(bx - ax, by - ay) or 1.0

    def dist(px, py):
        t = max(0.0, min(1.0, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / length ** 2))
        return math.hypot(px - (ax + t * (bx - ax)), py - (ay + t * (by - ay)))

    inside = {}
    for m in re.finditer(r'\(segment\s+\(start ([-\d.]+) ([-\d.]+)\)\s*\(end ([-\d.]+) ([-\d.]+)\)'
                         r'.*?\(net "([^"]+)"\)', text, re.S):
        x1, y1, x2, y2 = map(float, m.groups()[:4])
        name = m.group(5)
        if name in exclude:
            continue
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / 0.25))
        seg = math.hypot(x2 - x1, y2 - y1) / steps
        hits = sum(1 for k in range(steps + 1)
                   if dist(x1 + (x2 - x1) * k / steps, y1 + (y2 - y1) * k / steps) <= band_mm)
        if hits:
            inside[name] = inside.get(name, 0.0) + hits * seg
    return sorted(((n, round(v, 2)) for n, v in inside.items()), key=lambda p: -p[1])


def _pad_rows(drc, pads=None):
    """Open rows as pad pairs, with the copper layers both pads share.

    The adapter routes pad to pad.  A pad-to-track row (the open end is a
    track) targets the same-net pad nearest that track end, other than the
    pad itself -- a proposal only; the gate decides whether it joined the
    groups.  ``pads`` is ``[(label "REF.N", net, x, y, layers)]`` from the board.
    """
    rows = []
    for row in drc.get('unconnected_items') or []:
        items = row.get('items') or []
        found = [_PAD.search(i.get('description', '')) for i in items]
        if len(items) == 2 and pads and sum(1 for m in found if m) == 1 \
                and not any(i.get('description', '').startswith('Zone ') for i in items):
            source = next(m for m in found if m)
            other = items[[bool(m) for m in found].index(False)]
            own = source.group(3) + '.' + source.group(1)
            near = sorted((math.hypot(x - other['pos']['x'], y - other['pos']['y']), label, layers)
                          for label, net, x, y, layers in pads
                          if net == source.group(2) and label != own)
            if near:
                _d, label, layers = near[0]
                source_layers = next(l for lab, _n, _x, _y, l in pads if lab == own) \
                    if any(lab == own for lab, *_ in pads) else set(_layers())
                shared = [n for n in _layers() if _on(source_layers, n) and _on(layers, n)]
                ref, pad = label.rsplit('.', 1)
                rows.append({'net': source.group(2), 'layers': shared,
                             'from': {'reference': source.group(3), 'pad': source.group(1)},
                             'to': {'reference': ref, 'pad': pad}, 'via_track_end': True})
            continue
        if len(items) != 2 or not all(found) or found[0].group(2) != found[1].group(2):
            continue
        layers = []
        for name in _layers():
            on = [('PTH' in i['description'] or name in i['description']) for i in items]
            if all(on):
                layers.append(name)
        rows.append({'net': found[0].group(2), 'layers': layers,
                     'from': {'reference': found[0].group(3), 'pad': found[0].group(1)},
                     'to': {'reference': found[1].group(3), 'pad': found[1].group(1)}})
    return rows


# The copper layers a run may use, in preference order -- set per run from
# the board's own stack (``stack.copper_layers``) and the profile's
# ``layer_order`` (names: top, bottom, or the board's own inner-layer names).
# Before this, "bottom, then top" was hard-coded: right for one two-layer
# board, blind to every inner layer of a six-layer one.
_CONTEXT = {'layers': ['B.Cu', 'F.Cu']}


def _layers():
    return list(_CONTEXT['layers'])


def _use_layers(board, profile):
    """Set this run's layer order from the board stack and the profile."""
    names = stack.copper_layers(board)
    # Profiles speak the common language: top, bottom, or the board's own
    # inner-layer names (there is no standard for inner layers).
    wanted = [stack.resolve_layer(n, board) for n in (profile or {}).get('layer_order') or []]
    order = [n for n in wanted if n in names] + [n for n in names if n not in wanted]
    _CONTEXT['layers'] = order
    return order


def _net_tag(net):
    """A folder-safe, *unique* name for a net.

    Stripping punctuation alone made DT3_ENC_B- and DT3_ENC_B+ the same tag,
    so the second net's work landed on the first net's files (measured:
    SameFileError at the end of a 19-minute run).  Polarity is spelled out.
    """
    spelled = net.replace('+', '_pos').replace('-', '_neg')
    return re.sub(r'[^A-Za-z0-9]+', '-', spelled).strip('-')


def _via_snapper(board, profile_by_net):
    """``snap(net, x, y) -> (x, y) | None``: nearest legal via site within 2 mm.

    Straight-line escape points mostly land on copper (measured: 20 of 24
    escape requests refused "Via waypoint blocked" by the native router).
    The maze model's exact ``via_clear`` -- via land and drill against every
    other copper item, edge and hole -- picks a site the router can accept;
    the router still routes the legs and the gate still judges the board.
    """
    from . import maze
    from ..ir.sexpr import parse
    model = maze.BoardModel(parse(Path(board).read_text(encoding='utf-8')),
                            profile_by_net['profiles'], class_of=profile_by_net['class_of'])

    def snap(net, x, y, step=0.1, reach=2.0):
        if model.via_clear(net, x, y):
            return (x, y)
        for r in range(1, int(reach / step) + 1):
            ring = [(x + dx * step, y + dy * step)
                    for dx in range(-r, r + 1) for dy in range(-r, r + 1)
                    if max(abs(dx), abs(dy)) == r]
            ring.sort(key=lambda p: math.hypot(p[0] - x, p[1] - y))
            for cx, cy in ring:
                if model.via_clear(net, cx, cy):
                    return (round(cx, 4), round(cy, 4))
        return None
    return snap


def _variants(row, pads, escapes_mm=(3, 6, 10, 16, 24, 32, 40), snap=None):
    """Requests for one pad pair, cheapest first (sibling planner, generalized).

    1. Direct on every shared layer, in both directions -- the router's
       success can depend on which end it starts from.
    2. Escapes: the long run on one *main* layer, with a via a few
       millimetres from the end that starts on the other face.  A
       through-hole end may start on either face, so "leave the crowded
       connector on the far face, then drop to the main layer" is one of
       the shapes tried (it is how the human route of the measured board
       ran its last signals).  Transitions are proposals; the native router
       refuses a blocked via and the gate judges any candidate.
    """
    where = {label: (x, y, layers) for label, _net, x, y, layers in pads}
    ends = [row['from'], row['to']]
    seen = set()

    def emit(request):
        key = json.dumps(request, sort_keys=True)
        if key not in seen:
            seen.add(key)
            return request
        return None

    for a, b in (ends, ends[::-1]):
        for layer in row['layers']:
            r = emit({'from': a, 'to': b, 'layer': layer})
            if r:
                yield r
    for distance in escapes_mm:
        for main in _layers():
            for a, b in (ends, ends[::-1]):
                la, lb = (where.get('%s.%s' % (e['reference'], e['pad'])) for e in (a, b))
                if not la or not lb:
                    continue
                (xa, ya, layers_a), (xb, yb, layers_b) = la, lb
                length = math.hypot(xb - xa, yb - ya)
                if length < 2 * distance:
                    continue
                ux, uy = (xb - xa) / length, (yb - ya) / length
                starts = [l for l in _layers() if _on(layers_a, l)]
                def site(x, y):
                    point = snap(row['net'], x, y) if snap else (x, y)
                    return None if point is None else [round(point[0] * 1e6), round(point[1] * 1e6)]

                for first in starts:
                    transitions = []
                    if first != main:
                        at = site(xa + ux * distance, ya + uy * distance)
                        if at is None:
                            continue
                        transitions.append({'at_nm': at, 'layer': main})
                    if not _on(layers_b, main):
                        last = next(l for l in _layers() if _on(layers_b, l))
                        at = site(xb - ux * distance, yb - uy * distance)
                        if at is None:
                            continue
                        transitions.append({'at_nm': at, 'layer': last})
                    if transitions:
                        r = emit({'from': a, 'to': b, 'layer': first, 'transitions': transitions})
                        if r:
                            yield r


def _on(layers, name):
    """A pad's layer set reaches ``name`` (``*.Cu`` covers both faces)."""
    return name in layers or '*.Cu' in layers


def _board_pads(board):
    """``[(label, net, x, y, layers)]`` for every netted pad, from the maze model."""
    from . import maze
    from ..ir.sexpr import parse
    rules = campaign.project_rules(board)
    profile = maze.Profile(rules['track_width'], rules['clearance'], rules['hole_clearance'],
                           rules['hole_to_hole'], rules['via_drill'], rules['via_diameter'])
    model = maze.BoardModel(parse(Path(board).read_text(encoding='utf-8')), {'Default': profile})
    return [(p.label, p.net, p.x, p.y, set(p.layers)) for p in model.pads if p.net]


def _track_nets(board):
    text = Path(board).read_text(encoding='utf-8')
    return set(re.findall(r'\(segment\b.*?\(net "([^"]+)"\)', text, re.S))


def _measure(board):
    verdict = boards.verify(board)
    drc = campaign._drc(board, Path(board).parent / 'drc.json')
    return ({'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
             'drc_objects': len(drc.get('violations') or [])}, drc)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] != 'build':
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    distro = argv[argv.index('--distro') + 1] if '--distro' in argv else DEFAULT_DISTRO
    try:
        print(json.dumps(build(distro), indent=2))
    except (AutorouteError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
