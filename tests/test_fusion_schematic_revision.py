"""Native export connectivity distinguishes crossings from physical T connections."""
import unittest

from kicad_fusion.ir.sexpr import parse
from kicad_fusion.review.fusion_schematic_revision import connected_groups, transformed


class FusionSchematicRevisionTests(unittest.TestCase):
    def test_crossing_without_endpoint_remains_separate(self):
        tree=parse('(kicad_sch (wire (pts (xy 0 5) (xy 10 5))) '
                   '(wire (pts (xy 5 0) (xy 5 10))))')
        _,_,find=connected_groups(tree,{})
        self.assertNotEqual(find((0,5)),find((5,0)))

    def test_terminal_on_wire_and_t_join_share_net(self):
        tree=parse('(kicad_sch (wire (pts (xy 0 5) (xy 10 5))) '
                   '(wire (pts (xy 5 0) (xy 5 5))))')
        _,_,find=connected_groups(tree,{('U1','G','1'):((2,5),['1'])})
        self.assertEqual(find((2,5)),find((5,0)))

    def test_native_mirror_precedes_rotation(self):
        x,y=transformed(2,3,'MR90')
        self.assertAlmostEqual(x,-3)
        self.assertAlmostEqual(y,-2)


if __name__=='__main__': unittest.main()
