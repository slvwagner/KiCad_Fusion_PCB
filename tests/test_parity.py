"""Tests for the netlist oracle.

Two layers: synthetic netlists, which carry all the diff logic, and a real corpus
supplied externally through ``KFR_PARITY_CORPUS`` -- netlists exported by more than
one engine version from the same design.  The real ones are what make the cross-engine
claim meaningful rather than self-referential, which is why they are read from outside
the repository instead of shipped in it.

The corpus supplies three files, named for the role each plays rather than for any
particular design: ``root-netlist-9.xml`` and ``root-netlist-10.xml`` (the same design
read by two engine versions) and ``root-netlist-resaved.xml`` (one of them re-saved by
the newer engine).
"""
import os
import unittest
from pathlib import Path

from kicad_fusion.verify.parity import (
    NetlistError, compare, nodes_from_pairs, normalize_pin, parse_netlist,
)

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
# A real netlist corpus is evidence, not source: keep it outside the tree and point at
# it by environment variable, so the repository carries no board's bytes.
CORPUS = Path(os.environ.get('KFR_PARITY_CORPUS') or FIXTURES)

def _netlist(tool, nets, components=()):
    comps = ''.join(
        f'<comp ref="{ref}"><value>{value}</value><footprint>{fp}</footprint></comp>'
        for ref, value, fp in components)
    net_xml = ''.join(
        f'<net code="{i}" name="{name}">'
        + ''.join(f'<node ref="{ref}" pin="{pin}"/>' for ref, pin in nodes)
        + '</net>'
        for i, (name, nodes) in enumerate(nets, 1))
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<export version="E">
  <design><tool>{tool}</tool></design>
  <components>{comps}</components>
  <nets>{net_xml}</nets>
