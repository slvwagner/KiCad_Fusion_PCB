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

A Windows build of the same adapter (``autoroute.pns_windows``) replaces WSL
when ``KFR_NATIVE_ROOT`` is set and it is recorded (:func:`backend`).
"""

import contextvars
import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import AutorouteError, boards, campaign, disk, stack
from .. import telemetry

REPO = Path(__file__).resolve().parents[3]
BUILD_HOME = '~/.cache/kfr-pns-10.0.6'
DEFAULT_DISTRO = 'Ubuntu-24.04'
_PAD = re.compile(r'\bpad (\S+) \[([^\]]+)\] of (\S+)', re.IGNORECASE)
_NET = re.compile(r'\[([^\]]+)\]')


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


WSL_SLOTS = 2
_WSL_SERVICE_ERRORS = ('Catastrophic failure', 'connection attempt failed', 'Wsl/Service')


def _wsl_slot():
    """Hold one of ``WSL_SLOTS`` machine-wide slots for a wsl.exe launch.

    WSL refuses simultaneous launches past about three (measured: 1 of 4,
    5 of 8, 14 of 16 failed with "Catastrophic failure" / "A connection
    attempt failed"; 2 and 3 never did).  Parallel candidates -- threads in
    one pass and several passes side by side -- share these slots through
    lock files, so router calls queue while the Windows-side engine checks
    stay parallel.
    """
    import contextlib
    import os
    import tempfile
    try:
        import msvcrt
    except ImportError:                              # not Windows: nothing to share
        return contextlib.nullcontext()

    @contextlib.contextmanager
    def held():
        folder = Path(tempfile.gettempdir()) / 'kfr-wsl-slots'
        folder.mkdir(exist_ok=True)
        while True:
            for i in range(WSL_SLOTS):
                handle = open(folder / ('slot-%d' % i), 'a+b')
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    handle.close()
                    continue
                try:
                    yield i
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    handle.close()
                return
            time.sleep(0.2)
    return held()


def _wsl(distro, script, timeout, attempts=4):
    # The script travels on stdin: wsl.exe mangles a multi-line argument
    # (measured: only fragments of the first build script ran).
    # Bytes, not text: Windows text mode turns '\n' into '\r\n' on stdin.
    for attempt in range(attempts):
        with _wsl_slot():
            run = subprocess.run(['wsl.exe', '-d', distro, '--', 'bash', '-s'],
                                 input=script.replace('\r\n', '\n').encode('utf-8'),
                                 capture_output=True, timeout=timeout)
        out = run.stdout.decode('utf-8', 'replace')
        err = run.stderr.decode('utf-8', 'replace')
        # WSL writes its own service errors as UTF-16; a transient one is retried
        said = (out + err).replace('\x00', '')
        if run.returncode != 0 and any(m in said for m in _WSL_SERVICE_ERRORS) \
                and attempt + 1 < attempts:
            time.sleep(2.0 * (attempt + 1))
            continue
        return run.returncode, out, err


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


_WSL_CHECKED = set()


def require_wsl(distro=DEFAULT_DISTRO):
    """The native router's precondition, checked: WSL present and ``distro`` installed.

    A missing ``wsl.exe`` or distribution is a tooling failure (exit 2) with a
    message that says so -- before, it surfaced as "pns_route_probe missing or
    changed", which sent the reader to the wrong fix.
    """
    if distro in _WSL_CHECKED:
        return
    if shutil.which('wsl.exe') is None:
        raise AutorouteError('the native router needs WSL, and wsl.exe is not on PATH; '
                             'install WSL and the %s distribution' % distro)
    run = subprocess.run(['wsl.exe', '--list', '--quiet'], capture_output=True, timeout=60)
    # wsl.exe writes its own listing as UTF-16
    listing = run.stdout.decode('utf-16-le', 'replace').replace(chr(0), '')
    names = {line.strip() for line in listing.splitlines() if line.strip()}
    if distro not in names:
        raise AutorouteError('the native router needs the WSL distribution %r; installed: %s'
                             % (distro, ', '.join(sorted(names)) or 'none'))
    _WSL_CHECKED.add(distro)


def resolve(distro=DEFAULT_DISTRO):
    """The recorded binary path, re-hashed in WSL now; raises if it moved."""
    require_wsl(distro)
    asset = _record().get('pns_route_probe')
    if not asset:
        raise AutorouteError('no pns_route_probe in toolchain.json; run '
                             '"python -m kicad_fusion.autoroute.pns build"')
    code, out, _err = _wsl(distro, 'sha256sum ' + asset['install'], timeout=120)
    if code != 0 or not out.startswith(asset['sha256']):
        raise AutorouteError('pns_route_probe missing or changed in WSL: ' + asset['install'])
    return asset['install']


def backend():
    """``'windows'`` or ``'wsl'``: which build of the adapter runs the trials.

    ``KFR_PNS_BACKEND`` chooses explicitly.  Unset, the Windows build is used
    when ``KFR_NATIVE_ROOT`` is set and ``toolchain.json`` records it
    (``pns_route_probe_windows``) -- it replays recorded WSL trials identically
    and has no WSL launch limit.  There is no silent fallback: a chosen build
    that is missing or whose hash moved is a tooling failure.
    """
    import os
    chosen = os.environ.get('KFR_PNS_BACKEND', '').strip().lower()
    if chosen in ('wsl', 'windows'):
        return chosen
    if chosen:
        raise AutorouteError('KFR_PNS_BACKEND must be "wsl" or "windows", not %r' % chosen)
    if os.name == 'nt' and os.environ.get('KFR_NATIVE_ROOT') and _record().get('pns_route_probe_windows'):
        return 'windows'
    return 'wsl'


def resolve_windows():
    """The recorded Windows binary, re-hashed now; raises if it is missing or moved."""
    import hashlib
    from . import pns_windows
    asset = _record().get('pns_route_probe_windows')
    if not asset:
        raise AutorouteError('no pns_route_probe_windows in toolchain.json; run '
                             '"python -m kicad_fusion.autoroute.pns_windows all"')
    try:
        exe, _dirs = pns_windows.native_binary()
    except Exception as error:                       # unset root or not built
        raise AutorouteError(str(error))
    if hashlib.sha256(exe.read_bytes()).hexdigest() != asset['sha256']:
        raise AutorouteError('pns_route_probe.exe changed since it was recorded: %s' % exe)
    return exe


def _route_windows(board, request, candidate, report, timeout):
    from . import pns_windows
    with telemetry.span('autoroute.pns.call', category='analysis',
                        attributes={'backend': 'windows'}) as span:
        started = time.perf_counter()
        resolve_windows()
        timing = {'resolve': time.perf_counter() - started}
        try:
            code, data, call = pns_windows.route_native(board, request, candidate, report, timeout)
        except pns_windows.NativeDialogError as error:   # a box no one clicks: tooling failure
            raise AutorouteError(str(error))
        timing['call'] = call
        routing_ms = data.get('routing_ms')
        timing['routing'] = routing_ms / 1000.0 if isinstance(routing_ms, (int, float)) else None
        data['timing_s'] = timing
        Path(report).with_name('timing.json').write_text(
            json.dumps({'schema_version': 1, 'exit': code, 'backend': 'windows',
                        'timing_s': timing}, indent=2) + '\n', encoding='utf-8')
        span['attributes']['exit'] = code
        span['measurements'].update({'pns.%s_seconds' % key: telemetry.measurement(value, 's')
                                     for key, value in timing.items() if value is not None})
    return code, data


def route(board, request, candidate, report, distro=DEFAULT_DISTRO, timeout=120):
    """Run the adapter once; return ``(exit_code, report_dict)``.

    0 = candidate written, 3 = did not reach the target, 2 = refused/error.
    The board's ``.kicad_pro`` must sit beside it (the adapter requires it).

    Every call is timed by phase and the split goes into the report as
    ``timing_s`` and into the event log as an ``analysis`` span, so whether a
    native Windows build would be faster is decided on measurements:
    ``resolve`` (binary re-hash in WSL), ``paths`` (``wslpath``), ``wsl_start``
    (the routing call's wall time outside its own shell), ``inside`` (virtual
    display + process start + board load + routing + save, timed by the shell
    in WSL), and ``routing`` (the adapter's own ``routing_ms``).

    On the Windows build (:func:`backend`) the same contract holds; its
    timing is ``resolve`` (re-hash), ``call`` and ``routing``.
    """
    if backend() == 'windows':
        return _route_windows(board, request, candidate, report, timeout)
    with telemetry.span('autoroute.pns.call', category='analysis',
                        attributes={'distro': distro}) as span:
        timing = {}
        started = time.perf_counter()
        binary = resolve(distro)
        timing['resolve'] = time.perf_counter() - started
        started = time.perf_counter()
        args = linux_paths(distro, board, request, candidate, report)
        timing['paths'] = time.perf_counter() - started
        # Throwaway KiCad config/documents homes per run: the engine never reads
        # or writes the user's own KiCad settings.
        command = ('t0=$(date +%%s%%N); cfg=$(mktemp -d); doc=$(mktemp -d)\n'
                   'xvfb-run -a env KICAD_CONFIG_HOME="$cfg" KICAD_DOCUMENTS_HOME="$doc" '
                   '"%s" "%s" "%s" "%s" "%s"\nrc=$?\nt1=$(date +%%s%%N)\nrm -rf "$cfg" "$doc"\n'
                   'echo "KFR_TIMING $t0 $t1" >&2\nexit $rc\n'
                   % ((binary,) + tuple(args)))
        started = time.perf_counter()
        code, out, err = _wsl(distro, command, timeout=timeout)
        call = time.perf_counter() - started
        data = json.loads(Path(report).read_text(encoding='utf-8')) if Path(report).is_file()             else {'error': (err or out)[-800:]}
        timing.update(_call_split(call, err, data))
        data['timing_s'] = timing
        # Beside the adapter's own report, so every caller's trial keeps it.
        Path(report).with_name('timing.json').write_text(
            json.dumps({'schema_version': 1, 'exit': code, 'timing_s': timing}, indent=2) + '\n',
            encoding='utf-8')
        span['attributes']['exit'] = code
        span['measurements'].update({'pns.%s_seconds' % key: telemetry.measurement(value, 's')
                                     for key, value in timing.items() if value is not None})
    return code, data


def _call_split(call, err, data):
    """Split one routing call's wall time; ``None`` where a part was not reported."""
    mark = re.search(r'KFR_TIMING (\d+) (\d+)', err or '')
    inside = (int(mark.group(2)) - int(mark.group(1))) / 1e9 if mark else None
    routing_ms = data.get('routing_ms')
    return {'call': call, 'inside': inside,
            'wsl_start': call - inside if inside is not None else None,
            'routing': routing_ms / 1000.0 if isinstance(routing_ms, (int, float)) else None}


def movable_nets(tracked, ground, net, protected=()):
    """The nets the router may shove while routing ``net``: every routed signal
    net except the ground nets, ``net`` itself and the protected ones."""
    blocked = set(ground) | set(protected) | {net}
    return sorted(n for n in tracked if n not in blocked)


def shorten_targets(detours, nets=None, protected=()):
    """The nets the shortener may re-route, worst detour first, each once.

    Never a protected net: a length-matched net is a detour on purpose, and a
    pair that ran around an obstacle would be re-routed single-ended.
    """
    protected = set(protected)
    return [n for n in dict.fromkeys(d['net'] for d in detours)
            if (nets is None or n in nets) and n not in protected]


def gate_clauses(state, after, clusters):
    """The link closer's gate: opens fall, non-silk DRC holds, no net opens."""
    return {'unconnected_falls': after['unconnected'] < state['unconnected'],
            'non_silk_held': after['non_silk'] <= state['non_silk'],
            'no_net_opened': not clusters['opened'] and not clusters['only_before']}


def native_verdict(quick, base, net, ground):
    """``(clauses, wants_stitch)``: one candidate judged by the native check alone.

    ``quick`` and ``base`` are the native readings ``(after, clusters)`` of the
    candidate and of the board it started from.  ``wants_stitch`` is the link
    closer's escape: the link closed but split a pour, which a contact via may
    mend -- such a candidate goes on to the engine whatever its clauses say.
    """
    (after, clusters), (base_after, base_clusters) = quick, base
    differ = boards.clusters_differ(base_clusters, clusters)
    clauses = gate_clauses(base_after, after, differ)
    wants_stitch = bool(after['unconnected'] >= base_after['unconnected']
                        and net in differ['closed'] and ground)
    return clauses, wants_stitch


def native_refuses(clauses, wants_stitch, number, audit_every):
    """May this candidate be dropped on the native verdict alone?

    Only when a clause failed, the stitch escape does not apply, and it is not
    an audited candidate (every ``audit_every``-th by trial number goes to the
    engine too, so a native check that refuses wrongly is found out).
    """
    return not all(clauses.values()) and not wants_stitch and number % audit_every != 0


NATIVE_CHECK_TIMEOUT_S = 120      # the check takes seconds; a hung one must not stall a batch


def native_precheck(profile):
    """A function ``(candidate, folder) -> (after, clusters) or None``, or ``None`` when unavailable.

    One native process answers what the gate asks of three engine processes
    (``native_ops.check``; measured equal on real candidates, and about twice
    as fast).  It is used to *refuse* only: most candidates are refused, and
    those need no engine check; a candidate it passes is still judged by the
    engine before it is kept.  It judges against its own reading of the
    starting board, so a constant difference between the two instruments (it
    runs under empty KiCad settings, without the user's global libraries)
    cancels.  Every ``native_audit_every``-th candidate is judged by both
    whatever the native verdict; one differing verdict switches the pre-check
    off for the rest of the pass, and the pass report counts all of it
    (``native_check``).  On only when the profile says
    ``"search": {"native_precheck": true}`` -- and then not when the Windows
    build is not the backend, or when its executable is missing or not the
    recorded one.
    A check that fails to run returns ``None``: the engine judges alone, and
    the entry says the native check failed.
    """
    # opt-in: it pays only where many routed candidates are rejected.  Measured
    # on a two-layer link pass: 99 of 106 candidates failed in the router and
    # never reached a check, the native check refused none of the rest, and
    # the pass took 720 s with it against 572 s without (docs/findings.md).
    if ((profile or {}).get('search') or {}).get('native_precheck') is not True or backend() != 'windows':
        return None
    from . import native_ops
    try:
        native_ops.binary()
    except Exception:
        return None

    def check(candidate, folder):
        try:
            if Path(folder).exists():
                shutil.rmtree(folder)            # a retried trial number: never an old result
            got = native_ops.check(candidate, folder, save=False, timeout=NATIVE_CHECK_TIMEOUT_S)
        except Exception:
            return None
        drc = got['drc']
        return ({'unconnected': got['unconnected'], 'non_silk': campaign.non_silk(drc),
                 'drc_objects': len(drc.get('violations') or [])}, got['clusters'])
    return check


class OncePerBoard:
    """Call ``read(board)`` once per board path, however many threads ask.

    Parallel candidates all need the same reading of the board they started
    from.  Each asking for it started its own engine process on one project,
    and the engine's project lock file then failed to be removed -- reported
    in a modal window that blocked the run (measured on the native router,
    where eight candidates finish together; under WSL they trickled in).
    """

    def __init__(self, read):
        import threading
        self._read, self._lock, self._seen = read, threading.Lock(), {}

    def __call__(self, board):
        key = str(board)
        with self._lock:
            if key not in self._seen:
                self._seen[key] = self._read(board)
            return self._seen[key]


@telemetry.routing_pass('autoroute.pns_links')
def close(board_path, work, out_board, profile, distro=DEFAULT_DISTRO, max_variants=40,
          priority=(), reverse_rows=False, modes=('shove', 'walkaround'), group_rows=False,
          protected=()):
    """Gate-accept native PNS routes for every open pad pair; ``(code, report)``.

    ``protected`` -- nets this pass neither routes nor moves (a differential
    pair routed as a pair): their open rows are skipped, not finished
    single-ended, and they are never in the movable set, so the adapter locks
    their tracks and refuses any edit of them.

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
    jobs = parallel_jobs(profile)
    power_width = campaign.power_width(profile, rules)
    work.mkdir(parents=True, exist_ok=True)
    keep_boards, floor_gb = disk.keep_rejected(profile), disk.min_free(profile)
    disk.require_space(work, floor_gb)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, drc = _measure(current)
    report = {'schema_version': 1, 'input': {'path': str(board_path),
              'sha256': campaign.sha(board_path)}, 'baseline': state, 'links': []}
    attempt_no = 0
    pads = _board_pads(current)
    from . import maze
    # one profile per netclass in use (campaign.net_classes), power nets only widened
    maze_profiles, class_of = campaign.class_profiles(board_path, rules, power, power_width)
    clusters_once = OncePerBoard(boards.net_clusters)
    precheck = native_precheck(profile)
    report['native_precheck'] = bool(precheck)
    # refused: dropped on the native check alone; confirmed / disagreed: judged
    # by both, same or different verdict; failed: the native check did not run
    tally = {'refused': 0, 'confirmed': 0, 'disagreed': 0, 'failed': 0}
    audit_every = max(1, int(((profile or {}).get('search') or {}).get('native_audit_every', 10)))
    native_base = OncePerBoard(lambda b: precheck(b, work / ('native-base-' + campaign.sha(b)[:16])))
    protected = set(protected)
    rows = [r for r in _pad_rows(drc, pads) if r['net'] not in protected]
    priority = tuple(n for n in priority if n not in protected)
    if group_rows and priority:
        # Aim the priority nets' links by the engine's own pad groups, not by
        # the items DRC names: any pad of one group may join any pad of the
        # other, and the nearest pair is not always routable (measured: J8-J9
        # needed 70 shoves that then blocked the next link; J10-J9 is as short).
        members = boards.cluster_members(current)
        grouped = [r for net in priority
                   for r in group_link_rows(members.get(net) or [], pads, net)]
        if grouped:
            rows = grouped + [r for r in rows if r['net'] not in priority]
    if reverse_rows:
        # The order links claim corridors in decides which of them fit
        # (measured: after one path rip, J8-J9 then J7-J6 left J7-J6 open,
        # while J7-J6 first closed); the reverse order is the cheap retry.
        rows.reverse()
    # Nets named in ``priority`` go first: after a rip-up the target link
    # must claim the freed corridor before the ripped nets come back.
    # ``priority`` is an ORDER: listed nets go first, in the listed order
    # (a planned outside-in order is what a link-by-link router needs --
    # measured: report order boxed the second connector group in).
    rank = {net: i for i, net in enumerate(priority)}
    rows.sort(key=lambda r: rank.get(r['net'], len(rank)))
    joined = set()
    for row in rows:
        if row.get('join') is not None and row['join'] in joined:
            continue                  # an alternative for a join already made
        snap = _via_snapper(current, {'profiles': maze_profiles, 'class_of': class_of})
        net = row['net']
        width = maze_profiles[class_of.get(net, 'Default')].track_width
        movable = movable_nets(_track_nets(current), ground, net, protected)
        link = {'net': net, 'from': row['from'], 'to': row['to'], 'tries': []}
        def trial(variant, mode, number):
            """One candidate, start to verdict, in its own folder -- safe to run
            beside others (each owns try-NN; the engine runs per process)."""
            trial_dir = work / ('try-%02d' % number)
            copy_electronics(current.parent, trial_dir)
            cand = trial_dir / ('candidate-' + board_path.name)
            shutil.copyfile(current.with_suffix('.kicad_pro'), cand.with_suffix('.kicad_pro'))
            request = trial_dir / 'request.json'
            request.write_text(json.dumps(dict(
                variant, width_nm=int(round(width * 1e6)), movable_nets=movable, mode=mode,
                via_diameter_nm=int(round(maze_profiles[class_of.get(net, 'Default')].via_diameter * 1e6)),
                via_drill_nm=int(round(maze_profiles[class_of.get(net, 'Default')].via_drill * 1e6))), indent=2),
                encoding='utf-8')
            code, run = route(trial_dir / board_path.name, request, cand,
                              trial_dir / 'run.json', distro)
            # 'trial' names the folder: a batch's entries after the winner are
            # not reported, so entry order does not give the number
            entry = {'trial': trial_dir.name, 'layer': variant['layer'], 'mode': mode, 'exit': code,
                     'from': variant['from'], 'transitions': variant.get('transitions', []),
                     'failure': run.get('failure_reason') or run.get('error'),
                     'timing_s': run.get('timing_s'),
                     'changes': len(run.get('changes') or [])}
            if code == 0:
                before_clusters = clusters_once(current)
                quick_clauses = None
                if precheck and not tally['disagreed']:
                    # The native check judges the candidate against its *own*
                    # reading of the starting board, never against the
                    # engine's: the two run under different KiCad settings, and
                    # a constant difference between them must cancel, not
                    # refuse every candidate.
                    quick = precheck(cand, trial_dir / 'native-check')
                    base = native_base(current) if quick is not None else None
                    if quick is None or base is None:
                        tally['failed'] += 1
                        entry['native_check'] = {'failed': True}
                    else:
                        quick_after, base_after = quick[0], base[0]
                        quick_clauses, wants_stitch = native_verdict(quick, base, net, ground)
                        entry['native_check'] = {'after': quick_after, 'baseline': base_after,
                                                 'clauses': quick_clauses}
                        if native_refuses(quick_clauses, wants_stitch, number, audit_every):
                            # refused by the native check: no engine check is
                            # spent on it.  (A candidate it passes is still
                            # judged by the engine below before it is kept.)
                            tally['refused'] += 1
                            entry.update(after=quick_after, clauses=quick_clauses, accepted=False,
                                         checked_by='native', board=str(cand), sha256=campaign.sha(cand))
                            return entry, cand
                after, cand_drc = _measure(cand)
                clusters = boards.clusters_differ(before_clusters, boards.net_clusters(cand))
                if quick_clauses is not None:
                    # both checks judged the same board, each against its own
                    # baseline: their verdicts must be the same.  A difference
                    # is evidence against the native check; it is said, counted
                    # and ends the pre-check for the rest of this pass.
                    agrees = quick_clauses == gate_clauses(state, after, clusters)
                    entry['native_check']['agrees'] = agrees
                    tally['confirmed' if agrees else 'disagreed'] += 1
                # the pour that split, as the engine reports it (links._pour_rows) -- not the
                # alphabetically first ground net
                from .links import _pour_rows
                split = sorted(_pour_rows(cand_drc or {}, ground)) if ground else []
                if after['unconnected'] >= state['unconnected'] and net in clusters['closed']                         and split:
                    # The link closed but its copper cut a pour into a
                    # stranded piece (measured: a B.Cu route split the GND
                    # pour at two connectors).  Re-stitch the pour with
                    # gated contact vias and judge the *combined* move.
                    from . import contact_via
                    stitched = trial_dir / 'stitched' / cand.name
                    copy_electronics(trial_dir, stitched.parent)
                    # Undecorated: a candidate is not a verified checkpoint yet.
                    _code, stitch = contact_via.stitch.__wrapped__(cand, trial_dir / 'stitch', stitched,
                                                                   net=split[0])
                    entry['stitch'] = {'kept_vias': stitch['kept_vias'],
                                       'verdict': stitch['verdict']}
                    if stitch['kept_vias']:
                        cand = stitched
                        after, _ = _measure(cand)
                        clusters = boards.clusters_differ(before_clusters,
                                                          boards.net_clusters(cand))
                clauses = gate_clauses(state, after, clusters)
                entry.update(after=after, clauses=clauses, accepted=all(clauses.values()),
                             checked_by='engine', board=str(cand), sha256=campaign.sha(cand))
            return entry, cand

        # Candidates in parallel batches: every candidate that is *kept* has
        # passed the engine (a geometric pre-check cannot predict its refusals
        # -- fastfail.py; the native check above can, and only refuses), so
        # the rest of the time saved is running them side by side.  The first accepted
        # candidate *in the original order* wins, so the result does not
        # depend on which process finished first.
        pairs = [(v, m) for v in list(_variants(row, pads, snap=snap))[:max_variants] for m in modes]
        for batch_start in range(0, len(pairs), jobs):
            batch = pairs[batch_start:batch_start + jobs]
            disk.require_space(work, floor_gb)
            numbers = list(range(attempt_no + 1, attempt_no + 1 + len(batch)))
            attempt_no += len(batch)
            if jobs > 1 and len(batch) > 1:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                    tasks = [(_in_context(trial), (v, m, n)) for (v, m), n in zip(batch, numbers)]
                    results = list(pool.map(lambda t: t[0](*t[1]), tasks))
            else:
                results = [trial(v, m, n) for (v, m), n in zip(batch, numbers)]
            won = None
            for (entry, cand), number in zip(results, numbers):
                link['tries'].append(entry)
                if entry.get('accepted'):
                    won = (entry, cand, number)
                    break
            if won:
                entry, cand, number = won
                # The accepted candidate becomes the next input, under the
                # board's own name so the next run finds its project.
                nxt = work / ('accepted-%02d' % number)
                copy_electronics(current.parent, nxt)
                shutil.copyfile(cand, nxt / board_path.name)
                current, state = nxt / board_path.name, entry['after']
            if not keep_boards:
                # only an accepted board is read again (copied above); a
                # rejected one stays evidence through its report and sha256
                for (entry, _cand), number in zip(results, numbers):
                    disk.prune_trial(work / ('try-%02d' % number))
                    entry['board_pruned'] = True
            if won:
                break
        link['accepted'] = bool(link['tries'] and link['tries'][-1].get('accepted'))
        if link['accepted'] and row.get('join') is not None:
            joined.add(row['join'])
        report['links'].append(link)
    report['final'] = state
    if precheck:
        report['native_check'] = dict(tally, audit_every=audit_every,
                                      switched_off=bool(tally['disagreed']))
    kept = sum(1 for link in report['links'] if link['accepted'])
    report['kept_links'] = kept
    if kept:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        campaign.write_output(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    tries = [t for link in report['links'] for t in link['tries']]
    tooling = [t for t in tries if tooling_failure(t)]
    report['tooling_failures'] = len(tooling)
    if tries and len(tooling) == len(tries):
        # not one trial reached the router: that is exit 2, not a finding
        # (found in review 2026-11-20: it used to read as no_link_closed, 5)
        report['verdict'] = 'tooling_failure'
        report['tooling_example'] = tooling[0].get('failure')
        (work / 'pns.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                       encoding='utf-8')
        return 2, report
    report['verdict'] = ('complete' if not state['unconnected'] else
                         'improved' if kept else 'no_link_closed')
    (work / 'pns.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                   encoding='utf-8')
    return (0 if not state['unconnected'] else 5), report


# Adapter refusals that are routing outcomes: the router reached the board and
# wanted to change something the request protects (native/pns guard checks).
_ROUTING_REFUSALS = ('protected net', 'locked item', 'grouped-track', 'protected or mixed chain',
                     'native collision', 'moved chain anchors')


def tooling_failure(entry):
    """Did this trial fail before routing (exit 2 for a reason that is not a guard)?"""
    if entry.get('exit') != 2:
        return False
    reason = str(entry.get('failure') or '').lower()
    return not any(key in reason for key in _ROUTING_REFUSALS)


@telemetry.routing_pass('autoroute.pns_shorten')
def shorten(board_path, work, out_board, profile, nets=None, distro=DEFAULT_DISTRO,
            min_saving_mm=1.0, protected=()):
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
    power_width = campaign.power_width(profile, rules)
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, _drc = _measure(current)
    quality = route_quality.analyze(copper.read_copper(current))
    report = {'schema_version': 1, 'input': {'path': str(board_path),
              'sha256': campaign.sha(board_path)}, 'baseline': state,
              'quality_before': quality['totals'], 'nets': []}
    protected = set(protected)
    targets = shorten_targets(quality['detours'], nets, protected)
    # one profile per netclass in use (campaign.net_classes), power nets only widened
    maze_profiles, class_of = campaign.class_profiles(board_path, rules, power, power_width)
    attempt_no = 0
    for net in targets:
        pads = [p for p in _board_pads(current) if p[1] == net]
        entry = {'net': net, 'pads': [p[0] for p in pads], 'candidates': []}
        if len(pads) != 2:
            before_len = route_quality.analyze(copper.read_copper(current))['per_net'][net]['length_mm']
            entry['length_before_mm'] = before_len
            tag = _net_tag(net)
            # First the detoured PATHS alone, worst first: rip one path (and
            # the stubs it leaves) and let the gated link pass close that one
            # gap.  Measured 2026-11-05: ripping a whole six-pad net could not
            # be re-linked (opens rose), while the finding was one path.
            entry['paths'] = []
            objects = copper.read_copper(current)
            for n_path, detour in enumerate(d for d in route_quality.analyze(objects)['detours']
                                            if d['net'] == net):
                uuids = [s['uuid'] for s in detour['segments'] if s.get('uuid')]
                rip = detour_rip_set(objects, net, uuids)
                path = {'length_mm': detour['length_mm'],
                        'reference_length_mm': detour['reference_length_mm'],
                        'ripped': len(rip)}
                entry['paths'].append(path)
                ptag = '%s-path%d' % (tag, n_path + 1)
                ripped = work / ('rip-' + ptag) / board_path.name
                copy_electronics(current.parent, ripped.parent)
                rip_list = work / ('rip-' + ptag) / 'uuids.json'
                rip_list.write_text(json.dumps(rip), encoding='utf-8')
                boards._run_worker('clean-dangling', current, ripped, rip_list)
                routed = None
                for order, reverse in (('', False), ('-reverse', True)):
                    _code, routed = close.__wrapped__(
                        ripped, work / ('relink-' + ptag + order),
                        work / ('relink-' + ptag + order) / 'out' / board_path.name,
                        profile, distro=distro, priority=(net,), reverse_rows=reverse,
                        protected=protected,
                        # inside freed space, route around first: a shove pushed a
                        # neighbour net into the corridor the second link needed
                        # (measured on the +24V path rip, 2026-11-06)
                        modes=('walkaround', 'shove'), group_rows=True)
                    path['relink' + order] = routed.get('final')
                    if routed.get('output') and \
                            routed['final']['unconnected'] <= state['unconnected']:
                        break
                if not routed.get('output'):
                    path['verdict'] = 'not_relinked'
                    continue
                trial = work / ('judged-' + ptag) / board_path.name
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
                path.update(clauses=clauses, length_after_mm=length)
                if all(clauses.values()):
                    nxt = work / ('accepted-' + ptag)
                    copy_electronics(trial.parent, nxt)
                    current, state = nxt / board_path.name, after
                    path['verdict'] = 'accepted'
                    entry.update(accepted=True, length_after_mm=length, mode='path')
                    before_len = length
                    objects = copper.read_copper(current)
                else:
                    path['verdict'] = 'refused'
            if entry.get('accepted'):
                report['nets'].append(entry)
                continue
            # Then the whole net: rip all of it and let the gated link pass
            # reconnect its pad pairs (this net first); keep the result only
            # when the whole board passes the gate and the net got shorter.
            ripped = work / ('rip-' + tag) / board_path.name
            copy_electronics(current.parent, ripped.parent)
            boards._run_worker('delete-nets', current, ripped, json.dumps([net]))
            _code, routed = close.__wrapped__(ripped, work / ('relink-' + tag),
                                              work / ('relink-' + tag) / 'out' / board_path.name,
                                              profile, distro=distro, priority=(net,),
                                              protected=protected)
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
        snap = _via_snapper(ripped, {'profiles': maze_profiles, 'class_of': class_of})
        width = maze_profiles[class_of.get(net, 'Default')].track_width
        movable = movable_nets(_track_nets(ripped), ground, net, protected)
        found, trial_dirs = [], []
        disk.require_space(work, disk.min_free(profile))
        for variant in _variants(row, _board_pads(ripped), snap=snap):
            for mode in ('walkaround', 'shove'):
                attempt_no += 1
                trial_dir = work / ('try-%03d' % attempt_no)
                trial_dirs.append(trial_dir)
                copy_electronics(ripped.parent, trial_dir)
                trial = trial_dir / ('candidate-' + board_path.name)
                shutil.copyfile(ripped.with_suffix('.kicad_pro'), trial.with_suffix('.kicad_pro'))
                request = trial_dir / 'request.json'
                request.write_text(json.dumps(dict(
                    variant, width_nm=int(round(width * 1e6)), movable_nets=movable, mode=mode,
                    via_diameter_nm=int(round(maze_profiles[class_of.get(net, 'Default')].via_diameter * 1e6)),
                    via_drill_nm=int(round(maze_profiles[class_of.get(net, 'Default')].via_drill * 1e6))), indent=2), encoding='utf-8')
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
        if not disk.keep_rejected(profile):
            for folder in trial_dirs:      # an accepted board was copied out above
                disk.prune_trial(folder)
        report['nets'].append(entry)
    report['final'] = state
    report['quality_after'] = route_quality.analyze(copper.read_copper(current))['totals']
    report['kept_links'] = sum(1 for e in report['nets'] if e.get('accepted'))
    if report['kept_links']:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        campaign.write_output(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = 'improved' if report['kept_links'] else 'no_detour_shortened'
    (work / 'shorten.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                       encoding='utf-8')
    return 0, report


@telemetry.routing_pass('autoroute.pns_ripup')
@telemetry.routing_pass('autoroute.pns_shorten_ripup')
def shorten_with_ripup(board_path, work, out_board, profile, net, distro=DEFAULT_DISTRO, protected=()):
    """Shorten a *connected* but detoured net by clearing its corridor first.

    :func:`shorten` re-routes the net alone and keeps the old route when no
    shorter one fits (measured: two signal detours "kept, no shorter gated
    route").  :func:`rip_and_route` clears blockers, but only for an *open*
    net.  This composes them: delete the net (it becomes open), let
    :func:`rip_and_route` rip the corridor's blockers and route the net and
    them again, and keep the result only when it beats the board it started
    from -- opens not up, non-silk DRC not up, no net split, and this net
    shorter.  Returns ``(code, report)``; the input is never written.
    """
    from ..review.playground import copy_electronics
    from ..verify import copper, route_quality
    if net in set(protected):
        raise AutorouteError('net %s is protected: it is not ripped' % net)
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    work.mkdir(parents=True, exist_ok=True)
    start = work / 'input' / board_path.name
    copy_electronics(board_path.parent, start.parent)
    state, _drc = _measure(start)
    before_len = route_quality.analyze(copper.read_copper(start))['per_net'][net]['length_mm']
    report = {'schema_version': 1, 'net': net, 'baseline': state,
              'length_before_mm': before_len}
    opened = work / 'opened' / board_path.name
    copy_electronics(start.parent, opened.parent)
    boards._run_worker('delete-nets', start, opened, json.dumps([net]))
    try:
        _code, ripped = getattr(rip_and_route, '__wrapped__', rip_and_route)(opened, work / 'ripup',
                                                 work / 'ripup' / 'out' / board_path.name,
                                                 profile, net, distro=distro, protected=protected)
    except AutorouteError as error:
        ripped = {'error': str(error)}
    report['ripup'] = {k: ripped.get(k) for k in ('verdict', 'blockers', 'final', 'error')}
    candidate = Path(ripped['output']['path']) if ripped.get('output') else None
    if candidate is None:
        report['verdict'] = 'no_shorter_route'
        (work / 'shorten-ripup.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                                 encoding='utf-8')
        return 5, report
    after, _ = _measure(candidate)
    length = route_quality.analyze(copper.read_copper(candidate))['per_net'].get(net, {}).get(
        'length_mm', float('inf'))
    clusters = boards.clusters_differ(boards.net_clusters(start), boards.net_clusters(candidate))
    clauses = {'opens_not_increased': after['unconnected'] <= state['unconnected'],
               'non_silk_held': after['non_silk'] <= state['non_silk'],
               'no_net_opened': not clusters['opened'] and not clusters['only_before'],
               'shorter': length < before_len - 0.5}
    report.update(after=after, length_after_mm=round(length, 2), clauses=clauses)
    if all(clauses.values()):
        campaign.write_output(candidate, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
        report['verdict'] = 'shortened'
    else:
        report['verdict'] = 'refused'
    (work / 'shorten-ripup.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                             encoding='utf-8')
    return (0 if report.get('output') else 5), report


def rip_and_route(board_path, work, out_board, profile, net, distro=DEFAULT_DISTRO,
                  band_mm=3.0, max_blockers=6, protected=()):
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
    protected = set(protected)
    if net in protected:
        raise AutorouteError('net %s is protected: it is not finished single-ended' % net)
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
    # a protected net is never the blocker that gets ripped
    blockers = _corridor_nets(start, a, b, band_mm, exclude=ground | protected | {net})[:max_blockers]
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
                                          profile, distro=distro, priority=(net,),
                                          protected=protected)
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
            campaign.write_output(judged, out_board)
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


def group_link_rows(groups, pads, net, alternatives=3):
    """Link rows that join a net's separate pad groups, shortest tree first.

    ``groups`` are the engine's pad groups for ``net`` (``cluster_members``);
    ``pads`` is ``[(label, net, x, y, layers)]``.  Kruskal over the groups
    picks, for each join the tree needs, the nearest cross-group pad pair;
    the next ``alternatives`` nearest pairs between the same two sides follow
    it, tagged with the same ``join`` so the link pass stops at the first one
    that is accepted.  Pairs sharing no copper layer are skipped."""
    where = {label: (x, y, layers) for label, n, x, y, layers in pads if n == net}
    groups = [[p for p in g if p in where] for g in groups]
    groups = [g for g in groups if g]
    if len(groups) < 2:
        return []
    owner = list(range(len(groups)))

    def find(i):
        while owner[i] != i:
            owner[i] = owner[owner[i]]
            i = owner[i]
        return i

    def shared(a, b):
        return [n for n in _layers() if _on(where[a][2], n) and _on(where[b][2], n)]

    pairs = sorted((math.hypot(where[a][0] - where[b][0], where[a][1] - where[b][1]), a, b, i, j)
                   for i in range(len(groups)) for j in range(i + 1, len(groups))
                   for a in groups[i] for b in groups[j] if shared(a, b))
    rows, join = [], 0
    for _d, a, b, i, j in pairs:
        ri, rj = find(i), find(j)
        if ri == rj:
            continue
        side_i = {k for k in range(len(groups)) if find(k) == ri}
        side_j = {k for k in range(len(groups)) if find(k) == rj}
        options = [(a2, b2) for _d2, a2, b2, i2, j2 in pairs
                   if (i2 in side_i and j2 in side_j) or (i2 in side_j and j2 in side_i)]
        for a2, b2 in options[:1 + alternatives]:
            (ra, pa), (rb, pb) = a2.rsplit('.', 1), b2.rsplit('.', 1)
            rows.append({'net': net, 'layers': shared(a2, b2), 'join': join,
                         'from': {'reference': ra, 'pad': pa},
                         'to': {'reference': rb, 'pad': pb}})
        owner[ri] = rj
        join += 1
    return rows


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
        if len(items) == 2 and pads and not any(found) \
                and not any(i.get('description', '').startswith('Zone ') for i in items):
            # Track-to-track: DRC names the nearest items, so a pad whose own
            # tracks lie between it and the other group is reported by a
            # track (measured after a path rip: a 0.16 mm track leaving a
            # connector pad).  Target the same-net pad nearest each end -- a
            # proposal only; the gate decides whether it joined the groups.
            nets = {m.group(1) for m in (_NET.search(i.get('description', '')) for i in items) if m}
            if len(nets) == 1:
                net = nets.pop()
                ends = []
                for item in items:
                    near = sorted((math.hypot(x - item['pos']['x'], y - item['pos']['y']), label, layers)
                                  for label, n, x, y, layers in pads if n == net)
                    ends.append(near[0] if near else None)
                if all(ends) and ends[0][1] != ends[1][1]:
                    shared = [n for n in _layers() if _on(ends[0][2], n) and _on(ends[1][2], n)]
                    (ra, pa), (rb, pb) = (e[1].rsplit('.', 1) for e in ends)
                    rows.append({'net': net, 'layers': shared,
                                 'from': {'reference': ra, 'pad': pa},
                                 'to': {'reference': rb, 'pad': pb}, 'via_track_end': True})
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
# ``layer_order`` (names: top, bottom, inner N, or KiCad names).  Before this,
# "bottom, then top" was hard-coded: right for one two-layer board, blind to
# every inner layer of a six-layer one.  The order is held per context
# (``contextvars``), not process-wide: two runs in one process -- the review
# server's threads -- must not see each other's stack, and a reader that runs
# before any run set it is refused rather than given a two-layer default.
_LAYERS = contextvars.ContextVar('pns_layers', default=None)


def _layers():
    order = _LAYERS.get()
    if order is None:
        raise AutorouteError('no copper layer order set for this run (_use_layers)')
    return list(order)


def _in_context(fn):
    """``fn`` wrapped to run in a copy of the caller's context (a pool thread starts empty)."""
    ctx = contextvars.copy_context()
    return lambda *args: ctx.run(fn, *args)


def _use_layers(board, profile):
    """Set this run's layer order from the board stack and the profile."""
    names = stack.copper_layers(board)
    # Profiles speak the common language: top, bottom, or the board's own
    # inner-layer names (there is no standard for inner layers).
    wanted = [stack.resolve_layer(n, board) for n in (profile or {}).get('layer_order') or []]
    order = [n for n in wanted if n in names] + [n for n in names if n not in wanted]
    _LAYERS.set(order)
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


def parallel_jobs(profile):
    """Candidates run side by side: the profile's ``search.jobs``, else half the
    cores (at most 8 -- each candidate also runs the engine and a WSL router)."""
    import os
    given = ((profile or {}).get('search') or {}).get('jobs')
    if given:
        return max(1, int(given))
    return max(1, min(8, (os.cpu_count() or 2) // 2))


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
                           rules['hole_to_hole'], rules['via_drill'], rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))
    model = maze.BoardModel(parse(Path(board).read_text(encoding='utf-8')), {'Default': profile})
    return [(p.label, p.net, p.x, p.y, set(p.layers)) for p in model.pads if p.net]


def detour_rip_set(objects, net, uuids):
    """The copper to delete to free one detoured path of a multi-pad net.

    ``uuids`` are the path's track segments (``route_quality`` detour
    ``segments``).  Deleting only them can leave stubs that end in nothing --
    a via with one track, a track hanging off it -- and the open between two
    stubs is a track-to-track row the pad-to-pad adapter cannot target.  So
    stubs are peeled back, round by round, until every remaining end is a pad
    or a junction: the open becomes pad-to-pad or pad-to-track.  A net with
    pour fills is not peeled (a track ending in a pour is connected, not
    dangling, and the track graph cannot see that).  Returns the uuids of
    tracks and vias to delete, path first."""
    from ..verify import route_quality
    removed = list(dict.fromkeys(uuids))
    if any(o['kind'] == 'fill' and o.get('net') == net for o in objects):
        return removed
    vias_at = {}
    for o in objects:
        if o['kind'] == 'via' and o['net'] == net and o.get('uuid'):
            vias_at[('via', round(o['x'], 4), round(o['y'], 4))] = o['uuid']
    while True:
        gone = set(removed)
        model = route_quality.net_graph([o for o in objects if o.get('uuid') not in gone], net)
        edges, adj = model['edges'], model['adj']
        more = []
        for node, idx in adj.items():
            if node[0] == 'via':
                # dangling as KiCad's DRC defines it: copper on at most one
                # layer (measured: a via touching two B.Cu track points and
                # nothing on F.Cu survived a degree-only test)
                layers = {(edges[i]['z'] if edges[i]['a'] == node else edges[i]['a'])[0]
                          for i in idx}
                if len(layers) <= 1 and node in vias_at:
                    more.append(vias_at[node])
                continue
            if node[0] == 'pad' or len(idx) != 1:
                continue
            edge = edges[idx[0]]
            if edge['wire'] and edge.get('uuid'):
                more.append(edge['uuid'])
        # A track lying wholly inside one pad (both ends touch only that pad)
        # carries nothing, yet DRC names it instead of the pad, which turns a
        # pad-to-track open into a track-to-track row the adapter skips
        # (measured: a 0.16 mm stub inside a connector pad after a path rip).
        def pad_only(node, idx):
            others = {(edges[i]['z'] if edges[i]['a'] == node else edges[i]['a'])
                      for i in adj[node] if i != idx}
            return others if len(others) == 1 and next(iter(others))[0] == 'pad' else None
        for i, edge in enumerate(edges):
            if edge['wire'] and edge.get('uuid'):
                a, z = pad_only(edge['a'], i), pad_only(edge['z'], i)
                if a and a == z:
                    more.append(edge['uuid'])
        more = [u for u in dict.fromkeys(more) if u not in gone]
        if not more:
            return removed
        removed.extend(more)


def _track_nets(board):
    text = Path(board).read_text(encoding='utf-8')
    return set(re.findall(r'\(segment\b.*?\(net "([^"]+)"\)', text, re.S))


def _measure(board):
    """Windows-side judgement of one board, timed as an ``analysis`` span."""
    with telemetry.span('autoroute.pns.measure', category='analysis') as span:
        verdict = boards.refill_and_count(board)
        span['attributes']['board'] = Path(board).name
        drc = campaign._drc(board, Path(board).parent / 'drc.json')
    return ({'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
             'drc_objects': len(drc.get('violations') or [])}, drc)


def inner_layer_trial(board_path, work, layer, net=None, distro=DEFAULT_DISTRO):
    """Can the native router hop onto ``layer`` and back?  A scoped, measured answer.

    One two-pad net, both pads on the top face only (the given ``net``, or the
    shortest such net between 8 and 25 mm): route top -> via -> ``layer`` ->
    via -> top through the adapter, with both via sites snapped legal.  The
    result says whether the adapter accepted it *and* whether the written
    copper really lies on ``layer`` -- the "done when" of the six-layer plan's
    step 2.  Nothing is gated or kept: it is a capability probe.
    """
    from ..review.playground import copy_electronics
    board_path, work = Path(board_path), Path(work)
    layer = stack.resolve_layer(layer, board_path)
    rules = campaign.project_rules(board_path)
    pads = _board_pads(board_path)
    top = stack.copper_layers(board_path)[0]
    poured = set(stack.poured_nets(board_path))
    by_net = {}
    for label, n, x, y, layers in pads:
        by_net.setdefault(n, []).append((label, x, y, layers))
    pairs = []
    for n, rows in by_net.items():
        if (net and n != net) or (not net and n in poured) or len(rows) != 2:
            continue
        if not all(r[3] & {top} and not r[3] & {'*.Cu'} and len(r[3] & set(stack.copper_layers(board_path))) == 1
                   for r in rows):
            continue
        d = math.hypot(rows[0][1] - rows[1][1], rows[0][2] - rows[1][2])
        if net or 8.0 <= d <= 25.0:
            pairs.append((d, n, rows))
    if not pairs:
        raise AutorouteError('no two-pad top-face net to probe' + (' named ' + net if net else ''))
    from . import maze
    snap = _via_snapper(board_path, {'profiles': {'Default': maze.Profile(
        rules['track_width'], rules['clearance'], rules['hole_clearance'], rules['hole_to_hole'],
        rules['via_drill'], rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))}, 'class_of': {}})
    report = {'schema_version': 1, 'layer': layer, 'tries': []}
    for d, n, ((la, xa, ya, _a), (lb, xb, yb, _b)) in sorted(pairs)[:5]:
        sites = [snap(n, xa + (xb - xa) * f, ya + (yb - ya) * f) for f in (0.25, 0.75)]
        if None in sites:
            report['tries'].append({'net': n, 'result': 'no legal via site'})
            continue
        trial_dir = work / ('try-' + _net_tag(n))
        copy_electronics(board_path.parent, trial_dir)
        candidate = trial_dir / ('candidate-' + board_path.name)
        shutil.copyfile(board_path.with_suffix('.kicad_pro'), candidate.with_suffix('.kicad_pro'))
        (ra, pa), (rb, pb) = la.rsplit('.', 1), lb.rsplit('.', 1)
        request = trial_dir / 'request.json'
        request.write_text(json.dumps({
            'from': {'reference': ra, 'pad': pa}, 'to': {'reference': rb, 'pad': pb},
            'layer': top, 'mode': 'walkaround', 'movable_nets': [],
            'transitions': [{'at_nm': [int(round(sites[0][0] * 1e6)), int(round(sites[0][1] * 1e6))],
                             'layer': layer},
                            {'at_nm': [int(round(sites[1][0] * 1e6)), int(round(sites[1][1] * 1e6))],
                             'layer': top}],
            'width_nm': int(round(rules['track_width'] * 1e6)),
            'via_diameter_nm': int(round(rules['via_diameter'] * 1e6)),
            'via_drill_nm': int(round(rules['via_drill'] * 1e6))}, indent=2), encoding='utf-8')
        code, run = route(trial_dir / board_path.name, request, candidate,
                          trial_dir / 'run.json', distro)
        on_layer = 0
        if code == 0 and candidate.is_file():
            from ..verify import copper
            on_layer = sum(1 for o in copper.read_copper(candidate)
                           if o['kind'] == 'wire' and o.get('net') == n and o.get('layer') == layer)
        report['tries'].append({'net': n, 'distance_mm': round(d, 2), 'exit': code,
                                'failure': run.get('failure_reason') or run.get('error'),
                                'segments_on_layer': on_layer})
        if code == 0 and on_layer:
            report['verdict'] = 'routes_on_inner_layer'
            break
    report.setdefault('verdict', 'not_shown')
    work.mkdir(parents=True, exist_ok=True)
    (work / 'inner-layer-trial.json').write_text(json.dumps(report, indent=2) + '\n',
                                                 encoding='utf-8')
    return report


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    distro = argv[argv.index('--distro') + 1] if '--distro' in argv else DEFAULT_DISTRO
    if argv and argv[0] == 'inner-trial' and len(argv) >= 4:
        # inner-trial <board> <work> <layer> [net]: can the adapter use that layer?
        try:
            report = inner_layer_trial(argv[1], argv[2], argv[3],
                                       net=argv[4] if len(argv) > 4 and argv[4] != '--distro'
                                       else None, distro=distro)
        except (AutorouteError, OSError, subprocess.TimeoutExpired) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2))
        return 0 if report['verdict'] == 'routes_on_inner_layer' else 5
    if not argv or argv[0] != 'build':
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    try:
        print(json.dumps(build(distro), indent=2))
    except (AutorouteError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
