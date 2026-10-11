"""The acceptance slice: a spec goes in, a schematic KiCad vouches for comes out.

This is the only test in the suite that runs the whole pipeline against the real
KiCad, and the only one whose verdict comes from KiCad rather than from us.  Every
clause of the milestone is one assertion here:

1. ``boards/blink.yaml`` names no library symbol, so resolution really happened.
2. KiCad loads the sheet we wrote -- proven by its netlist export succeeding at all.
3. That netlist is the connectivity the spec asked for, compared as a *multiset*: no
   node missing, no node extra, so "the same number of nodes either side" cannot pass
   for a match.
4. ``sch erc --exit-code-violations`` exits 0, which is a different question from (3):
   a pin that nothing drives netlists exactly as intended and is still wrong.
5. Regenerating from the same spec gives byte-identical output.

Skipped unless ``KFR_KICAD_ROOT`` is set.  It needs the real libraries (the corpus is
~235 MB) *and* ``boards/blink.yaml``.  If the pin transform in ``synth/quantize.py``
were wrong, clause 3 would fail with nodes missing rather than passing quietly, which
is what makes this the calibration instrument and not merely a regression test.

The artifacts are built once for the class: resolution alone reads the corpus, and
running it per test would triple the cost of the slowest module in the suite.
"""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import env
from kicad_fusion.cli import main
from kicad_fusion.emit import kicad_sch
from kicad_fusion.ir import spec as spec_module
from kicad_fusion.libs import resolve
from kicad_fusion.libs.symbol_index import SymbolIndex
from kicad_fusion.synth import design
from kicad_fusion.verify import erc, parity

REPO = Path(__file__).resolve().parent.parent
BLINK = REPO / 'boards' / 'blink.yaml'

_ARTIFACTS = {}


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        env.kicad_root()
    except env.ConfigError:
        return False
    return BLINK.is_file()


