"""Contract tests for the board-view geometry producer (``review/boarddata.py``).

The DATA blob is what the findings display assets consume; the contract is:
board-origin millimetres (outline min corner at (0,0)), y-down, components carry
bounds/corners in true rotated-pad geometry, and every referenced SVG string
is built from the same shifted coordinates.
"""
import unittest

from kicad_fusion.ir import sexpr
from kicad_fusion.review import boarddata

BOARD = '''(kicad_pcb (version 20241229) (generator test)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "SIG_A") (net 2 "GND")
  (gr_line (start 10 20) (end 90 20) (layer "Edge.Cuts") (stroke (width 0.15) (type solid)))
  (gr_line (start 90 20) (end 90 70) (layer "Edge.Cuts") (stroke (width 0.15) (type solid)))
  (gr_line (start 90 70) (end 10 70) (layer "Edge.Cuts") (stroke (width 0.15) (type solid)))
  (gr_line (start 10 70) (end 10 20) (layer "Edge.Cuts") (stroke (width 0.15) (type solid)))
  (footprint "lib:SOIC-8" (layer "F.Cu") (at 30 40 90)
    (property "Reference" "U9" (at 0 0) (layer "F.SilkS"))
  (property "Value" "DRV" (at 0 0) (layer "F.Fab"))
    (attr smd)
    (fp_text user "*" (at 0 0) (layer "F.SilkS"))
    (fp_line (start 2 0) (end 4 0) (layer "F.SilkS") (stroke (width 0.15) (type solid)))
    (fp_poly (pts (xy -2 -1) (xy 2 -1) (xy 2 1) (xy -2 1)) (layer "F.Fab") (stroke (width 0.05) (type solid)))
    (pad "1" smd rect (at 0 1.27 0) (size 0.6 1.5) (layers "F.Cu" "F.Paste" "F.Mask") (net 1 "SIG_A"))
    (pad "2" smd rect (at 0 -1.27 0) (size 0.6 1.5) (layers "F.Cu" "F.Paste" "F.Mask") (net 1 "SIG_A"))
    (pad "3" thru_hole circle (at 0 3.0 0) (size 1.0 1.0) (drill 0.5) (layers "*.Cu" "*.Mask") (net 2 "GND")))
  (footprint "lib:C_0603" (layer "B.Cu") (at 60 50 0)
    (property "Reference" "C4" (at 0 0) (layer "B.SilkS"))
    (property "Value" "100nF" (at 0 0) (layer "B.Fab"))
    (pad "1" smd rect (at -0.8 0 0) (size 1.0 1.0) (layers "B.Cu" "B.Paste" "B.Mask") (net 2 "GND"))
    (pad "2" smd rect (at 0.8 0 0) (size 1.0 1.0) (layers "B.Cu" "B.Paste" "B.Mask") (net 2 "GND")))
  (footprint "lib:SOD123" (layer "F.Cu") (at 70 40 0)
    (property "Reference" "D5" (at 0 2) (layer "F.SilkS"))
    (attr smd)
    (fp_line (start -1.4 -0.6) (end 1.4 -0.6) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (fp_line (start 1.4 -0.6) (end 1.4 0.6) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (fp_line (start 1.4 0.6) (end -1.4 0.6) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (fp_line (start -1.4 0.6) (end -1.4 -0.6) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (fp_line (start 2 2) (end 4 2) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (pad "1" smd rect (at -0.9 0 0) (size 0.8 1.0) (layers "F.Cu" "F.Mask") (net 1 "SIG_A"))
    (pad "2" smd rect (at 0.9 0 0) (size 0.8 1.0) (layers "F.Cu" "F.Mask") (net 1 "SIG_A")))
  (footprint "lib:CP_RADIAL_EXAMPLE" (layer "F.Cu") (at 75 55 0)
    (property "Reference" "C7" (at 0 0) (layer "F.SilkS"))
    (attr tht)
    (fp_circle (center 0 0) (end 4 0) (layer "F.Fab") (stroke (width 0.1) (type solid)))
    (fp_circle (center 2 1) (end 2.3 1) (layer "F.Fab") (stroke (width 0.05) (type solid)))
    (fp_line (start -4.2 0) (end -3.8 0) (layer "F.SilkS") (stroke (width 0.1) (type solid)))
    (pad "1" thru_hole circle (at -3.25 0 0) (size 1.3 1.3) (drill 0.8) (layers "*.Cu" "*.Mask") (net 2 "GND"))
    (pad "2" thru_hole circle (at 3.25 0 0) (size 1.3 1.3) (drill 0.8) (layers "*.Cu" "*.Mask") (net 1 "SIG_A")))
  (footprint "lib:R_0603" (layer "F.Cu") (at 50 60 0)
    (property "Reference" "R7" (at 0 2) (layer "F.SilkS"))
    (property "MPN" "RC0603FR-0747RL" (at 0 0) (layer "F.Fab"))
    (attr smd (dnp yes))
    (fp_line (start -1 -0.6) (end 1 -0.6) (layer "F.SilkS") (stroke (width 0.15) (type solid)))
    (pad "1" smd roundrect (at -0.75 0 0) (size 0.9 0.9) (roundrect_rratio 0.25) (layers "F.Cu" "F.Mask") (net 1 "SIG_A"))
    (pad "2" thru_hole oval (at 0.75 0 30) (size 2 1.4) (drill oval 1.2 0.8) (layers "*.Cu" "*.Mask") (net 2 "GND")))
  (segment (start 30 45.3) (end 60 49.2) (width 0.2) (layer "F.Cu") (net 1))
  (via (at 70 60) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))
  (zone (net 2) (net_name "GND") (layer "F.Cu")
    (polygon (pts (xy 12 22) (xy 88 22) (xy 88 68) (xy 12 68)))))'''


