"""Adapted predecessor overlay regressions; provenance recorded."""
import copy
import unittest
import xml.etree.ElementTree as ET
from kicad_fusion.roundtrip.readback import compare_board, project_changes, semantic_board
from kicad_fusion.roundtrip.merge import plan, apply, verify_copper_projection
from kicad_fusion.roundtrip.overlays import board_overlay, project_overlay, PROJECTION_KINDS
from tests.test_roundtrip_readback import BOARD, NATIVE, POLICY


class SavedReturnTests(unittest.TestCase):
    def plan(self, old, new, native=NATIVE, extra=()):
        docs = {'brd': ET.fromstring(native), 'sch': ET.fromstring('<eagle><drawing><schematic><parts/></schematic></drawing></eagle>')}
        findings = compare_board(old, new, 'b') + list(extra)
        return docs, plan({'readback_id': 'test', 'findings': findings}, {'b': old.encode()}, {'b': new.encode()}, docs, {'board': 'b'}, POLICY)

    def test_zone_refill_retained_but_boundary_change_blocked(self):
        zone = '(zone (net "GND") (layer "F.Cu") (uuid "z1") (polygon (pts (xy 90 90) (xy 120 90) (xy 120 110))) (filled_polygon (layer "F.Cu") (pts (xy 91 91) (xy 119 91) (xy 119 109))))'
        old = BOARD[:-1] + zone + ')'
        new = old.replace('xy 119 109', 'xy 118 109')
        docs, p = self.plan(old, new)
        self.assertTrue(p['can_apply'])
        self.assertEqual(p['operations'][0]['kind'], 'projection_zone_fill')
        self.assertEqual(ET.tostring(apply(docs, p)['brd']), ET.tostring(docs['brd']))
        _, p = self.plan(old, new.replace('xy 120 110', 'xy 121 110'))
        self.assertFalse(p['can_apply'])

    def test_fab_visibility_does_not_allow_silkscreen_or_font_edits(self):
        before = '(property "Value" "100k" (at 0 0 90) (layer "F.Fab") (effects (font (size 1 1))))'
        old = BOARD.replace('(property "Value" "100k")', before, 1)
        new = old.replace(before, before.replace('(at 0 0 90)', '(at 10 -1 90) (hide yes)'))
        _, p = self.plan(old, new)
        self.assertEqual([op['kind'] for op in p['operations']], ['projection_fab_fields'])
        self.assertTrue(p['can_apply'])
        for invalid in (new.replace('F.Fab', 'F.SilkS'), new.replace('size 1 1', 'size 2 2')):
            self.assertFalse(self.plan(old, invalid)[1]['can_apply'])

    def test_exclusions_preserved_without_waiving_rules(self):
        a = {'board': {'design_settings': {'drc_exclusions': [], 'rules': {'min_clearance': .125}}}}
        b = copy.deepcopy(a); b['board']['design_settings']['drc_exclusions'] = [['hole_clearance|1|2|uuid1|uuid2', 'user note']]
        delta = project_overlay(a, b)
        self.assertEqual(delta[0]['after'][0][1], 'user note')
        f = dict(kind='project_settings', id='p', title='settings', before=a, after=b, details={'paths': project_changes(a,b)})
        docs, p = self.plan(BOARD, BOARD, extra=[f])
        self.assertTrue(p['can_apply']); self.assertFalse(p['operations'][0]['release_approval'])
        self.assertIn(p['operations'][0]['kind'], PROJECTION_KINDS)
        self.assertEqual(ET.tostring(apply(docs,p)['brd']), ET.tostring(docs['brd']))
        b['board']['design_settings']['rules']['min_clearance'] = .1
        with self.assertRaisesRegex(ValueError, 'rule changes'): project_overlay(a,b)

    def test_mask_change_is_native_and_verified(self):
        via = '(via (at 100 100) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net "GND") (tenting (front no) (back no)) (uuid "v1"))'
        old = BOARD[:-1] + via + ')'; new = old.replace('(front no) (back no)', '(front yes) (back yes)')
        native = NATIVE.replace('</signal>', '<via x="0" y="0" drill="0.2" diameter="0.4" extent="1-64" shape="round" solderMask="auto"/></signal>')
        docs, p = self.plan(old, new, native)
        self.assertTrue(p['can_apply'])
        self.assertEqual(apply(docs, p)['brd'].find('drawing/board/signals/signal/via').get('solderMask'), 'off')
        with self.assertRaisesRegex(ValueError, 'copper or via geometry'): verify_copper_projection(old, new, docs['brd'], POLICY)
        self.assertTrue(verify_copper_projection(new, new, docs['brd'], POLICY)['via_tenting_checked'])
        self.assertFalse(self.plan(old, new.replace('(back yes)', '(back no)'), native)[1]['can_apply'])

    def test_new_via_carries_mask_intent(self):
        via = '(via (at 100 100) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net "GND") (tenting (front yes) (back yes)) (uuid "v1"))'
        docs, p = self.plan(BOARD, BOARD[:-1] + via + ')')
        self.assertTrue(p['can_apply'])
        self.assertEqual(apply(docs,p)['brd'].find('drawing/board/signals/signal/via').get('solderMask'), 'off')

    def test_unequal_via_faces_still_blocked(self):
        via = '(via (at 100 100) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net "GND") (padstack (mode front_inner_back) (layer "Inner" (size 0.5)) (layer "B.Cu" (size 0.5))) (uuid "v1"))'
        _, p = self.plan(BOARD, BOARD[:-1] + via + ')')
        self.assertFalse(p['can_apply'])
        self.assertIn('per-layer', p['unsupported'][0]['reason'])

    def test_source_inner_ring_rule_is_not_outer_diameter(self):
        from kicad_fusion.roundtrip.via_layers import diameters
        from kicad_fusion.roundtrip.merge import via_from, frame
        from kicad_fusion.roundtrip.tokens import parse_sexpr
        rules=dict(rvViaOuter='0.25',rvViaInner='0.25',rlMinViaOuter='0.1mm',rlMaxViaOuter='20mil',rlMinViaInner='0.1mm',rlMaxViaInner='20mil',useDiameter='13')
        self.assertEqual(diameters(.2,.5,rules),{'Outer':.5,'Inner':.4})
        context=frame(semantic_board(BOARD),ET.fromstring(NATIVE),POLICY);context['via_rules']=rules
        text='(via (at 100 100) (size 0.5) (drill 0.2) (layers "F.Cu" "B.Cu") (net "GND") (padstack (mode front_inner_back) (layer "Inner" (size 0.4)) (layer "B.Cu" (size 0.5))))'
        self.assertEqual(via_from(parse_sexpr(text),context)[1]['diameter'],'0.5')
        with self.assertRaisesRegex(ValueError,'per-layer'):
            via_from(parse_sexpr(text.replace('(size 0.4)','(size 0.5)')),context)
        with self.assertRaisesRegex(ValueError,'profile'):
            diameters(.2,.5,dict(rules,useDiameter='0'))


if __name__ == '__main__': unittest.main()
