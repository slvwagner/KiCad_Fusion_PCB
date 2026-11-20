"""Two connectors compared pin by pin: stated mapping, stated normalisation, no guessing.

On invented designs (``native_fixture.py``): a four-way connector on each of two
boards.  What is proved: the straight and the reversed rule are scored and the
better one named; a stated prefix is stripped and the raw names stay visible; a
difference is exit 5; unequal pin counts, non-numeric connected pads and unknown
references are exit 2; a schematic and a KiCad board give the same table as a
native board; neither input is written.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import interface_pins

_SPEC = importlib.util.spec_from_file_location(
    'native_fixture', Path(__file__).resolve().parent / 'native_fixture.py')
fixture = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fixture)


def board(nets, reference='J1', packages=None, pads=4):
    """A board with one connector whose pads 1..N carry ``nets`` (``None``: unconnected)."""
    signals = {}
    for pad, net in enumerate(nets, 1):
        if net is not None:
            signals.setdefault(net, []).append((reference, str(pad)))
    return fixture.board(elements=[(reference, 'CONN4', 10, 5, 'R0')], signals=signals,
                         packages=packages or fixture.connector())


def kicad_board(nets, reference='J1'):
    pads = ' '.join('(pad "%d" smd rect (at %d 0) (size 1 1) (layers "F.Cu")%s)'
                    % (index, index, '' if net is None else ' (net "%s")' % net)
                    for index, net in enumerate(nets, 1))
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") '
            '(layers (0 "F.Cu" signal) (2 "B.Cu" signal)) '
            '(footprint "L:CONN4" (layer "F.Cu") (at 10 10) '
            '(property "Reference" "%s" (at 0 0) (layer "F.SilkS")) '
            '(pad "MP1" smd rect (at 9 0) (size 1 1) (layers "F.Cu")) %s))'
            % (reference, pads)).encode('utf-8')


class _Files(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, payload):
        path = self.tmp / name
        path.write_bytes(payload)
        return path

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = interface_pins.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()


class PinTableTest(_Files):

    def test_a_board_gives_every_numbered_pad_and_leaves_out_unconnected_others(self):
        payload = board(['A', 'B', None, 'D'])
        table = interface_pins.pin_table(self.write('a.brd', payload), 'J1')
        self.assertEqual(table['pins'], {1: 'A', 2: 'B', 3: None, 4: 'D'})
        self.assertEqual(table['excluded_pads'], ['MP1'])
        self.assertEqual((table['format'], table['source'], table['package']),
                         ('native', 'board', 'CONN4'))
        self.assertEqual(table['sha256'], hashlib.sha256(payload).hexdigest())

    def test_a_kicad_board_gives_the_same_table(self):
        table = interface_pins.pin_table(
            self.write('a.kicad_pcb', kicad_board(['A', 'B', None, 'D'])), 'J1')
        self.assertEqual(table['pins'], {1: 'A', 2: 'B', 3: None, 4: 'D'})
        self.assertEqual((table['format'], table['excluded_pads']), ('kicad', ['MP1']))

    def test_a_schematic_gives_the_table_through_the_device_pads(self):
        # the fixture's device maps pin 1 -> pad 1, pin 2 -> pad 2
        payload = fixture.schematic(parts=[('R1', '1k')], nets={'A': [('R1', '2')]})
        table = interface_pins.pin_table(self.write('s.sch', payload), 'R1')
        self.assertEqual((table['source'], table['pins']), ('schematic', {1: None, 2: 'A'}))

    def test_an_archive_prefers_the_board_and_reads_the_schematic_when_told(self):
        archive = fixture.archive(
            fixture.schematic(parts=[('J1', 'x')], nets={'S': [('J1', '1')]}),
            board(['A', 'B', 'C', 'D']))
        path = self.write('a.f3z', archive)
        self.assertEqual(interface_pins.pin_table(path, 'J1')['pin_count'], 4)
        self.assertEqual(interface_pins.pin_table(path, 'J1', 'schematic')['pins'],
                         {1: 'S', 2: None})

    def test_what_would_need_a_guess_is_refused(self):
        shield = fixture.connector().replace('name="MP1"', 'name="SH"')
        tied = fixture.board(elements=[('J1', 'CONN4', 0, 0, 'R0')], packages=shield,
                             signals={'GND': [('J1', 'SH')], 'A': [('J1', '1')]})
        path = self.write('shield.brd', tied)
        with self.assertRaisesRegex(interface_pins.InterfaceError, 'ignore-pad'):
            interface_pins.pin_table(path, 'J1')
        table = interface_pins.pin_table(path, 'J1', ignore=['SH'])
        self.assertEqual(table['ignored_pads'], [{'pad': 'SH', 'net': 'GND'}])

        gap = fixture.connector().replace('name="3"', 'name="5"')
        with self.assertRaisesRegex(interface_pins.InterfaceError, 'not 1..N'):
            interface_pins.pin_table(self.write('gap.brd', board(['A'], packages=gap)), 'J1')
        with self.assertRaises(ValueError):
            interface_pins.pin_table(self.write('a.brd', board(['A'])), 'J9')
        with self.assertRaises(ValueError):
            interface_pins.pin_table(self.write('k.kicad_pcb', kicad_board(['A'])), 'J9')


class CompareTest(_Files):

    def tables(self, nets_a, nets_b):
        return (interface_pins.pin_table(self.write('a.brd', board(nets_a)), 'J1'),
                interface_pins.pin_table(self.write('b.brd', board(nets_b, 'J2')), 'J2'))

    def test_a_straight_match(self):
        report = interface_pins.compare(*self.tables(list('ABCD'), list('ABCD')))
        self.assertEqual((report['rules']['straight']['agree'],
                          report['rules']['reversed']['agree']), (4, 0))
        self.assertEqual((report['best_rule'], report['all_agree_under']),
                         ('straight', ['straight']))

    def test_a_reversed_match(self):
        report = interface_pins.compare(*self.tables(list('ABCD'), list('DCBA')))
        self.assertEqual(report['best_rule'], 'reversed')
        first = report['rules']['reversed']['pins'][0]
        self.assertEqual((first['pin_a'], first['pin_b'], first['net_a'], first['net_b']),
                         (1, 4, 'A', 'A'))

    def test_a_stated_prefix_is_stripped_and_the_raw_names_stay(self):
        tables = self.tables(['CH1_A', 'CH1_B', 'GND', 'CH1_D'], ['A', 'B', 'GND', 'D'])
        without = interface_pins.compare(*tables)
        self.assertEqual(without['rules']['straight']['agree'], 1)
        report = interface_pins.compare(*tables, strip_a=['CH1_'])
        self.assertEqual(report['rules']['straight']['agree'], 4)
        row = report['rules']['straight']['pins'][0]
        self.assertEqual((row['net_a'], row['normalised_a'], row['net_b']),
                         ('CH1_A', 'A', 'A'))
        self.assertEqual(report['normalisation']['strip_prefix_a'], ['CH1_'])

    def test_a_swapped_pair_disagrees_and_is_listed(self):
        report = interface_pins.compare(*self.tables(list('ABCD'), list('BACD')))
        straight = report['rules']['straight']
        self.assertEqual((straight['agree'], straight['disagreeing_pins']), (2, [1, 2]))
        self.assertEqual(report['all_agree_under'], [])

    def test_empty_pins_agree_and_are_marked(self):
        report = interface_pins.compare(*self.tables(['A', None, None, 'D'],
                                                     ['A', None, None, 'D']))
        straight = report['rules']['straight']
        self.assertEqual((straight['agree'], straight['agree_connected']), (4, 2))

    def test_a_tie_names_both_rules_and_picks_neither(self):
        report = interface_pins.compare(*self.tables(list('ABBA'), list('ABBA')))
        self.assertIsNone(report['best_rule'])
        self.assertEqual(report['best_rules_tied'], ['straight', 'reversed'])

    def test_unequal_pin_counts_are_refused(self):
        short = fixture.connector().replace('<smd name="4" x="1.5" y="2" dx="0.6" dy="1.2" '
                                            'layer="1"/>\n', '')
        table_b = interface_pins.pin_table(
            self.write('b.brd', board(list('ABC'), packages=short)), 'J1')
        table_a = interface_pins.pin_table(self.write('a.brd', board(list('ABCD'))), 'J1')
        with self.assertRaisesRegex(interface_pins.InterfaceError, 'no mapping rule'):
            interface_pins.compare(table_a, table_b)


class CommandTest(_Files):

    def test_exit_0_with_both_hashes_when_a_rule_agrees_everywhere(self):
        one, two = board(list('ABCD')), kicad_board(list('DCBA'), 'J7')
        a, b = self.write('a.brd', one), self.write('b.kicad_pcb', two)
        code, out, _ = self.run_main(a, 'J1', b, 'J7')
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((report['a']['sha256'], report['b']['sha256']),
                         (hashlib.sha256(one).hexdigest(), hashlib.sha256(two).hexdigest()))
        self.assertEqual(report['best_rule'], 'reversed')
        self.assertEqual(report['a']['pins'], {'1': 'A', '2': 'B', '3': 'C', '4': 'D'})

    def test_exit_5_when_the_requested_rule_does_not_agree(self):
        a = self.write('a.brd', board(list('ABCD')))
        b = self.write('b.brd', board(list('DCBA')))
        self.assertEqual(self.run_main(a, 'J1', b, 'J1', '--rule', 'straight')[0], 5)
        self.assertEqual(self.run_main(a, 'J1', b, 'J1', '--rule', 'reversed')[0], 0)

    def test_the_prefix_option_reaches_the_comparison(self):
        a = self.write('a.brd', board(['X_A', 'X_B', 'X_C', 'X_D']))
        b = self.write('b.brd', board(['Y_A', 'Y_B', 'Y_C', 'Y_D']))
        self.assertEqual(self.run_main(a, 'J1', b, 'J1')[0], 5)
        code, out, _ = self.run_main(a, 'J1', b, 'J1', '--strip-prefix-a', 'X_',
                                     '--strip-prefix-b', 'Y_')
        self.assertEqual((code, json.loads(out)['best_rule']), (0, 'straight'))

    def test_exit_2_for_bad_input_and_inputs_are_never_written(self):
        payload = board(list('ABCD'))
        a = self.write('a.brd', payload)
        code, out, err = self.run_main(a, 'J1', self.write('x.bin', b'\x00junk'), 'J1')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('interface_pins:', err)
        self.assertEqual(self.run_main(a, 'J1', a, 'NOPE')[0], 2)
        code, _, err = self.run_main(a, 'J1', a, 'J1', '--out', a)
        self.assertEqual(code, 2)
        self.assertIn('never written', err)
        self.assertEqual(a.read_bytes(), payload)


if __name__ == '__main__':
    unittest.main()
