"""The fanout slice: 196 balls, every one brought out, judged by KiCad.

The second board that runs the whole pipeline, and the first that is a real part rather
than a toy.  What it adds over ``test_vertical_slice.py`` is *scale* -- 197 parts, 164
nets, 392 terminals, one part whose symbol has eleven units and 31 hidden pins -- so
every assumption that holds for six parts is put under load here.

Clause 4 is the one to read carefully.  ERC is **not** clean on this board and is not
asserted to be: the part's library types all 48 of its supply balls ``power_out``, so
putting the ground balls on the one net they physically share makes KiCad report
``pin_to_pin`` for them.  What is asserted instead is the **exact set of findings**, so
the board cannot drift -- neither into more findings (a regression) nor, without someone
noticing and saying so, into fewer (a symbol edited until the check went green).

Skipped unless ``KFR_KICAD_ROOT`` is set.  Building the model routes 164 nets and
resolving reads the whole symbol corpus, so the artifacts are made once for the class.
"""

import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import env
from kicad_fusion.emit import kicad_sch
from kicad_fusion.ir import spec as spec_module
from kicad_fusion.libs import resolve
from kicad_fusion.libs.symbol_index import SymbolIndex
from kicad_fusion.synth import design
from kicad_fusion.verify import erc, legibility, parity

REPO = Path(__file__).resolve().parent.parent
BOARD = REPO / 'boards' / 'rt1062' / 'rt1062.yaml'

BALLS = 196
NETS = 164
TERMINALS = 392

# The whole ERC surface this board is expected to produce, pinned.  `pin_to_pin` is the
# open item documented in docs/findings.md; `lib_symbol_mismatch` says the sheet draws a
# redrawn part, which is true and intended.
#
# Counted in *items*, which is what `verify/erc.py` records: KiCad names both pins of a
# pin_to_pin violation, and each is a place a reader has to go and look.  So this is 31
# violations over 62 items.
EXPECTED_ERC = {('pin_to_pin', 'error'): 62, ('lib_symbol_mismatch', 'warning'): 1}

_ARTIFACTS = {}


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        env.kicad_root()
    except env.ConfigError:
        return False
    return BOARD.is_file()