class BoardDataTests(unittest.TestCase):
    def setUp(self):
        self.data = boarddata.board_view_blob(sexpr.parse(BOARD))

    def test_keepouts_are_not_pours_and_keep_their_rules(self):
        tree=sexpr.parse(BOARD)
        zone=sexpr.parse('(zone (layers "F.Cu" "B.Cu") (keepout (vias not_allowed) (copperpour allowed)) (polygon (pts (xy 12 22) (xy 14 22) (xy 14 24))))')
        tree.append(zone)
        before=sexpr.dumps(tree)
        data=boarddata.board_view_blob(tree)
        self.assertEqual([p['net'] for p in data['pours']], ['GND'])
        self.assertEqual(data['pour_order'], ['GND'])
        self.assertEqual(len(data['keepouts']), 1)
        area=data['keepouts'][0]
        self.assertEqual(area['layers'], ['F.Cu','B.Cu'])
        self.assertEqual(area['restrictions'], {'vias':'not_allowed','copperpour':'allowed'})
        self.assertIn('M2.000 2.000',area['svg'])
        self.assertIn('fill="none"',area['svg'])
        self.assertEqual(sexpr.dumps(tree),before)

    def test_footprint_keepout_uses_placed_coordinates_and_all_copper_layers(self):
        # KiCad writes a footprint's zone outline in BOARD coordinates, already placed (measured
        # on imported boards: the outline is centred on the footprint's own position); the page
        # draws it there and does not move it by the footprint's position again
        tree=sexpr.parse(BOARD)
        fp=sexpr.children(tree,'footprint')[0]
        fp.append(sexpr.parse('(zone (layers "*.Cu") (keepout (tracks not_allowed)) (polygon (pts (xy 30 39) (xy 31 39) (xy 31 40))))'))
        area=boarddata.board_view_blob(tree)['keepouts'][0]
        self.assertEqual(area['reference'],'U9')
        self.assertEqual(area['layers'],['F.Cu','B.Cu'])
        self.assertIn('M20.000 19.000',area['svg'])

    def test_dimensions_are_board_origin(self):
        self.assertEqual(self.data['width'], 80)
        self.assertEqual(self.data['height'], 50)
        self.assertEqual(self.data['fit_view'], [-3, -3, 86, 56])
        self.assertIn('M0.000 0.000L80.000 0.000', self.data['outline'])

    def test_components_shifted_and_rotated_pads(self):
        u9 = next(c for c in self.data['components'] if c['reference'] == 'U9')
        self.assertEqual(u9['side'], 'top')
        self.assertEqual(u9['package'], 'SOIC-8')
        # KiCad rotation law (trigo.cpp @10.0.6): local (0, d) under a 90-deg
        # footprint lands at board (30+d, 40). Pad 2's stored angle 0 is
        # board-absolute (native oracle in test_review_pad_visibility), so
        # its x-extent stays 0.6: 30 - 1.27 - 0.3 - outline x0=10 -> 18.43.
        xs = [c[0] for c in u9['corners']]
        self.assertAlmostEqual(min(xs), 18.43, places=3)
        c4 = next(c for c in self.data['components'] if c['reference'] == 'C4')
        self.assertEqual(c4['side'], 'bottom')
        self.assertEqual(c4['bounds'][1], 50 - 0.5 - 20)

    def test_holes_face_grouped(self):
        """THT drills punch through BOTH faces (the physical board does;
        SMD pads carry no drill)."""
        self.assertIn('data-layer="holes"', self.data['faces']['top'])
        # pad 3 is thru_hole: its 0.5 mm drill shows on top AND bottom.
        self.assertIn('r="0.250"', self.data['faces']['top'])
        self.assertIn('r="0.250"', self.data['faces']['bottom'])

    def test_routes_grouped_by_layer_and_width(self):
        f = next(r for r in self.data['routes'] if r['layer'] == 'F.Cu')
        self.assertIn('stroke-width="0.200"', f['svg'])
        self.assertIn('M20.000 25.300L50.000 29.200', f['svg'])
        self.assertIn('r="0.300"', f['svg'])  # the B.Cu/F.Cu via appears on F.Cu

    def test_pour_polygon_shifted_and_colored(self):
        self.assertEqual(len(self.data['pours']), 1)
        pour = self.data['pours'][0]
        self.assertEqual(pour['net'], 'GND')
        self.assertEqual(pour['layer'], 'F.Cu')
        self.assertIn('M2.000 2.000L78.000 2.000L78.000 48.000L2.000 48.000Z', pour['svg'])
        # a pour is drawn in its copper layer's colour, like the tracks on that layer
        self.assertEqual(pour['color'], boarddata.LAYER_COLORS['F.Cu'])
        self.assertEqual(self.data['pour_order'], ['GND'])

    def test_empty_board_refused(self):
        with self.assertRaisesRegex(ValueError, 'neither'):
            boarddata.board_view_blob(sexpr.parse('(kicad_pcb (version 20241229))'))

    def test_silk_group_carries_graphics_and_text(self):
        top = self.data['faces']['top']
        self.assertIn('data-layer="silk"', top)
        self.assertNotIn('<g data-layer="silk" class="silk"></g>', top)
        self.assertIn('silktext', top)
        self.assertIn('>U9</text>', top)
        self.assertIn('M39.000 39.400L41.000 39.400', top)  # R7's fp_line, shifted
        # U9 is rotated 90 deg: its silk line (2,0)-(4,0) follows the KiCad
        # rotation law -> board (30,38)-(30,36), shifted (-10,-20):
        self.assertIn('M20.000 18.000L20.000 16.000', top)

    def test_component_metadata_enriched(self):
        r7 = next(c for c in self.data['components'] if c['reference'] == 'R7')
        self.assertEqual(r7['type'], 'SMD')
        self.assertEqual(r7['mpn'], 'RC0603FR-0747RL')
        self.assertEqual(r7['population'], 'DNP')
        u9 = next(c for c in self.data['components'] if c['reference'] == 'U9')
        self.assertEqual(u9['type'], 'SMD')

    def test_true_mask_apertures_separate_from_lands(self):
        top = self.data['faces']['top']
        mask = top.split('data-layer="mask"')[1].split('</g>')[0]
        self.assertIn('<rect', mask)
        # R7's roundrect pad aperture: a rect with its true corner radius
        # (padstack.cpp @10.0.6: radius = min*size*ratio -> 0.9*0.25 = 0.225)
        self.assertIn('rx="0.225"', mask)
        # R7's oval drill: its slot is a black stadium (rect + rx) on both faces
        self.assertIn('rx="0.400"', top)
        self.assertIn('fill:#000', top)
        self.assertIn('fill:#000', self.data['faces']['bottom'])

    def test_via_drill_punched_and_via_pad_visible(self):
        # via at (70,60): shifted to (60, 40); drill 0.3 -> r 0.15 hole
        for face in ('top', 'bottom'):
            self.assertIn('<circle cx="60.000" cy="40.000" r="0.150"/>', self.data['faces'][face])
        f = next(r for r in self.data['routes'] if r['layer'] == 'F.Cu')
        self.assertIn('r="0.300"', f['svg'])  # annulus copper remains

    def test_open_outline_refused(self):
        open_board = BOARD.replace(
            '(gr_line (start 10 70) (end 10 20) (layer "Edge.Cuts") (stroke (width 0.15) (type solid)))', '')
        with self.assertRaisesRegex(ValueError, 'does not close'):
            boarddata.board_view_blob(sexpr.parse(open_board))

    def test_bodies_from_fab_proxies_and_pin_marker_rule(self):
        """Sibling-parity bodies: closed Fab outlines (poly, chained line
        loops, circles >= 0.785 mm2) are bodies; a silk proxy only for the
        packages the project's policy names; pin markers under the area bound never
        read as bodies; CrtYd is an assembly zone, never a body."""
        # the silk fallback is the project's statement (review policy), never assumed
        plain = boarddata.board_view_blob(sexpr.parse(BOARD))
        self.assertEqual(next(c for c in plain['components'] if c['reference'] == 'D5')['body'], [])
        d = boarddata.board_view_blob(sexpr.parse(BOARD), body_layer_fallback={'SOD123': 'silk'})
        with self.assertRaisesRegex(ValueError, 'silk" or "document'):
            boarddata.board_view_blob(sexpr.parse(BOARD), body_layer_fallback={'SOD123': 'paint'})
        u9 = next(c for c in d['components'] if c['reference'] == 'U9')
        # U9 at (30,40) rot 90: fab poly local y-> -x under the KiCad law ->
        # board (29,42),(29,38),(31,38),(31,42), shifted by (10,20)
        self.assertEqual([[tuple(round(v, 3) for v in p) for p in poly]
                          for poly in u9['body']],
                         [[(19.0, 22.0), (19.0, 18.0), (21.0, 18.0), (21.0, 22.0), (19.0, 22.0)]])
        d5 = next(c for c in d['components'] if c['reference'] == 'D5')
        self.assertEqual(len(d5['body']), 1)          # silk proxy: closed loop only
        self.assertAlmostEqual(min(p[0] for p in d5['body'][0]), 58.6)
        c7 = next(c for c in d['components'] if c['reference'] == 'C7')
        self.assertEqual(len(c7['body']), 1)         # marker circle r=0.3 excluded
        n = len(c7['body'][0]) - 1                   # circle chain length
        self.assertTrue(n >= 16)
        import re
        for ref in ('C7', 'D5'):
            top = d['faces']['top']
            hit = top.split('data-ref="%s"' % ref)[1].split('</g>')[0]
            self.assertIn('<polygon', hit)            # body-shaped hits, no bbox rect

    def test_blob_declares_schema_version(self):
        """release_review.html unhides #board-view only when
        DATA.schema_version === 1 -- its absence silently hides the 2D board."""
        self.assertEqual(self.data['schema_version'], 1)

    def test_selection_keeps_native_body_and_uses_projection_only_for_missing_bodies(self):
        projection=[[(55,46),(65,46),(65,55),(55,55)]]
        data=boarddata.board_view_blob(sexpr.parse(BOARD),body_projections={'C4':projection,'U9':[[(1000,1000),(1001,1000),(1001,1001)]]})
        old={c['reference']:c for c in self.data['components']};parts={c['reference']:c for c in data['components']}
        self.assertEqual(parts['U9']['selection_source'],'footprint_body')
        self.assertEqual(parts['U9']['selection_outline'],old['U9']['body'])
        c=parts['C4'];self.assertEqual(c['selection_source'],'step_body_projection')
        self.assertEqual(c['selection_bounds'],[45,26,55,35])
        self.assertEqual(c['bounds'],old['C4']['bounds'],'native pad bounds remain separate')
        self.assertEqual(c['lands'],old['C4']['lands']);self.assertEqual(c['body'],[])
        self.assertIn(c['selection_svg'],data['faces']['bottom'])
        self.assertNotIn('data-ref="C4"',data['faces']['top'])
        self.assertEqual(data['verification']['selection_sources']['step_body_projection'],1)

    def test_missing_body_fallback_is_explicit_and_invalid_projection_refuses(self):
        c=next(c for c in self.data['components'] if c['reference']=='C4')
        self.assertEqual(c['selection_source'],'pad_bounds');self.assertEqual(c['selection_bounds'],c['bounds'])
        self.assertIn('<rect',c['selection_svg'])
        with self.assertRaisesRegex(ValueError,'Invalid component selection'):
            boarddata.board_view_blob(sexpr.parse(BOARD),body_projections={'C4':[[(0,0),(1,0),(float('nan'),1)]]})

    def test_mask_growth_keeps_roundness(self):
        """A fully-round pad's grown mask aperture is a circle: the offset of a
        fully-round roundrect (rx = w/2) by margin m is a circle of radius
        w/2 + m -- the BGA defect the reviewer caught (circles drawn as
        rounded squares)."""
        import copy
        from kicad_fusion.ir import sexpr
        board = BOARD.replace(
            '(roundrect_rratio 0.25) (layers "F.Cu" "F.Mask") (net 1 "SIG_A"))',
            '(roundrect_rratio 0.5) (layers "F.Cu" "F.Mask")'
            ' (solder_mask_margin 0.05) (net 1 "SIG_A"))')
        data = boarddata.board_view_blob(sexpr.parse(board))
        top = data['faces']['top']
        mask = top.split('data-layer="mask"')[1].split('</g>')[0]
        mask_rect = mask.split('<mask', 1)[1] if '<mask' in mask else mask
        # R7 pad 1: 0.9 fully-round, margin 0.05 -> circle r = 0.5
        self.assertIn('r="0.500"', mask)
        self.assertIn('<circle', mask)

    def test_verification_record_discloses_sources(self):
        v = self.data['verification']
        self.assertEqual(v['substrate']['loops'], 1)
        self.assertEqual(v['counts']['pads'], 11)
        self.assertEqual(v['counts']['via_holes'], 1)
        self.assertEqual(v['counts']['slot_holes'], 1)
        self.assertIn('monospace', v['silk']['source'])

    def test_hits_carry_references_for_overlays(self):
        self.assertIn('data-ref="U9"', self.data['faces']['top'])
        self.assertIn('data-ref="C4"', self.data['faces']['bottom'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
