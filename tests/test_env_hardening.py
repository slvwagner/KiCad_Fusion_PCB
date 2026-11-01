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

from kicad_fusion.env import run_hidden

ENV_PROBE = ('import json, os;'
             "print(json.dumps({'config': os.environ.get('KICAD_CONFIG_HOME'),"
             " 'documents': os.environ.get('KICAD_DOCUMENTS_HOME')}))")
ERRMODE_PROBE = ('import ctypes;'
                 'print(ctypes.windll.kernel32.GetErrorMode())')

MASK = 0x8003  # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX


class EnvHardeningTests(unittest.TestCase):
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