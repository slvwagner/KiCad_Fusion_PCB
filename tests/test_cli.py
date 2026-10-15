"""Tests for the CLI, focused on exit codes -- they are the interface.

A caller (or an agent) decides what happened from the exit code, so each of
0/2/5/6 needs a test that would fail if it were silently folded into another.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import cli, evidence, io

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
# A real netlist corpus is evidence, not source: keep it outside the tree and point at
# it by environment variable, so the repository carries no board's bytes.
CORPUS = Path(os.environ.get('KFR_PARITY_CORPUS') or FIXTURES)

NETLIST = '''<?xml version="1.0" encoding="UTF-8"?>
<export version="E">
  <design><tool>Eeschema 9.0.7</tool></design>
  <components><comp ref="R1"><value>470</value><footprint>F</footprint></comp></components>
  <nets><net code="1" name="N"><node ref="R1" pin="1"/></net></nets>
</export>'''


class ExitCodeTest(unittest.TestCase):
    """The codes, named, so a change to one is a visible edit here."""

    def test_the_conventional_values(self):
        self.assertEqual(cli.EXIT_OK, 0)
        self.assertEqual(cli.EXIT_TOOLING, 2)
        self.assertEqual(cli.EXIT_FINDINGS, 5)
        self.assertEqual(cli.EXIT_NOT_VERIFIED, 6)


class EnvCommandTest(unittest.TestCase):

    def test_exit_2_when_kicad_is_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['env']), cli.EXIT_TOOLING)

    def test_exit_0_when_kicad_resolves(self):
        root = os.environ.get('KFR_KICAD_ROOT')
        if not root:
            self.skipTest('set KFR_KICAD_ROOT to exercise the configured path')
        with mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['env']), cli.EXIT_OK)

    def test_json_output_is_parseable(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch('sys.stdout') as out:
                cli.main(['env', '--json'])
        payload = json.loads(''.join(c.args[0] for c in out.write.call_args_list))
        self.assertIn('kicad_cli', payload)


class ParityCommandTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.good = self.root / 'good.xml'
        self.good.write_text(NETLIST, encoding='utf-8')

    def test_exit_0_when_the_netlists_agree(self):
        with mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['parity', str(self.good), str(self.good)]), cli.EXIT_OK)

    def test_exit_5_when_a_node_differs(self):
        other = self.root / 'other.xml'
        other.write_text(NETLIST.replace('name="N"', 'name="M"'), encoding='utf-8')
        with mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['parity', str(self.good), str(other)]), cli.EXIT_FINDINGS)

    def test_exit_2_when_an_input_is_not_a_netlist(self):
        bad = self.root / 'bad.xml'
        bad.write_text('<kicad_sch/>', encoding='utf-8')
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['parity', str(self.good), str(bad)]), cli.EXIT_TOOLING)

    def test_exit_2_when_an_input_is_missing(self):
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['parity', str(self.good), str(self.root / 'nope.xml')]),
                             cli.EXIT_TOOLING)

    def test_a_real_cross_engine_comparison_passes(self):
        nine = CORPUS / 'root-netlist-9.xml'
        ten = CORPUS / 'root-netlist-10.xml'
        if not (nine.exists() and ten.exists()):
            self.skipTest('set KFR_PARITY_CORPUS to a real netlist corpus to run this')
        with mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['parity', str(nine), str(ten)]), cli.EXIT_OK)


class EvidenceCommandTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.artifact = self.root / 'board.kicad_pcb'
        self.artifact.write_bytes(b'(kicad_pcb)')
        self.manifest = self.root / 'manifest.json'
        io.write_json(self.manifest, {
            'bindings': {self.artifact.name: evidence.digest(self.artifact)}})

    def test_exit_0_when_bindings_still_hold(self):
        with mock.patch('sys.stdout'):
            self.assertEqual(cli.main(['evidence', str(self.root), str(self.manifest)]),
                             cli.EXIT_OK)

    def test_exit_2_when_a_bound_file_changed(self):
        self.artifact.write_bytes(b'(kicad_pcb (version 20250114))')
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['evidence', str(self.root), str(self.manifest)]),
                             cli.EXIT_TOOLING)

    def test_exit_2_when_the_manifest_has_no_bindings(self):
        io.write_json(self.manifest, {'unrelated': True})
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['evidence', str(self.root), str(self.manifest)]),
                             cli.EXIT_TOOLING)

    def test_an_empty_manifest_is_not_a_pass(self):
        # A verification that checked nothing must not report success.
        io.write_json(self.manifest, {'bindings': {}})
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['evidence', str(self.root), str(self.manifest)]),
                             cli.EXIT_TOOLING)


class ResolveCommandTest(unittest.TestCase):
    """`kfr resolve` in the tier that has no KiCad.

    Only the failure paths are reachable here: resolving needs the installed
    libraries, so a success case belongs with the corpus and integration tiers.  That
    is the point of these three -- a missing spec, a malformed one, and a machine with
    no KiCad at all must be distinguishable from a spec that simply did not resolve.
    """

    SPEC = '''project: t
components:
  - ref: R1
    value: 470R
    symbol: Device:R
nets:
  - name: A
    terminals: [R1.1]
'''

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.spec = self.root / 'board.yaml'
        self.spec.write_text(self.SPEC, encoding='utf-8')

    def test_exit_2_when_the_spec_is_missing(self):
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['resolve', str(self.root / 'nope.yaml')]),
                             cli.EXIT_TOOLING)

    def test_exit_2_when_the_spec_is_invalid(self):
        bad = self.root / 'bad.yaml'
        bad.write_text('project: p\nnonsense: 1\n', encoding='utf-8')
        with mock.patch('sys.stderr'):
            self.assertEqual(cli.main(['resolve', str(bad)]), cli.EXIT_TOOLING)

    def test_exit_2_when_kicad_is_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch('sys.stderr'), mock.patch('sys.stdout'):
                self.assertEqual(cli.main(['resolve', str(self.spec)]), cli.EXIT_TOOLING)


if __name__ == '__main__':
    unittest.main()