</export>'''


BASIC = _netlist(
    'Eeschema 9.0.7',
    [('GND', [('R1', '2'), ('C1', '2')]), ('VOUT', [('R1', '1'), ('C1', '1')])],
    [('R1', '470', 'Resistor_SMD:R_0805_2012Metric'),
     ('C1', '100n', 'Capacitor_SMD:C_0805_2012Metric')])


class ParseTest(unittest.TestCase):

    def test_reads_nodes_nets_and_components(self):
        netlist = parse_netlist(BASIC)
        self.assertEqual(netlist.node_count, 4)
        self.assertEqual(len(netlist.nets), 2)
        self.assertEqual(len(netlist.components), 2)
        self.assertEqual(netlist.tool, 'Eeschema 9.0.7')

    def test_components_on_a_net(self):
        self.assertEqual(parse_netlist(BASIC).components_on('GND'), {('R1', '2'), ('C1', '2')})

    def test_reads_from_bytes_as_well_as_a_path(self):
        self.assertEqual(parse_netlist(BASIC.encode('utf-8')).node_count, 4)

    def test_rejects_a_document_that_is_not_a_netlist(self):
        with self.assertRaises(NetlistError):
            parse_netlist('<?xml version="1.0"?><kicad_sch/>')

    def test_a_duplicated_node_is_counted_twice(self):
        # Multiset, not set: this is what makes "same count, different contents"
        # detectable at all.
        netlist = parse_netlist(_netlist('t', [('N', [('R1', '1'), ('R1', '1')])]))
        self.assertEqual(netlist.node_count, 2)


class NormalizePinTest(unittest.TestCase):

    def test_multi_land_pin_spellings_agree(self):
        self.assertEqual(normalize_pin('6 EP'), normalize_pin('6_EP'))

    def test_whitespace_is_trimmed(self):
        self.assertEqual(normalize_pin(' 1 '), '1')

    def test_none_becomes_empty(self):
        self.assertEqual(normalize_pin(None), '')

    def test_ordinary_pins_are_untouched(self):
        self.assertEqual(normalize_pin('A1'), 'A1')


class CompareTest(unittest.TestCase):

    def test_identical_netlists_match(self):
        self.assertTrue(compare(parse_netlist(BASIC), parse_netlist(BASIC)).ok)

    def test_a_missing_node_is_reported(self):
        thinner = _netlist('t', [('GND', [('R1', '2')]), ('VOUT', [('R1', '1'), ('C1', '1')])])
        result = compare(parse_netlist(BASIC), parse_netlist(thinner))
        self.assertFalse(result.ok)
        self.assertIn('missing', result.summary())
        self.assertEqual([n.ref for n in result.missing], ['C1'])

    def test_an_extra_node_is_reported(self):
        fatter = _netlist('t', [('GND', [('R1', '2'), ('C1', '2'), ('C2', '1')]),
                                ('VOUT', [('R1', '1'), ('C1', '1')])])
        result = compare(parse_netlist(BASIC), parse_netlist(fatter))
        self.assertEqual([n.ref for n in result.extra], ['C2'])

    def test_equal_counts_with_different_membership_is_a_mismatch(self):
        # The lesson the source project paid for: "Counts alone are insufficient
        # evidence of a faithful conversion."  Here C1's two pins have swapped
        # nets -- a plausible miswire -- so both netlists have exactly four
        # nodes and two nets, and a count-based check would pass.
        swapped = _netlist('t', [('GND', [('R1', '2'), ('C1', '1')]),
                                 ('VOUT', [('R1', '1'), ('C1', '2')])])
        expected = parse_netlist(BASIC)
        actual = parse_netlist(swapped)
        self.assertEqual(expected.node_count, actual.node_count)
        self.assertEqual(len(expected.nets), len(actual.nets))
        result = compare(expected, actual)
        self.assertFalse(result.ok)
        self.assertEqual(sum(result.missing.values()), 2)
        self.assertEqual(sum(result.extra.values()), 2)
        self.assertEqual({n.ref for n in result.missing}, {'C1'})

    def test_a_changed_value_is_reported(self):
        altered = _netlist('t',
                           [('GND', [('R1', '2'), ('C1', '2')]), ('VOUT', [('R1', '1'), ('C1', '1')])],
                           [('R1', '4k7', 'Resistor_SMD:R_0805_2012Metric'),
                            ('C1', '100n', 'Capacitor_SMD:C_0805_2012Metric')])
        result = compare(parse_netlist(BASIC), parse_netlist(altered))
        self.assertFalse(result.ok)
        self.assertIn('value', result.component_diffs['R1'])

    def test_component_check_can_be_disabled(self):
        altered = _netlist('t',
                           [('GND', [('R1', '2'), ('C1', '2')]), ('VOUT', [('R1', '1'), ('C1', '1')])],
                           [('R1', '4k7', 'Resistor_SMD:R_0805_2012Metric'),
                            ('C1', '100n', 'Capacitor_SMD:C_0805_2012Metric')])
        self.assertTrue(compare(parse_netlist(BASIC), parse_netlist(altered),
                                check_components=False).ok)

    def test_compare_accepts_paths(self):
        self.assertTrue(compare(BASIC, BASIC).ok)

    def test_spec_side_uses_the_same_normalization(self):
        # A spec that spells a pin "6 EP" must compare equal to a KiCad netlist
        # that spells it "6_EP".
        expected = nodes_from_pairs([('N', 'U1', '6 EP')])
        actual = parse_netlist(_netlist('t', [('N', [('U1', '6_EP')])])).nodes
        self.assertEqual(expected - actual, {})


class ReportTest(unittest.TestCase):

    def test_summary_of_a_match(self):
        self.assertEqual(compare(parse_netlist(BASIC), parse_netlist(BASIC)).summary(),
                         'netlist matches')

    def test_report_is_truncated(self):
        wide = _netlist('t', [(f'N{i}', [('R1', '1')]) for i in range(50)])
        result = compare(parse_netlist(BASIC), parse_netlist(wide))
        self.assertLess(len(result.report(limit=5).splitlines()), 15)


class RealProjectCorpusTest(unittest.TestCase):
    """The oracle against real artifacts, not a fixture we also wrote.

    Skipped unless ``KFR_PARITY_CORPUS`` points at a corpus, so the repository stays
    generic while the oracle can still be proven at real scale and across engines.
    """

    def _load(self, name):
        path = CORPUS / name
        if not path.exists():
            self.skipTest(f'set KFR_PARITY_CORPUS to a corpus containing {name}')
        return parse_netlist(path)

    def test_fixtures_have_real_scale(self):
        netlist = self._load('root-netlist-9.xml')
        self.assertGreater(netlist.node_count, 2000)
        self.assertGreater(len(netlist.components), 500)

    def test_kicad_9_and_kicad_10_netlists_agree_exactly(self):
        # Cross-engine evidence.  Both sides were produced by KiCad parsing the
        # same hierarchical sheets, so agreement is a genuine conversion check
        # rather than our own code agreeing with itself.
        nine = self._load('root-netlist-9.xml')
        ten = self._load('root-netlist-10.xml')
        result = compare(nine, ten)
        self.assertTrue(result.ok, result.report())

    def test_a_resave_does_not_change_connectivity(self):
        ten = self._load('root-netlist-10.xml')
        resaved = self._load('root-netlist-resaved.xml')
        self.assertTrue(compare(ten, resaved).ok)

    def test_the_engines_really_are_different(self):
        # Guards the test above from being vacuous: if all three files came from
        # the same tool, agreeing would prove nothing about cross-engine parity.
        tools = {self._load(name).tool for name in
                 ('root-netlist-9.xml', 'root-netlist-10.xml', 'root-netlist-resaved.xml')}
        self.assertTrue(all(tools), f'expected tool strings, got {tools}')
        self.assertGreater(len(tools), 1, f'expected more than one engine, got {tools}')


if __name__ == '__main__':
    unittest.main()
