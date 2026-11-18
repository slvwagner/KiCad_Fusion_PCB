"""Regression controls for import visibility, duplicate bores and excluded symbols."""
import copy
import tempfile
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
from kicad_fusion.emit import legacy_sch
from kicad_fusion.emit.repair_geometry import repair
from kicad_fusion.ir.sexpr import parse,children,child,dumps
from kicad_fusion.review.project_links import repair as repair_links


class SupplyVisibilityTest(unittest.TestCase):
    def test_supply_pin_stays_power_in_with_hidden_graphics_but_explicit_connection(self):
        converter=legacy_sch._converter()
        pin=ET.fromstring('<pin name="RAIL" x="0" y="0" direction="sup" visible="off" length="point"/>')
        lines=converter.pin_lines(pin,{}, {},(0,0),depth=1)
        self.assertIn('pin power_in',lines[0]);self.assertNotIn('hide',lines[0])
        self.assertTrue(any('(hide yes)' in line for line in lines[1:]))
        self.assertEqual(pin.get('visible'),'off')
        pin.set('direction','in');lines=converter.pin_lines(pin,{}, {},(0,0),depth=1)
        # Source visibility hides lettering, not the pin or its electrical role.
        self.assertNotIn('(hide yes)',lines[0])
        self.assertIn('pin input',lines[0])

    def test_explicit_board_exclusions_do_not_require_phantom_footprints(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'s.kicad_sch').write_text('(kicad_sch (uuid root) (symbol (uuid a)) (symbol (uuid supply)))')
            board=root/'b.kicad_pcb';board.write_text('(kicad_pcb (footprint "P" (at 0 0) (property "Reference" "J1")))')
            net=root/'n.xml';net.write_text('<export><components><comp ref="J1"><sheetpath tstamps="/"/><tstamps>a</tstamps></comp><comp ref="POWER"><property name="exclude_from_board"/><sheetpath tstamps="/"/><tstamps>supply</tstamps></comp></components></export>')
            self.assertTrue(repair_links(board,net,root,root/'new.kicad_pcb')['live_update_paths'])


class GeometryRepairTest(unittest.TestCase):
    def test_only_contained_npth_and_exact_edge_duplicates_are_removed(self):
        tree=parse('''(kicad_pcb (general (thickness 1.6))
          (gr_circle (center 10 10) (end 12 10) (layer "Edge.Cuts"))
          (gr_circle (center 10 10) (end 12 10) (layer "F.SilkS"))
          (footprint "P" (at 10 10) (property "Reference" "J1")
            (fp_circle (center 0 0) (end 2 0) (layer "Edge.Cuts"))
            (fp_circle (center 5 0) (end 5.7 0) (layer "Edge.Cuts"))
            (fp_circle (center 5 0) (end 7 0) (layer "Edge.Cuts"))
            (pad "" np_thru_hole circle (at 5 0) (size 3.5 3.5) (drill 3))))''')
        pads=copy.deepcopy(children(children(tree,'footprint')[0],'pad'))
        changes=repair(tree,dedupe_circles=True,remove_drill_overlays=True,thickness_mm=1.5)
        self.assertEqual(len(changes),3)
        self.assertEqual(children(children(tree,'footprint')[0],'pad'),pads)
        self.assertEqual(len(children(tree,'gr_circle')),1)
        self.assertEqual(len(children(children(tree,'footprint')[0],'fp_circle')),2)
        self.assertIn('F.SilkS',dumps(tree))
