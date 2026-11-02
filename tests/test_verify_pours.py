"""Pour preservation across an accept (task 3.2's gate clause).

Synthetic kicad_pcb fixtures drive every verdict: a kept pour, a lost one
(the measured incident class), a reshaped one, an added one, and a dropped
keepout.
"""
import unittest
from pathlib import Path
import tempfile

from kicad_fusion.verify import pours


def board(zone):
    return ('(kicad_pcb (version 20240108) (generator test)\n'
            '(footprint "T:R" (layer "F.Cu") (at 5 5)\n'
            '(pad "1" smd rect (at 0 0) (size 0.6 0.6) (layer "F.Cu") (net "SIG")))\n'
            + zone + ')\n')


GND_POUR = ('(zone (net 0) (net_name "GND") (layers "F.Cu")\n'
            ' (polygon (pts (xy 1 1) (xy 9 1) (xy 9 9) (xy 1 9))))')
RAIL_POUR = ('(zone (net 0) (net_name "+48V") (layers "F.Cu" "B.Cu")\n'
             ' (polygon (pts (xy 2 2) (xy 8 2) (xy 8 8) (xy 2 8))))')
GND_POUR_MOVED = GND_POUR.replace('9 1', '10 1')
KEEPOUT = ('(zone (net 0) (net_name "") (layers "F.Cu")\n'
           ' (keepout (tracks not_allowed) (vias not_allowed) (pads allowed))\n'
           ' (polygon (pts (xy 3 3) (xy 5 3) (xy 5 5) (xy 3 5))))')


def parse(zone):
    from kicad_fusion.ir.sexpr import parse
    return parse(board(zone))


class PourPreservationTests(unittest.TestCase):
    def test_identical_boards_preserve_every_pour(self):
        tree = parse(GND_POUR)
        report = pours.pours_preserved(tree, parse(GND_POUR))
        self.assertTrue(report['preserved'])
        self.assertEqual(report['kept'][0]['net'], 'GND')
        self.assertEqual(report['lost'], [])
        self.assertEqual(report['reshaped'], [])

    def test_a_lost_pour_is_named_and_refused(self):
        # before: the rail pour AND GND; after: GND alone -- the rail is
        # the measured loss class (a pour gone while the checks compared)
        report = pours.pours_preserved(
            parse(RAIL_POUR + '\n' + GND_POUR), parse(GND_POUR))
        self.assertFalse(report['preserved'])
        self.assertEqual([l['net'] for l in report['lost']], ['+48V'])
        self.assertEqual([k['net'] for k in report['kept']], ['GND'])
        self.assertEqual(report['reshaped'], [])

    def test_a_reshaped_pour_is_a_refusal(self):
        report = pours.pours_preserved(
            parse(GND_POUR), parse(GND_POUR_MOVED))
        self.assertFalse(report['preserved'])
        self.assertEqual([z['net'] for z in report['reshaped']], ['GND'])

    def test_added_pours_are_information_not_refusal(self):
        report = pours.pours_preserved(
            parse(GND_POUR), parse(GND_POUR + '\n' + RAIL_POUR))
        self.assertTrue(report['preserved'])
        self.assertEqual([a['net'] for a in report['added']], ['+48V'])

    def test_a_dropped_keepout_is_the_same_silent_loss(self):
        report = pours.pours_preserved(
            parse(KEEPOUT + '\n' + GND_POUR), parse(GND_POUR))
        self.assertFalse(report['preserved'])
        self.assertEqual([k['net'] for k in report['kept']], ['GND'])
        self.assertEqual(len(report['lost']), 1)

    def test_from_files_read_only_gate(self):
        tmp = Path(tempfile.mkdtemp(prefix='pours-'))
        try:
            (tmp / 'a.kicad_pcb').write_text(board(RAIL_POUR + '\n' + GND_POUR),
                                             encoding='utf-8')
            (tmp / 'b.kicad_pcb').write_text(board(GND_POUR), encoding='utf-8')
            report = pours.from_files(tmp / 'a.kicad_pcb', tmp / 'b.kicad_pcb')
            self.assertFalse(report['preserved'])
            self.assertEqual([l['net'] for l in report['lost']], ['+48V'])
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()