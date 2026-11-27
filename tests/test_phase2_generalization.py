"""Regression tests for phase 2 of the generalization fixes (2026-11-27): no other project's
facts in publications, and no silent destructive conversion (IDs P1, P4, L3, L1, F1, F2/F3).
Synthetic data only."""
import inspect
import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from kicad_fusion.emit import dxf_outline, fusion_board, fusion_geometry, fusion_routing_return
from kicad_fusion.ir import sexpr
from kicad_fusion.review import board_delivery, schematic_revision


class PublicationNotes(unittest.TestCase):
    """P1: the tool writes only its own generic note; project items come from the recipe."""

    def test_no_project_items_are_built_into_the_publication(self):
        source = inspect.getsource(schematic_revision)
        for text in ('Excitation', 'sensor', 'Machine supply', 'Analog supply', 'bench_noise',
                     'FOR_COMPONENT', 'PACKAGE_EXCEPTION'):
            self.assertNotIn(text, source)

    def test_open_notes_and_not_verified_come_from_the_recipe(self):
        recipe = {'open_notes': [{'key': 'k1', 'title': 'T', 'description': 'D'}],
                  'engineering': {'not_verified': ['item A', 'item B']}}
        self.assertEqual(schematic_revision._open_notes(recipe), [('k1', 'T', 'D')])
        self.assertEqual(schematic_revision._not_verified(recipe), ['item A', 'item B'])
        self.assertEqual(schematic_revision._not_verified({'engineering': {'not_verified': 'as before'}}), [])
        self.assertEqual(schematic_revision._open_notes({}), [])

    def test_bad_or_reserved_notes_are_refused(self):
        for notes in ([{'key': 'k', 'title': 'T'}], [{'key': schematic_revision.PCB_IMPLEMENTATION, 'title': 'T', 'description': 'D'}], ['x']):
            with self.assertRaises(ValueError):
                schematic_revision._open_notes({'open_notes': notes})


class AssemblyClaim(unittest.TestCase):
    """P4: the delivery states only declared or measured facts."""

    def test_no_thickness_difference_is_claimed_without_a_measurement(self):
        for missing in ([], ['X1']):
            text = board_delivery.assembly_description(missing)
            self.assertNotIn('differ', text)
            self.assertIn('not verified', text)
        self.assertNotIn('solid model', board_delivery.assembly_description([]))
        self.assertIn('1 placed item(s) have no exact solid model (X1)', board_delivery.assembly_description(['X1']))


def entity(kind, layer='0', **codes):
    pairs = [('8', layer)] + [(k, str(v)) for k, v in codes.items()]
    return {'type': kind, 'codes': pairs}


BOARD = ('(kicad_pcb (version 20241229) (generator "example") '
         '(gr_rect (start 0 0) (end 10 10) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts")))')


class DxfOutline(unittest.TestCase):
    """L3: nothing is removed before the drawing is fully understood."""

    def test_an_unsupported_entity_refuses_and_leaves_the_board_alone(self):
        with self.assertRaisesRegex(ValueError, 'SPLINE x1'):
            dxf_outline.apply(BOARD, 4, [entity('SPLINE')])
        with self.assertRaisesRegex(ValueError, 'SPLINE'):
            dxf_outline.apply(BOARD, 4, [entity('LINE', **{'10': 0, '20': 0, '11': 1, '21': 0}), entity('SPLINE')])

    def test_a_drawing_without_outline_geometry_refuses(self):
        with self.assertRaisesRegex(ValueError, 'no outline geometry'):
            dxf_outline.apply(BOARD, 4, [entity('TEXT')])

    def test_annotation_is_skipped_and_counted_and_layers_filter(self):
        line = entity('LINE', layer='OUTLINE', **{'10': 0, '20': 0, '11': 1, '21': 0})
        text, report = dxf_outline.apply(BOARD, 4, [line, entity('TEXT', layer='NOTES'), entity('CIRCLE', layer='DIMS', **{'10': 5, '20': 5, '40': 1})],
                                         layers=['OUTLINE'])
        self.assertEqual(report['written'], {'line': 1})
        self.assertEqual(report['dxf_layers'], {'DIMS': 1, 'NOTES': 1, 'OUTLINE': 1})
        with self.assertRaisesRegex(ValueError, 'no entity on the DXF layer'):
            dxf_outline.apply(BOARD, 4, [line], layers=['MISSING'])


