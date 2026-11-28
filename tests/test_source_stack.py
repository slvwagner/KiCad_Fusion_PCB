"""A source design's layer stack is carried into the KiCad board layer for layer.

Owner's rule (2026-11-28): the Fusion layer stack must be preserved. Synthetic data only.
"""
import unittest

from kicad_fusion import board_thickness as bt

SOURCE = b'''<eagle><drawing><board><designrules>
<layerstackup name="Example">
 <layerdef type="Silk Screen" name="Top Silk"><material name="Ink"/></layerdef>
 <layerdef type="Solder Mask" name="Top Mask"><material name="Mask" thickness="0.02mm" dielectric_constant="3.8"/></layerdef>
 <layerdef type="Surface Finish" name="Top Finish"><material type="ENIG" thickness="0.005mm"/></layerdef>
 <layerdef type="Signal" layer="1" name="Top"><material name="Cu" thickness="0.035mm"/></layerdef>
 <layerdef type="Prepreg" name="P1"><material name="PP" thickness="0.1mm" dielectric_constant_1g="4.2" dissipation_factor_1g="0.015"/></layerdef>
 <layerdef type="Signal" layer="2" name="Inner"><material name="Cu" thickness="0.0175mm"/></layerdef>
 <layerdef type="Core" name="C1"><material name="FR4" thickness="0.7mm"/></layerdef>
 <layerdef type="Signal" layer="16" name="Bottom"><material name="Cu" thickness="0.035mm"/></layerdef>
 <layerdef type="Surface Finish" name="Bottom Finish"><material type="ENIG" thickness="0.005mm"/></layerdef>
 <layerdef type="Solder Mask" name="Bottom Mask"><material name="Mask" thickness="0.02mm"/></layerdef>
</layerstackup></designrules></board></drawing></eagle>'''

BOARD = '''(kicad_pcb (version 20241229) (generator "example")
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user) (1 "F.Mask" user)
         (3 "B.Mask" user) (5 "F.SilkS" user))
 (setup (pad_to_mask_clearance 0)))'''


class SourceStack(unittest.TestCase):
    def test_every_layer_lands_on_the_board_and_the_thickness_follows(self):
        text, report = bt.with_source_stack(BOARD, SOURCE)
        declared = bt.read(text)
        self.assertTrue(declared['consistent'])
        self.assertEqual(declared['stackup']['by_kind_mm'], {'copper': 0.0875, 'dielectric': 0.8, 'solder_mask': 0.04})
        self.assertAlmostEqual(declared['general_mm'], 0.9275)
        names = [layer['name'] for layer in declared['stackup']['layers']]
        self.assertEqual(names, ['F.SilkS', 'F.Paste', 'F.Mask', 'F.Cu', 'dielectric 1', 'In1.Cu',
                                 'dielectric 2', 'B.Cu', 'B.Mask'])
        self.assertIn('(type "prepreg")', text)
        self.assertIn('(epsilon_r 4.2)', text)
        self.assertEqual(report['copper_finish'], 'ENIG')

    def test_a_copper_count_that_differs_is_refused(self):
        two_layer = BOARD.replace('(4 "In1.Cu" signal) ', '')
        with self.assertRaisesRegex(bt.BoardThicknessError, '3 copper layers, the board 2'):
            bt.with_source_stack(two_layer, SOURCE)

    def test_a_source_without_a_stack_table_is_refused(self):
        with self.assertRaises(bt.BoardThicknessError):
            bt.with_source_stack(BOARD, b'<eagle><drawing><board><designrules/></board></drawing></eagle>')


if __name__ == '__main__':
    unittest.main()