def artifacts():
    """Build the sheet once and keep everything the clauses are asserted against."""
    if _ARTIFACTS:
        return _ARTIFACTS
    folder = tempfile.TemporaryDirectory()
    outdir = Path(folder.name) / 'blink'
    loaded = spec_module.load_spec(BLINK)
    symbols = SymbolIndex()
    resolution = resolve.resolve(loaded, symbols=symbols)
    model, summary = design.build_model(loaded, resolution, symbols)
    written = design.emit(model, outdir)
    cli = env.kicad_cli()

    netlist = outdir / 'blink.net.xml'
    export_code, out, err = parity.export_netlist(written['schematic'], netlist, cli=cli)
    erc_report = outdir / 'blink.erc.json'
    erc_code, erc_out, erc_err = erc.run_erc(written['schematic'], erc_report, cli=cli)

    _ARTIFACTS.update({
        'folder': folder, 'outdir': outdir, 'spec': loaded, 'symbols': symbols,
        'resolution': resolution, 'model': model, 'summary': summary,
        'written': written, 'cli': cli, 'netlist_path': netlist,
        'export_code': export_code, 'export_output': out + err,
        'erc_path': erc_report, 'erc_code': erc_code, 'erc_output': erc_out + erc_err,
        'netlist': parity.parse_netlist(netlist) if export_code == 0 else None,
        'erc': erc.parse_erc_report(erc_report) if erc_report.is_file() else None,
    })
    return _ARTIFACTS


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the acceptance slice')
class VerticalSliceTest(unittest.TestCase):

    def test_the_spec_names_no_library_symbol(self):
        # Without this, "resolved with no hand-supplied lib_id" would be true by
        # construction: the spec would already say Device:R and resolution would be a
        # lookup rather than a resolution.  Checked structurally rather than by
        # searching the text for "symbol", which would also match the prose.
        made = artifacts()
        for component in made['spec']['components']:
            with self.subTest(ref=component['ref']):
                self.assertEqual(resolve.selectors_of(component), ['mpn'],
                                 f'{component["ref"]} carries a selector other than mpn')
        self.assertEqual(sorted(made['resolution']['components']),
                         ['C1', 'C2', 'D1', 'J1', 'R1', 'U1'])

    def test_every_part_resolves_by_its_mpn(self):
        made = artifacts()
        self.assertTrue(made['resolution']['ok'],
                        f'findings: {made["resolution"]["findings"]}')
        for ref, record in sorted(made['resolution']['components'].items()):
            with self.subTest(ref=ref):
                self.assertEqual(record['selector_used'], 'mpn',
                                 f'{ref} should be identified by MPN, not a symbol')
                self.assertTrue(record['pin_numbers'], f'{ref} resolved with no pins')

    def test_the_flags_are_only_where_nothing_else_drives_the_net(self):
        # VIN and GND carry a power_in pin with nothing to drive it; +5V is driven by
        # the regulator's VO.  A rule that flagged every supply would put a flag on
        # +5V as well, and a rule that flagged none would fail the ERC clause.
        made = artifacts()
        flags = design.supply_flags(made['resolution'], made['symbols'])
        self.assertEqual(sorted(flags), ['GND', 'VIN'])
        self.assertEqual(set(flags.values()), {'power:PWR_FLAG'})

    def test_kicad_loads_the_sheet_we_wrote(self):
        made = artifacts()
        self.assertEqual(made['export_code'], 0,
                         f'KiCad could not read our sheet:\n'
                         f'{made["export_output"][-800:]}')

    def test_the_netlist_is_the_connectivity_the_spec_asked_for(self):
        made = artifacts()
        intended = parity.Netlist(
            parity.nodes_from_pairs([(f'/{net}', ref, pin) for net, ref, pin
                                     in resolve.intended_nodes(made['resolution'])]),
            {}, {})
        comparison = parity.compare(intended, made['netlist_path'], check_components=False)
        self.assertTrue(comparison.ok, comparison.report())
        self.assertEqual(comparison.missing, {})
        self.assertEqual(comparison.extra, {})
        self.assertGreater(intended.node_count, 10, 'the comparison was nearly vacuous')

    def test_each_net_carries_exactly_the_terminals_the_spec_put_on_it(self):
        made = artifacts()
        by_name = {net['name']: net for net in made['resolution']['nets']}
        for net in made['spec']['nets']:
            with self.subTest(net=net['name']):
                wanted = {(t['ref'], t['number'])
                          for t in by_name[net['name']]['terminals']}
                # KiCad spells a local label's net "/NAME": the leading slash is the
                # sheet path, not part of the name.  Comparing without knowing that
                # would report every terminal as missing.
                self.assertEqual(made['netlist'].components_on('/' + net['name']), wanted)
        self.assertEqual(sorted(made['netlist'].nets), ['/+5V', '/GND', '/LED_A', '/VIN'])

    def test_the_supply_flags_drive_the_nets_without_entering_the_netlist(self):
        # A flag has no land, so KiCad omits it -- which is why the parity expectation
        # needs no allowance for it.  If that ever changed, the two extra nodes would
        # show up here rather than being papered over in the comparison.
        made = artifacts()
        self.assertEqual(sorted(made['netlist'].components), ['C1', 'C2', 'D1', 'J1',
                                                               'R1', 'U1'])
        for ref in ('#FLG1', '#FLG2'):
            self.assertNotIn(ref, made['netlist'].components)
        text = (made['outdir'] / 'blink.kicad_sch').read_text(encoding='utf-8')
        self.assertIn('"#FLG1"', text)
        self.assertIn('power:PWR_FLAG', text)

    def test_erc_passes_with_zero_violations(self):
        made = artifacts()
        self.assertIsNotNone(made['erc'],
                             f'ERC left no report (exit {made["erc_code"]}):\n'
                             f'{made["erc_output"][-800:]}')
        self.assertEqual(
            made['erc']['count'], 0,
            erc.summarize(made['erc']) + '\n' + '\n'.join(
                f'  {v["severity"]}: {v["type"]}: {v["description"]} {v["item"]}'
                for v in made['erc']['violations'][:10]))
        self.assertEqual(made['erc_code'], 0)

    def test_regenerating_gives_the_same_bytes(self):
        made = artifacts()
        again = design.build_model(made['spec'], made['resolution'], made['symbols'])[0]
        first = kicad_sch.render_sheet(made['model'])
        second = kicad_sch.render_sheet(again)
        self.assertEqual(first, second)
        self.assertEqual(hashlib.sha256(first.encode('utf-8')).hexdigest(),
                         hashlib.sha256(second.encode('utf-8')).hexdigest())
        self.assertEqual((made['outdir'] / 'blink.kicad_sch').read_text(encoding='utf-8'),
                         first)
        self.assertIn('(version 20250114)', first)

    def test_the_embedded_symbols_carry_no_ten_dialect_tag(self):
        # The libraries are written at (version 20251024) and the sheet at 20250114.
        # KiCad 10 happens to tolerate the newer tags inside the older sheet, which is
        # exactly why this needs asserting: leniency is not a contract, and a reader
        # that implements 20250114 properly would reject them.
        text = (artifacts()['outdir'] / 'blink.kicad_sch').read_text(encoding='utf-8')
        for tag in ('in_pos_files', 'duplicate_pin_numbers_are_jumpers', 'show_name',
                    'body_styles'):
            self.assertNotIn(tag, text)


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the acceptance slice')
class CommandLineTest(unittest.TestCase):
    """``kfr synth sch`` end to end, so the exit-code contract is exercised too."""

    def test_the_command_exits_zero_and_writes_a_hash_bound_report(self):
        with tempfile.TemporaryDirectory() as folder:
            outdir = Path(folder) / 'blink'
            self.assertEqual(main(['synth', 'sch', str(BLINK), '--outdir', str(outdir)]), 0)

            manifest = json.loads((outdir / 'synth.json').read_text(encoding='utf-8'))
            self.assertTrue(manifest['ok'])
            self.assertEqual(manifest['tool']['kicad_version'], env.kicad_version())
            self.assertTrue(manifest['netlist']['ok'])
            self.assertEqual(manifest['erc']['count'], 0)
            self.assertEqual(manifest['summary']['components'], 8)   # six parts, two flags
            self.assertEqual(manifest['summary']['terminals'], 13)
            self.assertEqual(manifest['summary']['supply_flags'],
                             {'#FLG1': 'VIN', '#FLG2': 'GND'})

            # The report is bound to the bytes it was made about, and the binding is
            # re-checkable -- a report naming a hash that does not match is not
            # evidence of anything.
            self.assertIn('blink.kicad_sch', manifest['bindings'])
            for name, digest in manifest['bindings'].items():
                self.assertEqual(
                    hashlib.sha256((outdir / name).read_bytes()).hexdigest(), digest)

    def test_a_spec_that_does_not_resolve_fails_without_writing_a_sheet(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'bad.yaml'
            bad.write_text('project: bad\ncomponents:\n  - ref: U9\n    value: x\n'
                           '    mpn: NOSUCHPART\nnets:\n  - name: A\n    terminals: [U9.1]\n',
                           encoding='utf-8')
            outdir = Path(folder) / 'out'
            self.assertEqual(main(['synth', 'sch', str(bad), '--outdir', str(outdir)]), 5)
            self.assertFalse((outdir / 'bad.kicad_sch').exists(),
                             'a spec that did not resolve must not produce a sheet')


if __name__ == '__main__':
    unittest.main()
