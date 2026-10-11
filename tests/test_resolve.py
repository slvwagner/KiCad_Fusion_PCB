"""Tests for the resolver.

The resolver is where a wrong answer is cheapest to produce and most expensive to
live with: everything downstream is judged against what it chose, so a plausible
wrong symbol makes every later check agree with a mistake.  Most of this file is
therefore about refusal and about the report -- that precedence is visible, and that
every candidate passed over is named.
"""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.ir import spec as spec_module
from kicad_fusion.libs import resolve as resolve_module
from kicad_fusion.libs.footprint_index import FootprintIndex
from kicad_fusion.libs.symbol_index import SymbolIndex

HEAD = '(kicad_symbol_lib\n\t(version 20251024)\n\t(generator "kicad_symbol_editor")\n'


def pin(number, name='~', kind='passive', alternates=(), at='0 0 0'):
    alts = ''.join(f'\n\t\t\t\t(alternate "{alt}" input line)' for alt in alternates)
    return (f'\t\t\t(pin {kind} line\n'
            f'\t\t\t\t(at {at})\n'
            f'\t\t\t\t(length 2.54)\n'
            f'\t\t\t\t(name "{name}"\n'
            f'\t\t\t\t\t(effects (font (size 1.27 1.27)))\n'
            f'\t\t\t\t)\n'
            f'\t\t\t\t(number "{number}"\n'
            f'\t\t\t\t\t(effects (font (size 1.27 1.27)))\n'
            f'\t\t\t\t){alts}\n'
            f'\t\t\t)\n')


def symbol(name, pins, keywords=None, description=None):
    props = ''
    if keywords:
        props += (f'\t\t(property "ki_keywords" "{keywords}"\n'
                  f'\t\t\t(at 0 0 0)\n'
                  f'\t\t\t(effects (font (size 1.27 1.27)))\n\t\t)\n')
    if description:
        props += (f'\t\t(property "Description" "{description}"\n'
                  f'\t\t\t(at 0 0 0)\n'
                  f'\t\t\t(effects (font (size 1.27 1.27)))\n\t\t)\n')
    return (f'\t(symbol "{name}"\n'
            f'\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n'
            f'\t\t(property "Reference" "U"\n\t\t\t(at 0 0 0)\n'
            f'\t\t\t(effects (font (size 1.27 1.27)))\n\t\t)\n'
            f'\t\t(property "Value" "{name}"\n\t\t\t(at 0 0 0)\n'
            f'\t\t\t(effects (font (size 1.27 1.27)))\n\t\t)\n'
            f'{props}'
            f'\t\t(symbol "{name}_1_1"\n{"".join(pins)}\t\t)\n'
            f'\t)\n')


def footprint(name, pads):
    body = ''.join(f'\t(pad "{pad}" smd circle\n\t\t(at 0 0)\n\t\t(size 0.5 0.5)\n'
                   f'\t\t(layers "F.Cu")\n\t)\n' for pad in pads)
    return f'(footprint "{name}"\n\t(version 20240108)\n\t(layer "F.Cu")\n{body})\n'


class ResolverCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self._symbols = None

    def library(self, name, *symbols):
        path = self.root / f'{name}.kicad_sym'
        path.write_text(HEAD + ''.join(symbols) + ')\n', encoding='utf-8')
        return path

    def footprints(self, nickname, **items):
        directory = self.root / f'{nickname}.pretty'
        directory.mkdir(exist_ok=True)
        for name, pads in items.items():
            (directory / f'{name}.kicad_mod').write_text(footprint(name, pads), encoding='utf-8')
        return directory

    def resolve(self, text, *libraries, footprints=None, mpn_map=None):
        spec = spec_module.parse_spec(text, source='spec.yaml')
        return resolve_module.resolve(
            spec,
            symbols=SymbolIndex(libraries=list(libraries)),
            footprints=FootprintIndex(directories=footprints or []),
            mpn_map=mpn_map if mpn_map is not None else {})

    def standard_parts(self):
        """A library with the shapes the interesting cases need."""
        return self.library(
            'Device',
            symbol('R', [pin('1'), pin('2')]),
            symbol('C', [pin('1'), pin('2')]),
            symbol('Named', [pin('1', name='IN', alternates=('ALTIN',)),
                             pin('2', name='OUT')]),
            symbol('Three', [pin('1'), pin('2'), pin('3')]),
            symbol('LM7805XX', [pin('1')]),
            symbol('Filter_A', [pin('1')], keywords='filter active'),
            symbol('Filter_B', [pin('1')], keywords='filter active'))


