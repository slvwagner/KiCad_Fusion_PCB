"""The spawn hardening flags must DO what they claim (task 2.4, measured).

Adopted from the predecessor's headless run wrapper (PROVENANCE). Each flag
is asserted by a real child process through ``run_hidden``:

- ``kicad_config_home``: the child reads ``KICAD_CONFIG_HOME``/
  ``KICAD_DOCUMENTS_HOME`` from its own environment — the spawned engine
  never touches the user's KiCad profile.
- ``crash_dialogs_suppressed``: the child's ``GetErrorMode`` gains ALL three
  mask bits — no blocking crash/critical/open-file dialog can rise on the
  user's desktop. The default child inherits the caller's CURRENT mode
  (measured: this session's process tree already carries bits 1|2 — the
  clean-zero assumption was wrong), which is why the assertion is the
  DELTA plus the restore law: after the call the PARENT's mode is exactly
  what it was before — the mask is borrowed for the spawn, not kept.
"""
import ctypes
import json
import os
import sys
import tempfile
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch

from kicad_fusion.env import run_hidden
from kicad_fusion import env

ENV_PROBE = ('import json, os;'
             "print(json.dumps({'config': os.environ.get('KICAD_CONFIG_HOME'),"
             " 'documents': os.environ.get('KICAD_DOCUMENTS_HOME')}))")
ERRMODE_PROBE = ('import ctypes;'
                 'print(ctypes.windll.kernel32.GetErrorMode())')

MASK = 0x8003  # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX


class EnvHardeningTests(unittest.TestCase):
    def test_profile_setup_version_probe_stays_in_the_same_private_profile(self):
        result = subprocess.CompletedProcess([], 0, '10.0.6\n', '')
        with tempfile.TemporaryDirectory() as temp, patch.object(env, 'kicad_cli', return_value=Path('engine')), \
                patch.object(env.subprocess, 'run', return_value=result) as spawn:
            run_hidden(['engine', 'sch', 'export', 'svg'], kicad_config_home=temp,
                       crash_dialogs_suppressed=True)
            self.assertEqual(spawn.call_count, 2)
            probe, export = spawn.call_args_list
            self.assertEqual(probe.args[0], ['engine', '--version'])
            for call in (probe, export):
                self.assertEqual(Path(call.kwargs['env']['KICAD_CONFIG_HOME']).resolve(), Path(temp).resolve()/'config')
                self.assertEqual(Path(call.kwargs['env']['KICAD_DOCUMENTS_HOME']).resolve(), Path(temp).resolve()/'documents')
            settings = json.loads((Path(temp)/'config/10.0/kicad_common.json').read_bytes())
            self.assertEqual(settings['system']['language'], 'English')

    def test_standalone_version_probe_is_private_and_crash_is_not_a_version(self):
        with patch.object(env, 'kicad_cli', return_value=Path('engine')), patch.object(env, 'run_hidden') as run:
            run.return_value = subprocess.CompletedProcess([], 0, '10.0.6\n', '')
            self.assertEqual(env.kicad_version(), '10.0.6')
            args = run.call_args.kwargs
            self.assertTrue(args['crash_dialogs_suppressed'])
            self.assertNotIn('kicad_config_home', args)  # no recursive profile setup
            self.assertEqual(Path(args['extra_env']['KICAD_CONFIG_HOME']).name, 'config')
            self.assertEqual(Path(args['extra_env']['KICAD_DOCUMENTS_HOME']).name, 'documents')
            run.return_value = subprocess.CompletedProcess([], 0xC0000005, '', 'native crash')
            self.assertIsNone(env.kicad_version())

    def test_config_isolation_reaches_the_child(self):
        base = tempfile.mkdtemp(prefix='kicad-isolated-')
        result = run_hidden([sys.executable, '-c', ENV_PROBE],
                            capture_output=True, text=True,
                            kicad_config_home=base)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['config'].lower(),
                         (os.path.join(base, 'config')).lower())
        self.assertEqual(payload['documents'].lower(),
                         (os.path.join(base, 'documents')).lower())

    def test_without_the_flag_the_child_sees_the_caller_profile(self):
        result = run_hidden([sys.executable, '-c', ENV_PROBE],
                            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['config'],
                         os.environ.get('KICAD_CONFIG_HOME'))
        self.assertEqual(payload['documents'],
                         os.environ.get('KICAD_DOCUMENTS_HOME'))

    def test_crash_dialog_mask_is_borrowed_for_the_spawn_not_kept(self):
        kernel32 = ctypes.windll.kernel32
        before = kernel32.GetErrorMode()
        plain = run_hidden([sys.executable, '-c', ERRMODE_PROBE],
                           capture_output=True, text=True)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        # the default child inherits EXACTLY the caller's current mode
        self.assertEqual(int(plain.stdout.strip()), before,
                         'the flag is opt-in: without it the child mode is unchanged')
        suppressed = run_hidden([sys.executable, '-c', ERRMODE_PROBE],
                                capture_output=True, text=True,
                                crash_dialogs_suppressed=True)
        self.assertEqual(suppressed.returncode, 0, suppressed.stderr)
        self.assertEqual(int(suppressed.stdout.strip()) & MASK, MASK,
                         'the child carries the full suppressed mask')
        after = kernel32.GetErrorMode()
        self.assertEqual(after, before,
                         'the parent keeps nothing away from the spawn')


if __name__ == '__main__':
    unittest.main()