def artifacts():
    """Build the board once and keep everything the clauses are asserted against."""
    if _ARTIFACTS:
        return _ARTIFACTS
    folder = tempfile.TemporaryDirectory()
    outdir = Path(folder.name) / 'rt1062'
    loaded = spec_module.load_spec(BOARD)
    symbols = resolve.symbol_index_for(loaded)
    resolution = resolve.resolve(loaded, symbols=symbols)
    model, summary = design.build_model(loaded, resolution, symbols)
    written = design.emit(model, outdir)
    cli = env.kicad_cli()

    netlist = outdir / 'rt1062.net.xml'
    export_code, out, err = parity.export_netlist(written['schematic'], netlist, cli=cli)
    erc_report = outdir / 'rt1062.erc.json'
    erc_code, erc_out, erc_err = erc.run_erc(written['schematic'], erc_report, cli=cli)

    _ARTIFACTS.update({
        'folder': folder, 'outdir': outdir, 'spec': loaded, 'symbols': symbols,
        'resolution': resolution, 'model': model, 'summary': summary,
        'written': written, 'cli': cli, 'netlist_path': netlist,
        'export_code': export_code, 'export_output': out + err,
        'erc_code': erc_code, 'erc_output': erc_out + erc_err,
        'netlist': parity.parse_netlist(netlist) if export_code == 0 else None,
        'erc': erc.parse_erc_report(erc_report) if erc_report.is_file() else None,
    })
    return _ARTIFACTS


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the fanout slice')
class FanoutSliceTest(unittest.TestCase):

    def test_every_ball_and_every_land_resolves(self):
        made = artifacts()
        self.assertTrue(made['resolution']['ok'],
                        f'findings: {made["resolution"]["findings"][:6]}')
        self.assertEqual(len(made['resolution']['components']), BALLS + 1)
        # The eleven-unit part is merged, or 164 of its pins would come back as
        # "no such pin" and the spec would not resolve at all.
        self.assertEqual(len(made['resolution']['components']['U1']['pin_numbers']), BALLS)

    def test_every_net_routed_rather_than_falling_back_to_a_label_per_pin(self):
        # The fallback would net the board correctly and draw it badly, so the netlist
        # cannot tell the two apart -- the count of labels can.  One label per routed
        # net; a fallback writes one per pin on top of that.
        made = artifacts()
        self.assertEqual(len(made['summary']['routed']), NETS)
        self.assertEqual(made['summary']['labels'], NETS,
                         'a net fell back to a label per pin, so it did not route')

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
        self.assertEqual(intended.node_count, TERMINALS)

    def test_regenerating_gives_the_same_bytes(self):
        made = artifacts()
        again = design.emit(made['model'], Path(made['folder'].name) / 'again')
        self.assertEqual(made['written']['schematic'].read_bytes(),
                         again['schematic'].read_bytes())
        self.assertEqual(kicad_sch.render_sheet(made['model']),
                         kicad_sch.render_sheet(made['model']))

    def test_the_net_names_do_not_lie_across_each_other(self):
        # The defect this board actually had, pinned so it cannot come back: 88 of the
        # 164 names overlapped, every one of them in a row and none in a column, because
        # the rows spread their lands along the direction the text ran.  Writing a name
        # along its own wire fixed all 88 at once.
        #
        # Asserted for the labels alone.  The lands' Reference and Value fields still
        # overlap and are a presentation decision that has not been made -- see
        # docs/findings.md -- so this test deliberately does not pretend to cover them.
        made = artifacts()
        report = legibility.measure(
            made['written']['schematic'].read_text(encoding='utf-8'), ('label',))
        self.assertEqual(report['drawn'], NETS)
        self.assertEqual(report['overlapping'], 0,
                         f'{report["overlapping"]} of {report["drawn"]} net names lie '
                         f'across another: {report["sample"]}')

    def test_the_project_carries_the_library_the_part_came_from(self):        # The sheet embeds every symbol, so it loads without this -- but its symbols
        # name a library, and a project that names a library it does not hold is one
        # nobody can edit.  KiCad reports exactly that if this stops being written.
        made = artifacts()
        table = (made['outdir'] / 'sym-lib-table').read_text(encoding='utf-8')
        self.assertIn('(name "rt1062")', table)
        self.assertTrue((made['outdir'] / 'rt1062.kicad_sym').is_file())

    def test_the_erc_findings_are_exactly_the_ones_that_are_understood(self):
        # Not "erc is clean" -- it is not, and asserting that would be a lie.  The whole
        # surface is pinned instead, so a change in either direction is a failure
        # someone has to look at.  See docs/findings.md, "Open, and for a human".
        made = artifacts()
        self.assertIsNotNone(made['erc'], f'no ERC report:\n{made["erc_output"][-800:]}')
        found = {}
        for violation in made['erc']['violations']:
            key = (violation['type'], violation['severity'])
            found[key] = found.get(key, 0) + 1
        self.assertEqual(found, EXPECTED_ERC,
                         'the ERC surface moved; if the part library was re-typed to '
                         'clear pin_to_pin, say so in docs/findings.md and update this')


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to run the fanout slice')
class FanoutOrderTest(unittest.TestCase):
    """Whether 'it routes' is a property of the design or of the spec file's line order.

    It cost 16 unroutable nets to learn that the answer used to be the second, so the
    question is asked on purpose rather than left to be discovered again.  Reversing the
    net order is the cheapest order that is most unlike the original.
    """

    def test_the_routing_does_not_depend_on_the_order_the_nets_are_listed_in(self):
        made = artifacts()
        flipped = dict(made['resolution'])
        flipped['nets'] = list(reversed(made['resolution']['nets']))
        # build_model refuses to emit when any terminal is unwired, so a completed build
        # is itself the claim; the counts below say the same thing about the drawing.
        _, summary = design.build_model(made['spec'], flipped, made['symbols'])
        self.assertEqual(len(summary['routed']), NETS)
        self.assertEqual(summary['labels'], NETS)
        self.assertEqual(summary['wires'], made['summary']['wires'])


if __name__ == '__main__':
    unittest.main()