ONE = '''project: t
components:
  - ref: R1
    value: 470R
    symbol: Device:R
nets:
  - name: A
    terminals: [R1.1]
'''


class ResolutionTest(ResolverCase):

    def test_the_acceptance_shape_resolves(self):
        result = self.resolve(ONE, self.standard_parts())
        self.assertTrue(result['ok'], result['findings'])
        self.assertEqual(result['components']['R1']['lib_id'], 'Device:R')
        self.assertEqual(result['components']['R1']['selector_used'], 'symbol')

    def test_an_unnamed_pin_still_matches_by_number(self):
        # Device:R's pins are named '~', which reads as an empty name.  A resolver
        # that matched terminals against pin *names* would find nothing for the
        # commonest part in electronics.
        result = self.resolve(ONE, self.standard_parts())
        self.assertEqual(result['nets'][0]['terminals'][0]['number'], '1')

    def test_pins_match_by_number_then_name_then_alternate(self):
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    symbol: Device:Named\n'
                'nets:\n  - name: A\n    terminals: [U1.2, U1.OUT, U1.ALTIN]\n')
        result = self.resolve(text, self.standard_parts())
        numbers = [t['number'] for t in result['nets'][0]['terminals']]
        self.assertEqual(numbers, ['2', '2', '1'])

    def test_the_report_is_json_serialisable(self):
        # The live SymbolDef holds a parsed tree.  If one leaked into the report the CLI
        # could not write it, and the failure would be at the very end of a run.
        # json.dumps alone would not catch that -- Node subclasses list, so it would
        # cheerfully serialise the tree -- so the report is walked looking for one.
        from kicad_fusion.ir.sexpr import Node
        result = self.resolve(ONE, self.standard_parts())

        def walk(value, path):
            if isinstance(value, Node):
                self.fail(f'a live s-expression tree leaked into {path}')
            if isinstance(value, dict):
                for key, item in value.items():
                    walk(item, f'{path}.{key}')
            elif isinstance(value, (list, tuple)):
                for index, item in enumerate(value):
                    walk(item, f'{path}[{index}]')

        walk(result, 'report')
        json.dumps(result)


