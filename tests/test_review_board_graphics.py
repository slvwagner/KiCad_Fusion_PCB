"""The 2D board data draws what a footprint draws on copper, mask and outline layers.

Invented boards.  A fiducial without a pad is a copper circle and a mask
circle; a mounting hole without a drill is a circle on the outline layer.
Both were invisible in the 2D view before: only pads and drills were drawn.
"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review.boarddata import APERTURE_GOLD, board_view_blob

from tests import feature_boards as fb


def layer(face_svg, name):
    """The inner SVG of one display group of a face."""
    found = re.search(r'<g data-layer="%s"[^>]*>(.*?)</g>(?=<g data-layer=|<g class="hits")'
                      % re.escape(name), face_svg, re.S)
    return found.group(1) if found else None


def circles(svg):
    return [tuple(round(float(v), 3) for v in match)
            for match in re.findall(r'<circle[^>]*cx="([-0-9.]+)" cy="([-0-9.]+)" r="([-0-9.]+)"', svg)]


class BoardGraphicsCase(unittest.TestCase):

    def blob(self, *items, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'board.kicad_pcb'
        path.write_text(fb.board(*items, **options), encoding='utf-8')
        return board_view_blob(path)


class FiducialDrawingTests(BoardGraphicsCase):

    def setUp(self):
        self.data = self.blob(fb.part('R1', 20, 10, 'top'),
                              fb.fiducial_graphic('F1', 3, 3, 'top', copper=1.5, mask=4.0),
                              fb.fiducial_graphic('G1', 37, 17, 'bottom', copper=1.5, mask=4.0))

    def gold(self, face):
        copper = layer(self.data['faces'][face], 'mask')
        return [c for c in circles(''.join(re.findall(r'<circle[^>]*fill:%s[^>]*/>' % APERTURE_GOLD,
                                                        copper)))]

    def test_the_copper_dot_is_drawn_on_its_own_side_only_at_its_real_size(self):
        self.assertEqual(self.gold('top'), [(3.0, 3.0, 0.75)])
        self.assertEqual(self.gold('bottom'), [(37.0, 17.0, 0.75)])

    def test_it_is_in_the_copper_layer_group_so_the_existing_toggle_and_xray_apply(self):
        for face in ('top', 'bottom'):
            self.assertIn('fill:%s' % APERTURE_GOLD, layer(self.data['faces'][face], 'mask'))
            for other in ('holes', 'cutouts', 'bodies', 'silk'):
                self.assertNotIn('fill:%s' % APERTURE_GOLD, layer(self.data['faces'][face], other) or '')

    def test_the_mask_opening_is_drawn_in_the_mask_edge_layer_on_its_side(self):
        top = circles(layer(self.data['faces']['top'], 'mask-openings'))
        bottom = circles(layer(self.data['faces']['bottom'], 'mask-openings'))
        self.assertIn((3.0, 3.0, 2.0), top)
        self.assertNotIn((37.0, 17.0, 2.0), top)
        self.assertEqual(bottom, [(37.0, 17.0, 2.0)])
        # the pads of the part have their openings there too: the layer means what it says
        self.assertEqual(layer(self.data['faces']['top'], 'mask-openings').count('class="mo"'), 3)

    def test_selecting_a_fiducial_highlights_its_copper_not_a_made_up_square(self):
        by_ref = {c['reference']: c for c in self.data['components']}
        for reference, centre in (('F1', (3.0, 3.0)), ('G1', (37.0, 17.0))):
            part = by_ref[reference]
            self.assertEqual(part['selection_source'], 'graphic_bounds')
            self.assertEqual(circles(part['selection_svg']), [centre + (0.75,)])
            self.assertEqual([round(v, 3) for v in part['bounds']],
                             [centre[0] - 0.75, centre[1] - 0.75, centre[0] + 0.75, centre[1] + 0.75])
        self.assertEqual(by_ref['R1']['selection_source'], 'pad_bounds')
        self.assertEqual(self.data['verification']['selection_sources']['graphic_bounds'], 2)
        self.assertEqual(self.data['verification']['graphics']['copper_graphics'], 2)

    def test_the_click_target_of_each_side_is_its_own_fiducial(self):
        self.assertIn('data-ref="F1"', self.data['faces']['top'])
        self.assertNotIn('data-ref="G1"', self.data['faces']['top'])
        self.assertIn('data-ref="G1"', self.data['faces']['bottom'])

    def test_the_blob_is_json(self):
        json.dumps(self.data)


class OtherGraphicKindsTests(BoardGraphicsCase):

    def test_lines_arcs_rectangles_and_polygons_on_copper_are_drawn(self):
        body = ('(fp_line (start -1 0) (end 1 0) (stroke (width 0.3) (type solid)) (layer "F.Cu"))'
                '(fp_arc (start -1 1) (mid 0 2) (end 1 1) (stroke (width 0.2) (type solid)) (layer "F.Cu"))'
                '(fp_rect (start -1 -2) (end 1 -1) (stroke (width 0.1) (type solid)) (fill yes) (layer "F.Cu"))'
                '(fp_poly (pts (xy 2 0) (xy 3 0) (xy 3 1)) (stroke (width 0.1) (type solid)) (fill no) '
                '(layer "B.Cu"))')
        item = ('(footprint "ART" (layer "F.Cu") (at 10 10) (property "Reference" "A1" (at 0 0 0) '
                '(layer "F.SilkS")) (property "Value" "A" (at 0 0 0) (layer "F.Fab")) %s)' % body)
        data = self.blob(item)
        top, bottom = layer(data['faces']['top'], 'mask'), layer(data['faces']['bottom'], 'mask')
        self.assertEqual(top.count('<path'), 2)                     # the line and the arc
        self.assertIn('stroke-width:0.300', top)
        self.assertEqual((top.count('<polygon'), bottom.count('<polygon')), (1, 1))
        self.assertIn('fill:none', bottom)
        self.assertEqual(data['verification']['graphics']['copper_graphics'], 4)

    def test_a_rotated_footprint_places_its_graphic_by_the_engine_law(self):
        # a dot one millimetre to the right of a footprint turned by 90 degrees
        # lands one millimetre ABOVE it on the y-down board
        item = ('(footprint "DOT" (layer "F.Cu") (at 10 10 90) (property "Reference" "A1" (at 0 0 0) '
                '(layer "F.SilkS")) (property "Value" "A" (at 0 0 0) (layer "F.Fab")) '
                '(fp_circle (center 1 0) (end 1.25 0) (stroke (width 0.5) (type solid)) (fill yes) '
                '(layer "F.Cu")))')
        data = self.blob(item)
        self.assertEqual(circles(layer(data['faces']['top'], 'mask')), [(10.0, 9.0, 0.5)])


class CutoutTests(BoardGraphicsCase):

    def setUp(self):
        self.data = self.blob(fb.through_part('J1', 5, 5, drill=0.9),
                              fb.cutout_hole('H1', 20, 10, 1.6, name='HOLE'),
                              fb.board_circle(30, 10, 3.0), fb.via(35, 5, drill=0.3))

    def test_cutouts_have_a_layer_of_their_own_on_both_sides_and_are_not_drills(self):
        for face in ('top', 'bottom'):
            self.assertEqual(sorted(circles(layer(self.data['faces'][face], 'cutouts'))),
                             [(20.0, 10.0, 0.8), (30.0, 10.0, 1.5)])
            drilled = sorted(circles(layer(self.data['faces'][face], 'holes')))
            self.assertEqual(drilled, [(3.73, 5.0, 0.45), (6.27, 5.0, 0.45), (35.0, 5.0, 0.15)])
        self.assertIn('Cut-out in the outline, not a drill: 1.600 mm (H1)', self.data['faces']['top'])

    def test_the_counts_the_legend_shows_are_the_data_s(self):
        self.assertEqual(self.data['hole_counts'],
                         {'pad_drills': 2, 'slots': 0, 'vias': 1, 'outline_cutouts': 2})
        self.assertEqual([(c['reference'], c['diameter_mm']) for c in self.data['cutouts']],
                         [('H1', 1.6), (None, 3.0)])
        self.assertIn('no drill file', self.data['verification']['holes']['source'])

    def test_a_hole_footprint_is_selected_by_its_cutout(self):
        part = next(c for c in self.data['components'] if c['reference'] == 'H1')
        self.assertEqual((part['selection_source'], circles(part['selection_svg'])),
                         ('graphic_bounds', [(20.0, 10.0, 0.805)]))

    def test_a_board_without_cutouts_has_none_and_an_empty_group(self):
        data = self.blob(fb.part('R1', 20, 10))
        self.assertEqual((data['cutouts'], layer(data['faces']['top'], 'cutouts')), ([], ''))
        self.assertEqual(data['hole_counts']['outline_cutouts'], 0)


class ViewerContractTests(unittest.TestCase):
    """What the viewer and its styles must carry for the data above to show."""

    ASSETS = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review' / 'assets'

    def test_the_viewer_lists_the_cutout_layer_only_for_a_board_that_has_one(self):
        viewer = (self.ASSETS / 'board_viewer.js').read_text(encoding='utf-8')
        self.assertIn("cutouts: 'Outline cut-outs (not drills)'", viewer)
        self.assertIn("...(hasCutouts ? [['cutouts', true]] : [])", viewer)
        self.assertIn("holes: 'Drilled holes'", viewer)

    def test_the_legend_says_a_cutout_is_not_a_drill(self):
        controls = (self.ASSETS / 'display_controls.js').read_text(encoding='utf-8')
        self.assertIn('cut-out in the outline, not a drill', controls)
        self.assertIn('DATA.hole_counts', controls)

    def test_the_cutout_entry_and_the_epdp_pane_head_say_it_without_scrolling(self):
        viewer = (self.ASSETS / 'board_viewer.js').read_text(encoding='utf-8')
        self.assertIn("cutouts: 'Cut-out in the outline, not a drill: it is in no drill file'", viewer)
        self.assertIn('if (layerHints[id]) label.title = layerHints[id];', viewer)
        # the EPDP shell repeats the viewer's own legend sentence; it writes none of its own
        shell = (self.ASSETS / 'workbench.js').read_text(encoding='utf-8')
        self.assertIn('holeKey.textContent=holeLegend.textContent;', shell)
        self.assertNotIn('not a drill', shell)
        html = (self.ASSETS / 'workbench.html').read_text(encoding='utf-8')
        self.assertEqual(html.count('<span class="wb-hole-key" id="wb-hole-key" hidden></span>'), 1)

    def test_cutouts_and_mask_edges_are_styled_apart_from_drills(self):
        css = (self.ASSETS / 'board_view.css').read_text(encoding='utf-8')
        self.assertIn('#board .cutouts circle{', css)
        self.assertIn('stroke-dasharray', css.split('#board .cutouts circle{', 1)[1].split('}', 1)[0])
        self.assertIn('#board .mask-openings .mo{fill:none', css)


if __name__ == '__main__':
    unittest.main()
