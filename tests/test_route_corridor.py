"""Routing must preserve net membership and see footprint-carried cutouts."""
import unittest
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.autoroute.maze import Profile
from kicad_fusion.review.route_corridor import copper_signature,project_model


class CorridorEvidenceTests(unittest.TestCase):
    def test_membership_change_is_detected_even_when_counts_match(self):
        text='''(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
          (net 1 "V") (net 2 "GND")
          (via (at 2 3) (size 0.8) (drill 0.35) (layers "F.Cu" "B.Cu") (net 1)))'''
        profile=Profile(.25,.2,.25,.2,.35,.8)
        before=copper_signature(parse(text),profile)
        after=copper_signature(parse(text.replace('(net 1)))','(net 2)))')),profile)
        self.assertEqual(sum(before.values()),sum(after.values()))
        self.assertNotEqual(before,after)

    def test_footprint_circle_is_an_outline_obstacle(self):
        tree=parse('''(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
          (footprint "mount" (at 10 20 0) (layer "F.Cu")
            (property "Reference" "H1")
            (fp_circle (center 0 0) (end 1 0) (layer "Edge.Cuts"))))''')
        model=project_model(tree,Profile(.25,.2,.25,.2,.35,.8),1.0)
        self.assertGreater(len(model.outline),4)
        self.assertTrue(all(8.99<=p[0]<=11.01 and 18.99<=p[1]<=21.01 for edge in model.outline for p in edge))
        self.assertGreaterEqual(model._outline_margin(),1.0)


if __name__=='__main__':unittest.main()
