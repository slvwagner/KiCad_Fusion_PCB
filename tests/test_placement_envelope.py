"""Conservative packing includes rotated pads and drill envelopes; it is not routing."""
import unittest
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.review.placement_envelope import bounds, overlap


class PlacementEnvelopeTests(unittest.TestCase):
    def test_pad_rotation_and_larger_drill_are_occupied(self):
        fp=parse('(footprint "X" (pad "1" thru_hole rect (at 2 0 90) (size 4 1) (drill 1.8)))')
        b=bounds(fp,dict(x=10,y=20,angle=90))
        self.assertEqual([round(x,3) for x in b],[8.0,17.1,12.0,18.9])

    def test_courtyard_larger_than_pads_sets_envelope(self):
        fp=parse('(footprint "X" (fp_rect (start -3 -2) (end 3 2) (layer "F.CrtYd")) (pad "1" smd rect (at 0 0) (size 1 1)))')
        self.assertEqual(bounds(fp,dict(x=10,y=10)),[7.0,8.0,13.0,12.0])
        self.assertTrue(overlap([7,8,13,12],[12.9,11.9,14,13]))
        self.assertFalse(overlap([7,8,13,12],[13,8,15,12]))

    def test_missing_geometry_or_offset_drill_refuses(self):
        with self.assertRaisesRegex(ValueError,'lacks'):bounds(parse('(footprint "Empty")'),{})
        with self.assertRaisesRegex(ValueError,'Offset'):
            bounds(parse('(footprint "X" (pad "1" thru_hole rect (at 0 0) (size 1 1) (drill 1 (offset 0.2 0))))'),{})


if __name__=='__main__':unittest.main()