class PrecedenceTest(ResolverCase):

    def test_the_symbol_selector_wins_over_mpn(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n'
                '    symbol: Device:R\n    mpn: ANY\nnets:\n  - name: A\n'
                '    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts(), mpn_map={'ANY': 'Nowhere:Other'})
        record = result['components']['R1']
        self.assertEqual(record['selector_used'], 'symbol')
        self.assertEqual(record['lib_id'], 'Device:R')
        # Present but never consulted: visible in the report, so precedence is auditable.
        self.assertEqual(record['selectors_present'], ['symbol', 'mpn'])
        self.assertIsNone(result['candidates']['R1']['mpn'])

    def test_mpn_resolves_through_the_project_map(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    mpn: RC0805\n'
                'nets:\n  - name: A\n    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts(), mpn_map={'RC0805': 'Device:R'})
        self.assertTrue(result['ok'], result['findings'])
        self.assertEqual(result['components']['R1']['selector_used'], 'mpn')
        self.assertTrue(result['candidates']['R1']['mpn']['map_hit'])

    def test_a_missing_symbol_names_the_same_name_elsewhere(self):
        # 'Nowhere:R' is not installed, and 'R' does exist elsewhere -- reporting those
        # candidates is the whole point: it is usually the library prefix that is wrong.
        other = self.library('Other', symbol('R', [pin('1')]))
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    symbol: Nowhere:R\n'
                'nets:\n  - name: A\n    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts(), other)
        self.assertFalse(result['ok'])
        self.assertEqual([f['kind'] for f in result['findings']], ['no-such-symbol'])
        rejected = result['candidates']['R1']['symbol']['rejected']
        self.assertEqual([item['candidate'] for item in rejected], ['Device:R', 'Other:R'])
        self.assertIn('different library', rejected[0]['why'])

    def test_an_unmapped_mpn_names_what_it_passed_over(self):
        # A bare "not mapped" invites someone to guess.  The corpus is searched for
        # the number and every near miss is recorded as rejected.
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    mpn: LM7805\n'
                'nets:\n  - name: A\n    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts(), mpn_map={})
        self.assertFalse(result['ok'])
        self.assertEqual([f['kind'] for f in result['findings']], ['mpn-not-mapped'])
        rejected = result['candidates']['R1']['mpn']['rejected']
        self.assertIn('Device:LM7805XX', [item['candidate'] for item in rejected])
        self.assertIn('mentions', rejected[0]['why'])
        self.assertEqual([item['candidate'] for item in result['rejected']],
                         ['Device:LM7805XX'])

    def test_a_unique_hint_resolves(self):
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    hint: Three\n'
                'nets:\n  - name: A\n    terminals: [U1.1]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertTrue(result['ok'], result['findings'])
        self.assertEqual(result['components']['U1']['lib_id'], 'Device:Three')

    def test_an_ambiguous_hint_picks_none(self):
        # Two symbols score identically.  Choosing between them would be a coin toss
        # dressed up as a resolution, so the resolver refuses and ranks both.
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    hint: filter\n'
                'nets:\n  - name: A\n    terminals: [U1.1]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertFalse(result['ok'])
        finding = result['findings'][0]
        self.assertEqual(finding['kind'], 'ambiguous-hint')
        self.assertIn('Device:Filter_A', finding['detail'])
        self.assertIn('Device:Filter_B', finding['detail'])
        ranked = result['candidates']['U1']['hint']['ranked']
        scores = [item['score'] for item in ranked]
        self.assertEqual(len(ranked), 2, f'expected exactly the two filters, got {ranked}')
        self.assertEqual(len(set(scores)), 1, f'expected a genuine tie, got {scores}')
        self.assertGreater(scores[0], 0)

    def test_a_hint_matching_nothing_is_a_finding(self):
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    hint: nothingatall\n'
                'nets:\n  - name: A\n    terminals: [U1.1]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertEqual([f['kind'] for f in result['findings']], ['hint-found-nothing'])


class FootprintTest(ResolverCase):

    def test_a_pin_without_a_pad_is_a_finding(self):
        # The failure DRC cannot see: the extra pin never had a land to fail to reach.
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    symbol: Device:Three\n'
                '    footprint: TwoPad:Thing\nnets:\n  - name: A\n    terminals: [U1.1]\n')
        directory = self.footprints('TwoPad', Thing=['1', '2'])
        result = self.resolve(text, self.standard_parts(), footprints=[directory])
        finding = [f for f in result['findings'] if f['kind'] == 'pin-without-pad'][0]
        self.assertIn('3', finding['detail'])
        self.assertEqual(result['components']['U1']['unmatched_pins'], ['3'])
        self.assertFalse(result['components']['U1']['ok'])

    def test_a_matching_footprint_is_quiet(self):
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    symbol: Device:R\n'
                '    footprint: TwoPad:Thing\nnets:\n  - name: A\n    terminals: [U1.1]\n')
        directory = self.footprints('TwoPad', Thing=['1', '2'])
        result = self.resolve(text, self.standard_parts(), footprints=[directory])
        self.assertTrue(result['ok'], result['findings'])
        self.assertEqual(result['components']['U1']['footprint_pads'], ['1', '2'])

    def test_a_missing_footprint_is_a_finding(self):
        text = ('project: t\ncomponents:\n  - ref: U1\n    value: v\n    symbol: Device:R\n'
                '    footprint: Nowhere:Thing\nnets:\n  - name: A\n    terminals: [U1.1]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertEqual([f['kind'] for f in result['findings']], ['no-such-footprint'])


class NetTest(ResolverCase):

    def test_a_pin_that_matches_nothing_is_a_finding(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    symbol: Device:R\n'
                'nets:\n  - name: A\n    terminals: [R1.9]\n')
        result = self.resolve(text, self.standard_parts())
        finding = result['findings'][0]
        self.assertEqual(finding['kind'], 'no-such-pin')
        self.assertIn("none of ['1', '2']", finding['detail'])

    def test_a_terminal_on_an_unresolved_part_is_reported_without_a_second_finding(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    symbol: Nowhere:R\n'
                'nets:\n  - name: A\n    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts())
        # One root cause, one finding.  The terminal is still shown unbound and the net
        # is not ok, but the failure is reported where it happened rather than once per
        # symptom -- otherwise a part on six nets would look like seven problems.
        self.assertEqual([f['kind'] for f in result['findings']], ['no-such-symbol'])
        self.assertIsNone(result['nets'][0]['terminals'][0]['number'])
        self.assertFalse(result['nets'][0]['ok'])
        self.assertFalse(result['components']['R1']['ok'])

    def test_intended_nodes_carry_pin_numbers(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    symbol: Device:R\n'
                '  - ref: C1\n    value: v\n    symbol: Device:C\n'
                'nets:\n  - name: A\n    terminals: [R1.1, C1.1]\n'
                '  - name: B\n    terminals: [R1.2, C1.2]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertEqual(resolve_module.intended_nodes(result),
                         [('A', 'R1', '1'), ('A', 'C1', '1'),
                          ('B', 'R1', '2'), ('B', 'C1', '2')])

    def test_a_part_on_no_net_still_resolves(self):
        text = ('project: t\ncomponents:\n  - ref: R1\n    value: v\n    symbol: Device:R\n'
                '  - ref: H1\n    value: hole\n    symbol: Device:C\n'
                'nets:\n  - name: A\n    terminals: [R1.1]\n')
        result = self.resolve(text, self.standard_parts())
        self.assertTrue(result['ok'], result['findings'])
        self.assertEqual(result['components']['H1']['lib_id'], 'Device:C')


class MpnMapTest(ResolverCase):

    def test_a_missing_map_is_not_an_error_until_an_mpn_needs_it(self):
        spec = spec_module.parse_spec(ONE, source='spec.yaml')
        spec['path'] = str(self.root / 'spec.yaml')
        self.assertEqual(resolve_module.load_mpn_map(spec), {})

    def test_an_unreadable_map_is_a_resolution_error(self):
        (self.root / 'mpn-map.yaml').write_text('A: {bad}\n', encoding='utf-8')
        spec = spec_module.parse_spec(ONE, source='spec.yaml')
        spec['path'] = str(self.root / 'spec.yaml')
        with self.assertRaises(resolve_module.ResolutionError) as caught:
            resolve_module.load_mpn_map(spec)
        self.assertIn('flow mappings', str(caught.exception))

    def test_a_map_must_hold_strings(self):
        (self.root / 'mpn-map.yaml').write_text('A:\n  - 1\n', encoding='utf-8')
        spec = spec_module.parse_spec(ONE, source='spec.yaml')
        spec['path'] = str(self.root / 'spec.yaml')
        with self.assertRaises(resolve_module.ResolutionError) as caught:
            resolve_module.load_mpn_map(spec)
        self.assertIn('must map to a', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
