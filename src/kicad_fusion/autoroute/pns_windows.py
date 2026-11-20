"""Build the native push-and-shove adapter on Windows, without WSL.

The adapter (``native/pns/pns_route_probe.cpp``) links KiCad's internal router,
which the installed KiCad does not expose (no headers, no exported symbols in
``_pcbnew.kiface``), so it is built from the pinned KiCad source -- the same
source and the same ``attach.cmake`` hook the WSL build uses (``pns.build``).
Why build it natively at all: WSL refuses more than about three simultaneous
launches (``docs/findings.md``), which caps parallel router candidates.

The phases are resumable and each logs its time and disk use to
``<root>/build-record.json``:

1. ``source``  -- the pinned tarball (``toolchain.json`` ``kicad_source``),
   refused when its sha256 differs, extracted to ``<root>/src``;
2. ``deps``    -- KiCad's own vcpkg manifest (``src/vcpkg.json`` with its pinned
   baseline and KiCad's registry), installed for ``x64-windows`` -- the long,
   disk-heavy phase (73 min, 9.8 GB measured) -- plus the pinned swigwin;
3. ``configure`` -- CMake with Ninja and the vcpkg toolchain, QA tools on,
   the adapter attached to ``qa/tools/pns``;
4. ``build``   -- only the ``pns_route_probe`` target.

Everything runs inside the Visual Studio developer environment (``vcvars64``)
found by ``vswhere``; CMake, Ninja and vcpkg are the ones bundled with Visual
Studio.  The root is ``KFR_NATIVE_ROOT`` (``kicad_fusion.env``; tens of GB --
put it on a drive with room).  Nothing here touches the user's own vcpkg or KiCad.

Once built, :func:`route_native` runs one trial (``pns.route`` uses it when
``pns.backend()`` is ``'windows'``) and :func:`equivalence` replays a recorded
WSL pass on it: 24/24 trials identical on 2026-11-20 (``docs/findings.md``).

CLI: ``python -m kicad_fusion.autoroute.pns_windows <phase|all> [--root DIR] [--jobs N]``.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PHASES = ('source', 'deps', 'configure', 'build')
_MARK = '# kfr native PNS adapter'
# (upstream CMakeLists.txt that includes it, our hook, marker line).  The ops
# target links the real pcbnew objects, so it hangs off qa_pcbnew_tools' file,
# not the router's (whose QA mocks stub part of ZONE_FILLER).
HOOKS = ((('qa', 'tools', 'pns'), ('native', 'pns', 'attach.cmake'), _MARK),
         (('qa', 'tools', 'pcbnew_tools'), ('native', 'ops', 'attach.cmake'), '# kfr native ops'))
TARGETS = ('pns_route_probe', 'kfr_native_ops')


class WindowsBuildError(RuntimeError):
    """A phase that could not complete; the message names the phase and why."""


def visual_studio():
    """``{'path', 'vcvars', 'cmake', 'ninja', 'vcpkg'}`` of the newest VS with C++."""
    vswhere = Path(os.environ.get('ProgramFiles(x86)', '')) / \
        'Microsoft Visual Studio' / 'Installer' / 'vswhere.exe'
    if not vswhere.is_file():
        raise WindowsBuildError('vswhere not found: Visual Studio is not installed')
    out = subprocess.run([str(vswhere), '-latest', '-products', '*', '-requires',
                          'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                          '-property', 'installationPath'], capture_output=True, text=True)
    path = Path(out.stdout.strip())
    if not out.stdout.strip() or not path.is_dir():
        raise WindowsBuildError('no Visual Studio with the C++ x64 toolset')
    ide = path / 'Common7' / 'IDE' / 'CommonExtensions' / 'Microsoft' / 'CMake'
    tools = {'path': path,
             'vcvars': path / 'VC' / 'Auxiliary' / 'Build' / 'vcvars64.bat',
             'cmake': ide / 'CMake' / 'bin' / 'cmake.exe',
             'ninja': ide / 'Ninja' / 'ninja.exe',
             'vcpkg': path / 'VC' / 'vcpkg' / 'vcpkg.exe'}
    missing = [k for k, v in tools.items() if k != 'path' and not Path(v).is_file()]
    if missing:
        raise WindowsBuildError('Visual Studio lacks: ' + ', '.join(missing))
    return tools


def _source_record():
    data = json.loads((REPO / 'toolchain.json').read_text(encoding='utf-8'))
    return data['assets']['kicad_source']


def _dev_shell(tools, command, log, cwd, extra_env=None):
    """Run ``command`` (a string) after vcvars64, appending output to ``log``."""
    env = dict(os.environ)
    env.pop('VCPKG_ROOT', None)                  # never a stale user setting
    env['VCPKG_ROOT'] = str(Path(tools['vcpkg']).parent)
    env.update(extra_env or {})
    script = 'call "%s" >nul && %s' % (tools['vcvars'], command)
    with open(log, 'ab') as handle:
        handle.write(('\n=== %s\n' % command).encode('utf-8'))
        # one string with /s: a list would have Python escape the inner quotes
        # (\"...\"), which cmd.exe then reads literally (measured)
        run = subprocess.run('cmd.exe /d /s /c "%s"' % script, cwd=str(cwd), env=env,
                             stdout=handle, stderr=subprocess.STDOUT)
    return run.returncode


def _disk_gb(path):
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return round(total / 1e9, 2)


def _record(root, phase, began, ok, note=''):
    path = root / 'build-record.json'
    data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'phases': {}}
    data['phases'][phase] = {'ok': ok, 'seconds': round(time.time() - began),
                             'disk_gb_after': _disk_gb(root), 'note': note,
                             'finished': time.strftime('%Y-%m-%dT%H:%M:%S')}
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return data['phases'][phase]


def phase_source(root):
    source = _source_record()
    # named by the pin, so a new pin never reuses an old archive or tree
    tar = root / ('kicad-source-%s.tar.gz' % source['sha256'][:12])
    if not tar.is_file():
        import urllib.request
        urllib.request.urlretrieve(source['url'], tar)
    digest = hashlib.sha256(tar.read_bytes()).hexdigest()
    if digest != source['sha256']:
        raise WindowsBuildError('source: sha256 %s is not the pinned %s' % (digest, source['sha256']))
    src = root / 'src'
    marker = src / '.kfr-source-sha256'
    done = marker.read_text(encoding='utf-8').strip() if marker.is_file() else None
    if done is not None and done != source['sha256']:
        raise WindowsBuildError('source: %s was extracted from %s, not the pinned %s; '
                                'remove it to rebuild' % (src, done, source['sha256']))
    if done is None:
        # written only after a complete extraction: an interrupted one is redone
        src.mkdir(parents=True, exist_ok=True)
        run = subprocess.run(['tar', '-xzf', str(tar), '-C', str(src), '--strip-components=1'])
        if run.returncode != 0:
            raise WindowsBuildError('source: extracting the tarball failed')
        marker.write_text(source['sha256'] + '\n', encoding='utf-8')
    for upstream, hook, mark in HOOKS:
        cmake_file = src.joinpath(*upstream) / 'CMakeLists.txt'
        text = cmake_file.read_text(encoding='utf-8')
        if mark not in text:
            attach = REPO.joinpath(*hook).as_posix()
            cmake_file.write_text(text + '\n%s\ninclude("%s")\n' % (mark, attach), encoding='utf-8')
    return 'sha256 ok; %d hooks attached' % len(HOOKS)


def phase_deps(root, tools, jobs):
    src, log = root / 'src', root / 'deps.log'
    # Visual Studio's bundled vcpkg lives under Program Files (not writable
    # without admin): its build trees, packages and downloads go under root.
    code = _dev_shell(tools, '"%s" install --triplet x64-windows --x-install-root="%s" '
                      '--x-buildtrees-root="%s" --x-packages-root="%s" --downloads-root="%s" '
                      '--clean-after-build' % (tools['vcpkg'], root / 'vcpkg_installed',
                                               root / 'vcpkg_buildtrees', root / 'vcpkg_packages',
                                               root / 'vcpkg_downloads'),
                      log, src, {'VCPKG_MAX_CONCURRENCY': str(jobs)})
    if code != 0:
        raise WindowsBuildError('deps: vcpkg install failed (exit %d); see %s' % (code, log))
    fetch_swig(root)
    return 'vcpkg manifest installed; swig %s' % _swig(root)


def fetch_swig(root):
    """Unpack the pinned swigwin (``toolchain.json`` ``swigwin``) under ``root``.

    SWIG is a build tool KiCad's vcpkg manifest does not list, and the pinned
    vcpkg baseline has no ``swig`` port (both measured: configure stopped at
    ``find_package(SWIG 4.0)``; vcpkg said "the baseline does not contain an
    entry for port swig").  A zip whose sha256 differs is refused.
    """
    import zipfile
    asset = json.loads((REPO / 'toolchain.json').read_text(encoding='utf-8'))['assets']['swigwin']
    if _swig(root) is not None:
        return _swig(root)
    dl = root / 'swig-dl'
    dl.mkdir(exist_ok=True)
    archive = dl / asset['url'].rsplit('/', 1)[-1]
    if not archive.is_file():
        import urllib.request
        request = urllib.request.Request(asset['url'], headers={'User-Agent': 'Wget/1.21'})
        with urllib.request.urlopen(request) as response, open(archive, 'wb') as out:
            shutil.copyfileobj(response, out)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != asset['sha256']:
        raise WindowsBuildError('swig: sha256 %s is not the pinned %s' % (digest, asset['sha256']))
    out = (root / 'swig').resolve()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():                 # as toolchain.fetch: no escaping member
            if not (out / member).resolve().is_relative_to(out):
                raise WindowsBuildError('swig: archive member escapes its folder: ' + member)
        zf.extractall(out)
    if _swig(root) is None:
        raise WindowsBuildError('swig: %s not in the archive' % asset['install'])
    return _swig(root)


def _swig(root):
    """The unpacked pinned swig.exe, or ``None``."""
    asset = json.loads((REPO / 'toolchain.json').read_text(encoding='utf-8'))['assets']['swigwin']
    exe = root / 'swig' / asset['install']
    return exe if exe.is_file() else None


def phase_configure(root, tools, jobs):
    src, build, log = root / 'src', root / 'build', root / 'configure.log'
    toolchain = Path(tools['vcpkg']).parent / 'scripts' / 'buildsystems' / 'vcpkg.cmake'
    swig = _swig(root)
    if swig is None:
        raise WindowsBuildError('configure: no pinned swig.exe under %s; run the deps phase'
                                % (root / 'swig'))
    command = ('"{cmake}" -S "{src}" -B "{build}" -G Ninja -DCMAKE_MAKE_PROGRAM="{ninja}" '
               '-DCMAKE_BUILD_TYPE=Release -DKICAD_BUILD_QA_TESTS=ON '
               # the same switches as the WSL build (pns.build): the adapter's
               # parent target exists only with the PNS debug tool on
               '-DKICAD_BUILD_PNS_DEBUG_TOOL=ON -DKICAD_SCRIPTING_WXPYTHON=OFF -DKICAD_USE_SENTRY=OFF '
               '-DKICAD_BUILD_I18N=OFF -DKICAD_IPC_API=OFF -DKICAD_SPICE_QA=OFF '
               '-DKICAD_SIGNAL_INTEGRITY=OFF '
               '-DCMAKE_TOOLCHAIN_FILE="{tc}" -DVCPKG_TARGET_TRIPLET=x64-windows '
               '-DVCPKG_INSTALLED_DIR="{inst}" -DVCPKG_MANIFEST_INSTALL=OFF '
               '-DSWIG_EXECUTABLE="{swig}"').format(
        cmake=tools['cmake'], src=src, build=build, ninja=tools['ninja'], tc=toolchain,
        inst=root / 'vcpkg_installed', swig=swig)
    code = _dev_shell(tools, command, log, root)
    if code != 0:
        raise WindowsBuildError('configure: cmake failed (exit %d); see %s' % (code, log))
    return 'configured'


def phase_build(root, tools, jobs):
    log = root / 'build.log'
    code = _dev_shell(tools, '"%s" --build "%s" --target %s -j %d'
                      % (tools['cmake'], root / 'build', ' '.join(TARGETS), jobs), log, root)
    built = []
    for target in TARGETS:
        exe = next((root / 'build').rglob(target + '.exe'), None)
        if code != 0 or exe is None:
            raise WindowsBuildError('build: %s did not build (exit %d); see %s' % (target, code, log))
        built.append('%s sha256 %s' % (exe, hashlib.sha256(exe.read_bytes()).hexdigest()))
    return 'built ' + '; '.join(built)


def native_binary(root=None):
    """``(exe, dll_dirs)`` of the built adapter; raises when it is not built."""
    from .. import env
    root = Path(root) if root else env.native_build_root()
    exe = root / 'build' / 'qa' / 'tools' / 'pns' / 'pns_route_probe.exe'
    if not exe.is_file():
        raise WindowsBuildError('no native adapter at %s; run the build phase' % exe)
    dirs = sorted({p.parent for p in (root / 'build').rglob('*.dll') if 'CMakeFiles' not in p.parts})
    return exe, dirs + [root / 'vcpkg_installed' / 'x64-windows' / 'bin']


def route_native(board, request, candidate, report, timeout=120, root=None):
    """Run the native adapter once: ``(exit_code, report_dict, seconds)``.

    Same contract as ``pns.route`` (0 candidate written, 3 target not reached,
    2 refused; a timeout raises ``subprocess.TimeoutExpired``, as on the WSL
    path) with throwaway KiCad config/documents homes, so the user's own KiCad
    settings are never read or written.
    """
    import tempfile
    exe, dirs = native_binary(root)
    for out in (report, candidate):
        if Path(out).exists():
            # the adapter refuses existing outputs; reading an old report would
            # pass off an earlier run's data as this one's
            return 2, {'error': 'output exists: %s' % out}, 0.0
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(str(d) for d in dirs) + os.pathsep + env.get('PATH', '')
    with tempfile.TemporaryDirectory() as cfg, tempfile.TemporaryDirectory() as doc:
        env['KICAD_CONFIG_HOME'], env['KICAD_DOCUMENTS_HOME'] = cfg, doc
        began = time.perf_counter()
        # absolute and in Windows form: the adapter looks its project up by the
        # path string, and a forward-slash drive path is not KiCad's backslash form (measured: "Project
        # load failed" for a forward-slash path)
        paths = [str(Path(p).resolve()) for p in (board, request, candidate, report)]
        code, err = _run_watched([str(exe)] + paths, env, timeout)
        seconds = time.perf_counter() - began
    data = (json.loads(Path(report).read_text(encoding='utf-8')) if Path(report).is_file()
            else {'error': err[-800:]})
    return code, data, seconds


class NativeDialogError(RuntimeError):
    """The adapter opened a window -- a wx assert or warning box no one will click.

    The message carries the window's title and text.  A tooling failure (exit
    2), like a timeout: the stderr route covers asserts in the adapter's own
    code, but not those raised while KiCad's DLLs load (``docs/findings.md``).
    """


def _process_windows(pid):
    """``[(title, text)]`` of the visible top-level windows owned by ``pid``."""
    if os.name != 'nt':
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def text_of(hwnd):
        buf = ctypes.create_unicode_buffer(1024)
        user32.GetWindowTextW(hwnd, buf, 1024)
        return buf.value

    def on_top(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            parts = []
            user32.EnumChildWindows(hwnd, proc(lambda child, _l: parts.append(text_of(child)) or True), 0)
            found.append((text_of(hwnd), ' | '.join(p for p in parts if p.strip())))
        return True
    user32.EnumWindows(proc(on_top), 0)
    return found


def _run_watched(argv, env, timeout, poll_s=0.25):
    """Run ``argv``; ``(exit_code, stderr)``.  Raises ``subprocess.TimeoutExpired``
    after ``timeout`` and :class:`NativeDialogError` as soon as the process shows
    a window; either way the process is killed first."""
    import tempfile
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(argv, env=env, stdout=out, stderr=err)
        began = time.monotonic()
        try:
            while proc.poll() is None:
                windows = _process_windows(proc.pid)
                if windows:
                    proc.kill()
                    proc.wait()
                    raise NativeDialogError('native adapter opened a window: %s'
                                            % '; '.join('%s: %s' % w for w in windows)[:600])
                if time.monotonic() - began > timeout:
                    proc.kill()
                    proc.wait()
                    raise subprocess.TimeoutExpired(argv, timeout)
                time.sleep(poll_s)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        err.seek(0)
        return proc.returncode, err.read().decode('utf-8', 'replace')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _trial_board(trial):
    """The input board ``pns.close`` copied into a ``try-NN`` folder, or ``None``."""
    found = [p for p in trial.glob('*.kicad_pcb') if not p.name.startswith('candidate-')]
    return found[0] if len(found) == 1 else None


def equivalence(pass_dir, out_dir, limit=None, timeout=60, root=None):
    """Replay a recorded native-link pass on the Windows build; compare with WSL.

    Folder-local on purpose: every ``try-NN`` of ``pns.close`` holds its own
    input board, ``request.json``, the WSL adapter's raw ``candidate-<board>``
    and ``timing.json`` (its exit code).  Nothing depends on the order of the
    pass report's entries, which omits the batch-mates of a winning parallel
    candidate.  The raw candidate is the reference, never the ``stitched/``
    copy: the stitch step adds pour vias after the router (measured: one GND
    via was the whole difference).

    A trial ``agrees`` with the same exit code and, when both wrote a
    candidate, the same *multiset* of new copper; a trial that cannot be
    compared is ``not_verified``, never agreement.  The result (also
    ``equivalence.json``) names the sha256 of the native binary and of every
    board compared.
    """
    import re
    from . import fastfail
    work, out_dir = Path(pass_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exe, _dirs = native_binary(root)
    trials = sorted((d for d in work.iterdir() if d.is_dir() and re.fullmatch(r'try-\d+', d.name)),
                    key=lambda d: int(d.name[4:]))
    rows = []
    for trial in trials:
        if limit is not None and len(rows) >= limit:
            break
        request, timing = trial / 'request.json', trial / 'timing.json'
        if not request.is_file():
            continue
        row = {'trial': trial.name}
        base = _trial_board(trial)
        if base is None or not timing.is_file():
            row.update(status='not_verified', reason='no single input board or no timing.json')
            rows.append(row)
            continue
        row['wsl_exit'] = json.loads(timing.read_text(encoding='utf-8')).get('exit')
        dest = out_dir / trial.name
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir()
        mine = dest / base.name
        code, data, seconds = route_native(base, request, mine, dest / 'run.json', timeout, root)
        row.update(native_exit=code, native_s=round(seconds, 3), input_sha256=_sha(base))
        if 'error' in data:
            row['error'] = str(data['error'])[-300:]
        theirs = trial / ('candidate-' + base.name)
        if code != row['wsl_exit']:
            row['status'] = 'differs'
        elif code != 0:
            row['status'] = 'agrees'
        elif not theirs.is_file() or not mine.is_file():
            row.update(status='not_verified', reason='a candidate board is missing')
        else:
            a = sorted(map(repr, map(fastfail._key, fastfail.new_copper(base, theirs))))
            b = sorted(map(repr, map(fastfail._key, fastfail.new_copper(base, mine))))
            row.update(new_copper_wsl=len(a), new_copper_native=len(b),
                       wsl_candidate_sha256=_sha(theirs), native_candidate_sha256=_sha(mine),
                       status='agrees' if a == b else 'differs')
        rows.append(row)
    count = lambda status: sum(1 for r in rows if r['status'] == status)
    result = {'pass_dir': str(work), 'native_binary': str(exe), 'native_sha256': _sha(exe),
              'trials': len(rows), 'agree': count('agrees'), 'differ': count('differs'),
              'not_verified': count('not_verified'), 'rows': rows}
    (out_dir / 'equivalence.json').write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8')
    return result


def concurrency(board, request, out_dir, calls=8, timeout=120, root=None):
    """One call, then ``calls`` side by side, of the same trial: wall times and exits.

    The measurement behind running native candidates in parallel (WSL fails
    four or more simultaneous launches); also written to ``concurrency.json``.
    """
    from concurrent.futures import ThreadPoolExecutor
    out_dir = Path(out_dir)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    exe, _dirs = native_binary(root)

    def one(i):
        d = out_dir / ('call-%02d' % i)
        d.mkdir()
        code, _data, _s = route_native(board, request, d / Path(board).name, d / 'run.json',
                                       timeout, root)
        return code
    began = time.perf_counter()
    single = one(0)
    single_s = time.perf_counter() - began
    began = time.perf_counter()
    with ThreadPoolExecutor(calls) as pool:
        exits = list(pool.map(one, range(1, calls + 1)))
    result = {'native_sha256': _sha(exe), 'board_sha256': _sha(board), 'request_sha256': _sha(request),
              'single': {'exit': single, 'wall_s': round(single_s, 3)},
              'parallel': {'calls': calls, 'exits': exits,
                           'wall_s': round(time.perf_counter() - began, 3)}}
    (out_dir / 'concurrency.json').write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8')
    return result


def run(phases, root=None, jobs=None):
    """Run the named phases in order; return the build record."""
    from .. import env
    root = Path(root) if root else env.native_build_root()
    root.mkdir(parents=True, exist_ok=True)
    jobs = jobs or max(1, (os.cpu_count() or 4) - 2)
    tools = visual_studio()
    for phase in phases:
        began = time.time()
        try:
            note = {'source': lambda: phase_source(root),
                    'deps': lambda: phase_deps(root, tools, jobs),
                    'configure': lambda: phase_configure(root, tools, jobs),
                    'build': lambda: phase_build(root, tools, jobs)}[phase]()
        except WindowsBuildError as error:
            _record(root, phase, began, False, str(error))
            raise
        _record(root, phase, began, True, note)
    return json.loads((root / 'build-record.json').read_text(encoding='utf-8'))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in PHASES and argv[0] != 'all'):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    root = Path(argv[argv.index('--root') + 1]) if '--root' in argv else None
    jobs = int(argv[argv.index('--jobs') + 1]) if '--jobs' in argv else None
    phases = PHASES if argv[0] == 'all' else (argv[0],)
    try:
        record = run(phases, root, jobs)
    except Exception as error:                       # config or build: exit 2, named
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(record, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
