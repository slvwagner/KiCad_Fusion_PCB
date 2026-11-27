"""The Windows build of the native router adapter refuses what it cannot trust."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import pns_windows as w


class WindowsBuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_visual_studio_is_a_named_failure(self):
        with mock.patch.dict('os.environ', {'ProgramFiles(x86)': str(self.root)}):
            with self.assertRaisesRegex(w.WindowsBuildError, 'vswhere not found'):
                w.visual_studio()

    def test_a_source_with_the_wrong_hash_is_refused(self):
        tar = self.root / ('kicad-source-%s.tar.gz' % w._source_record()['sha256'][:12])
        tar.write_bytes(b'not the pinned tarball')
        with self.assertRaisesRegex(w.WindowsBuildError, 'is not the pinned'):
            w.phase_source(self.root)

    def test_a_swig_zip_with_the_wrong_hash_is_refused(self):
        dl = self.root / 'swig-dl'
        dl.mkdir()
        (dl / 'swigwin-4.3.1.zip').write_bytes(b'not the pinned zip')
        with self.assertRaisesRegex(w.WindowsBuildError, 'swig: sha256'):
            w.fetch_swig(self.root)

    def test_configure_refuses_without_the_pinned_swig(self):
        tools = {'vcpkg': self.root / 'vcpkg.exe', 'cmake': 'cmake', 'ninja': 'ninja'}
        with self.assertRaisesRegex(w.WindowsBuildError, 'no pinned swig'):
            w.phase_configure(self.root, tools, 1)

    def test_the_adapter_hook_is_attached_once(self):
        pins = w._source_record()
        tar = self.root / ('kicad-source-%s.tar.gz' % pins['sha256'][:12])
        tar.write_bytes(b'x')
        (self.root / 'src').mkdir()
        (self.root / 'src' / '.kfr-source-sha256').write_text(pins['sha256'] + '\n', encoding='utf-8')
        files = {}
        for upstream, hook, mark in w.HOOKS:
            cmake = self.root.joinpath('src', *upstream) / 'CMakeLists.txt'
            cmake.parent.mkdir(parents=True, exist_ok=True)
            cmake.write_text('add_executable(upstream main.cpp)\n', encoding='utf-8')
            files[cmake] = ('/'.join(hook), mark)
        (self.root / 'src' / 'CMakeLists.txt').write_text('project(kicad)\n', encoding='utf-8')
        with mock.patch.object(w.hashlib, 'sha256') as sha:
            sha.return_value.hexdigest.return_value = pins['sha256']
            w.phase_source(self.root)
            w.phase_source(self.root)
        for cmake, (hook, mark) in files.items():
            text = cmake.read_text(encoding='utf-8')
            self.assertEqual(text.count(mark), 1)          # once, however often it runs
            self.assertIn(hook, text)
        self.assertEqual(len(files), 2)                    # the router and the ops target


    def test_a_tree_from_another_source_is_refused(self):
        pins = w._source_record()
        (self.root / ('kicad-source-%s.tar.gz' % pins['sha256'][:12])).write_bytes(b'x')
        (self.root / 'src').mkdir()
        (self.root / 'src' / '.kfr-source-sha256').write_text('0' * 64 + '\n', encoding='utf-8')
        with mock.patch.object(w.hashlib, 'sha256') as sha:
            sha.return_value.hexdigest.return_value = pins['sha256']
            with self.assertRaisesRegex(w.WindowsBuildError, 'not the pinned'):
                w.phase_source(self.root)

    def test_an_interrupted_extraction_is_redone(self):
        pins = w._source_record()
        (self.root / ('kicad-source-%s.tar.gz' % pins['sha256'][:12])).write_bytes(b'x')
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'CMakeLists.txt').write_text('partial\n', encoding='utf-8')
        with mock.patch.object(w.hashlib, 'sha256') as sha, \
                mock.patch.object(w.subprocess, 'run') as run:
            sha.return_value.hexdigest.return_value = pins['sha256']
            run.return_value.returncode = 1
            with self.assertRaisesRegex(w.WindowsBuildError, 'extracting'):
                w.phase_source(self.root)
        self.assertEqual(run.call_args[0][0][0], 'tar')
        self.assertFalse((self.root / 'src' / '.kfr-source-sha256').exists())


class EquivalenceTests(unittest.TestCase):
    """Scoring is folder-local and never counts an uncompared trial as agreement."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / 'pass'
        self.exe = self.root / 'probe.exe'
        self.exe.write_bytes(b'exe')

    def trial(self, n, wsl_exit, candidate=True):
        d = self.work / ('try-%02d' % n)
        d.mkdir(parents=True)
        (d / 'b.kicad_pcb').write_text('(kicad_pcb)', encoding='utf-8')
        (d / 'request.json').write_text('{}', encoding='utf-8')
        (d / 'timing.json').write_text(json.dumps({'exit': wsl_exit}), encoding='utf-8')
        if candidate:
            (d / 'candidate-b.kicad_pcb').write_text('(kicad_pcb)', encoding='utf-8')

    def run_it(self, native_exit, write=True, copper=(('x',), ('x',))):
        calls = iter(copper)

        def fake_route(board, request, candidate, report, timeout, root):
            if write:
                Path(candidate).write_text('(kicad_pcb)', encoding='utf-8')
            return native_exit, {}, 0.1

        def fake_new(before, after):
            return [{'kind': 'via', 'net': k, 'x': 0, 'y': 0, 'size': 1} for k in next(calls)]
        with mock.patch.object(w, 'native_binary', return_value=(self.exe, [])), \
                mock.patch.object(w, 'route_native', side_effect=fake_route), \
                mock.patch('kicad_fusion.autoroute.fastfail.new_copper', side_effect=fake_new):
            return w.equivalence(self.work, self.root / 'out')

    def test_numbering_comes_from_the_folders_not_the_report(self):
        self.trial(5, 3, candidate=False)
        self.trial(9, 3, candidate=False)
        result = self.run_it(3)
        self.assertEqual([r['trial'] for r in result['rows']], ['try-05', 'try-09'])
        self.assertEqual(result['agree'], 2)
        self.assertIn('native_sha256', result)

    def test_different_copper_differs(self):
        self.trial(1, 0)
        result = self.run_it(0, copper=(('A',), ('B',)))
        self.assertEqual((result['agree'], result['differ']), (0, 1))

    def test_a_missing_wsl_candidate_is_not_verified(self):
        self.trial(1, 0, candidate=False)
        result = self.run_it(0)
        self.assertEqual((result['agree'], result['not_verified']), (0, 1))


class BackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_an_explicit_choice_wins_and_a_bad_one_is_refused(self):
        from kicad_fusion.autoroute import AutorouteError, pns
        with mock.patch.dict('os.environ', {'KFR_PNS_BACKEND': 'wsl', 'KFR_NATIVE_ROOT': str(self.root)}):
            self.assertEqual(pns.backend(), 'wsl')
        with mock.patch.dict('os.environ', {'KFR_PNS_BACKEND': 'cloud'}):
            with self.assertRaises(AutorouteError):
                pns.backend()

    def test_without_a_native_root_the_wsl_build_runs(self):
        from kicad_fusion.autoroute import pns
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertEqual(pns.backend(), 'wsl')

    def test_a_changed_windows_binary_is_refused_not_used(self):
        from kicad_fusion.autoroute import AutorouteError, pns
        exe = self.root / 'build' / 'qa' / 'tools' / 'pns' / 'pns_route_probe.exe'
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b'not the recorded build')
        with mock.patch.dict('os.environ', {'KFR_NATIVE_ROOT': str(self.root)}):
            with self.assertRaisesRegex(AutorouteError, 'changed since it was recorded'):
                pns.resolve_windows()

    def test_a_recorded_windows_build_is_chosen_automatically_and_routes(self):
        from kicad_fusion.autoroute import pns
        record = {'pns_route_probe_windows': {'sha256': 'x', 'install': 'a.exe'}}
        env = {'KFR_NATIVE_ROOT': str(self.root)}
        with mock.patch.dict('os.environ', env, clear=True), \
                mock.patch('os.name', 'nt'), \
                mock.patch.object(pns, '_record', return_value=record):
            self.assertEqual(pns.backend(), 'windows')
            with mock.patch.object(pns, '_route_windows', return_value=(0, {})) as native:
                self.assertEqual(pns.route('b', 'r', 'c', 'rep')[0], 0)
                native.assert_called_once()
        with mock.patch.dict('os.environ', env, clear=True), \
                mock.patch.object(pns, '_record', return_value={}):
            self.assertEqual(pns.backend(), 'wsl')    # not recorded: not used

    def test_a_native_timeout_raises_like_the_wsl_path(self):
        import os
        import subprocess
        import sys
        began = __import__('time').monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            w._run_watched([sys.executable, '-c', 'import time; time.sleep(30)'],
                           dict(os.environ), timeout=1)
        self.assertLess(__import__('time').monotonic() - began, 10)

    def test_exit_code_and_stderr_come_back(self):
        import os
        import sys
        code, err = w._run_watched([sys.executable, '-c', 'import sys; sys.stderr.write("why"); sys.exit(3)'],
                                   dict(os.environ), timeout=30)
        self.assertEqual((code, err), (3, 'why'))

    @unittest.skipUnless(__import__('os').name == 'nt', 'window watch is Windows-only')
    def test_a_window_is_caught_killed_and_named(self):
        # an off-screen tool window stands in for a wx assert box
        import os
        import sys
        # Use a real Win32 window, without an optional Tcl/Tk runtime. Restricted
        # Python installations can import tkinter but cannot load init.tcl.
        script = '''
import ctypes, time
from ctypes import wintypes as w
u = ctypes.WinDLL('user32', use_last_error=True)
u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p]
u.CreateWindowExW.restype = w.HWND
u.DestroyWindow.argtypes = [w.HWND]
hwnd = u.CreateWindowExW(0x80, 'STATIC', 'KFR dialog probe', 0x90000000,
                       -32000, -32000, 1, 1, None, None, None, None)
if not hwnd:
    raise ctypes.WinError(ctypes.get_last_error())
try:
    time.sleep(20)
finally:
    u.DestroyWindow(hwnd)
'''
        began = __import__('time').monotonic()
        with self.assertRaisesRegex(w.NativeDialogError, 'KFR dialog probe'):
            # the base interpreter: a venv's python.exe is a launcher whose
            # child owns the window (measured), unlike the adapter exe
            python = getattr(sys, '_base_executable', None) or sys.executable
            w._run_watched([python, '-c', script], dict(os.environ), timeout=60)
        self.assertLess(__import__('time').monotonic() - began, 15)

    def test_an_old_report_is_never_read_as_this_run(self):
        exe = self.root / 'p.exe'
        exe.write_bytes(b'')
        (self.root / 'rep').write_text('{"routing_ms": 1}', encoding='utf-8')
        with mock.patch.object(w, 'native_binary', return_value=(exe, [])), \
                mock.patch.object(w.subprocess, 'run') as run:
            code, data, _s = w.route_native('b', 'r', self.root / 'c', self.root / 'rep')
        run.assert_not_called()
        self.assertEqual(code, 2)
        self.assertIn('output exists', data['error'])

    def test_a_missing_windows_build_is_a_named_failure(self):
        from kicad_fusion.autoroute import AutorouteError, pns
        with mock.patch.dict('os.environ', {'KFR_NATIVE_ROOT': str(self.root)}):
            with self.assertRaisesRegex(AutorouteError, 'run the build phase'):
                pns.resolve_windows()


if __name__ == '__main__':
    unittest.main()
