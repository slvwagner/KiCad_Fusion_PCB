"""The pour rebuild: source ``<polygonpour>`` -> zone with the signal's net."""
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.emit import pours

EAGLE = """<eagle><drawing><board>
<layers><layer number="1"/><layer number="16"/></layers>
<signals>
<signal name="GND"><polygonpour layer="1" thermalwidth="0.1524" width="0.24" hatchspacing="1.27">
<polygonoutlineobjects>
<vertex x="-4" y="-3"/><vertex x="-4" y="51"/><vertex x="138" y="51"/><vertex x="138" y="-3"/>
</polygonoutlineobjects>
<polygonfilldetails><polygonshape layer="1"><polygonoutlineobjects>
<vertex x="72.86" y="1.09"/><vertex x="72.88" y="1.11"/>
</polygonoutlineobjects></polygonshape></polygonfilldetails>
</polygonpour></signal>
<signal name="M1"><polygonpour layer="16" width="0.3" thermalwidth="0.4">
<polygonoutlineobjects><vertex x="0" y="0"/><vertex x="0" y="10"/><vertex x="10" y="10"/></polygonoutlineobjects>
</polygonpour></signal>
</signals>
</board></drawing></eagle>"""

BOARD = '(kicad_pcb (version 20241229) (net 1 "GND") (net 2 "+3V3"))'


class ReadPoursTest(unittest.TestCase):
    def test_signal_net_layer_and_outline(self):
        with tempfile.TemporaryDirectory() as tmp:
            brd = Path(tmp) / 'b.brd'
            brd.write_text(EAGLE, encoding='utf-8')
            pours_found = pours.read_pours(brd)
        self.assertEqual([p['net'] for p in pours_found], ['GND', 'M1'])
        self.assertEqual([p['kicad_layer'] for p in pours_found],
                         ['F.Cu', 'B.Cu'])
        # y is negated into the KiCad frame (the importer flips all
        # other geometry the same way)
        self.assertEqual(pours_found[0]['pts'][:2],
                         [['-4.0', '3.0'], ['-4.0', '-51.0']])
        # width 0.24, thermalwidth 0.1524: KiCad's minimum width is capped at the spoke width,
        # or KiCad drops the thermal spokes Fusion draws (pours.zone_min_width)
        self.assertEqual(pours_found[0]['min_thickness'], '0.1524')
        # the fill-details ring (2 computed vertices) is never the outline
        self.assertEqual(len(pours_found[0]['pts']), 4)

    def test_non_copper_layer_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            brd = Path(tmp) / 'b.brd'
            brd.write_text(EAGLE.replace('layer="1"',
                                         'layer="21"', 1), encoding='utf-8')
            with self.assertRaises(pours.PourError):
                pours.read_pours(brd)


class RebuildTest(unittest.TestCase):
    def test_zone_lands_with_net_and_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            brd = tmp / 'b.brd'
            brd.write_text(EAGLE, encoding='utf-8')
            pcb = tmp / 'b.kicad_pcb'
            pcb.write_text(BOARD, encoding='utf-8')
            report = pours.rebuild(brd, pcb)
            out = pcb.read_text(encoding='utf-8')
        self.assertEqual(len(report['pours']), 2)
        self.assertIn('(net "GND")', out)
        self.assertIn('(net "M1")', out)
        self.assertIn('(layers "F.Cu")', out)
        self.assertIn('(layers "B.Cu")', out)
        self.assertIn('(min_thickness 0.1524)', out)   # capped at thermalwidth
        self.assertIn('(xy -4.0 3.0)', out)
        # the computed fill never becomes the zone outline
        self.assertNotIn('72.86', out)


if __name__ == '__main__':
    unittest.main()