class Fills(unittest.TestCase):
    """L1: every KiCad fill form is read; a filled circle becomes a disc covering its stroke."""

    def write(self, text):
        parent = ET.Element('plain')
        fusion_geometry.graphic(parent, sexpr.parse(text), lambda p: p, '21')
        return parent

    def test_fill_yes_is_filled(self):
        circle = self.write('(fp_circle (center 0 0) (end 1 0) (stroke (width 0.2) (type solid)) (fill yes) (layer "F.Cu"))').find('circle')
        self.assertEqual((circle.get('width'), float(circle.get('radius'))), ('0', 1.1))
        rect = self.write('(fp_rect (start 0 0) (end 1 1) (stroke (width 0.1) (type solid)) (fill yes) (layer "F.Cu"))')
        self.assertIsNotNone(rect.find('polygon'))

    def test_unfilled_forms_and_unknown_tokens(self):
        circle = self.write('(fp_circle (center 0 0) (end 1 0) (stroke (width 0.2) (type solid)) (fill no) (layer "F.Cu"))').find('circle')
        self.assertEqual(float(circle.get('radius')), 1.0)
        with self.assertRaisesRegex(ValueError, 'Unknown KiCad fill'):
            self.write('(fp_circle (center 0 0) (end 1 0) (fill maybe) (layer "F.Cu"))')


def design(setup):
    rules = '<designrules><param name="layerSetup" value="%s"/></designrules>' % setup if setup else '<designrules/>'
    return ET.fromstring('<eagle><drawing><board>%s</board></drawing></eagle>' % rules)


class ViaExtents(unittest.TestCase):
    """F1/F2: the through extent is the stack's first-to-last layer in layerSetup numbering."""

    def test_the_export_takes_the_extent_from_the_template_stack(self):
        self.assertEqual(fusion_board.via_extent(design('(1*16)')), '1-16')
        self.assertEqual(fusion_board.via_extent(design('(1+2*63+64)')), '1-64')
        with self.assertRaisesRegex(ValueError, 'no layerSetup'):
            fusion_board.via_extent(design(None))

    def test_the_return_accepts_a_through_via_of_a_304_numbered_board(self):
        native = ('<eagle><drawing><board><plain/><designrules><param name="layerSetup" value="(1*64)"/></designrules>'
                  '<signals><signal name="N"><via x="1" y="1" extent="{}" drill="0.3" diameter="0.6"/></signal></signals>'
                  '</board></drawing></eagle>')
        kicad = ('(kicad_pcb (version 20241229) (generator "example") (footprint "x:y" (at 0 0) (property "Reference" "X1") '
                 '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "N"))))')
        layer_map = {'F.Cu': '1', 'B.Cu': '304'}       # the bottom layer is 304, its extent end 64
        with mock.patch.object(fusion_routing_return, 'frame', return_value=(0.0, 0.0)):
            through, _ = fusion_routing_return.transfer(ET.fromstring(native.format('1-64')), kicad, layer_map)
            blind, report = fusion_routing_return.transfer(ET.fromstring(native.format('1-2')), kicad, layer_map)
        self.assertEqual(len(sexpr.children(sexpr.parse(through), 'via')), 1)
        self.assertEqual(len(sexpr.children(sexpr.parse(blind), 'via')), 0)
        self.assertIn('via-extent 1-2', json.dumps(report))


if __name__ == '__main__':
    unittest.main()
