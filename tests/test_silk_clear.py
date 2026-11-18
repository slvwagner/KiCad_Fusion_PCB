"""Silk clearing: the segment clip geometry and the plan read from DRC."""
import unittest

from kicad_fusion.autoroute import silk
from kicad_fusion.autoroute.worker import clip_segment

SQUARE = [(4, -1), (6, -1), (6, 1), (4, 1)]      # a pad opening across y = 0


class ClipSegment(unittest.TestCase):
    def test_a_line_through_one_opening_splits_in_two(self):
        self.assertEqual(clip_segment((0, 0), (10, 0), [SQUARE]),
                         [((0, 0), (4, 0)), ((6, 0), (10, 0))])

    def test_a_line_clear_of_every_opening_is_unchanged(self):
        self.assertEqual(clip_segment((0, 5), (10, 5), [SQUARE]), [((0, 5), (10, 5))])

    def test_a_line_wholly_inside_is_removed(self):
        self.assertEqual(clip_segment((4.5, 0), (5.5, 0), [SQUARE]), [])

    def test_slivers_below_the_minimum_are_dropped(self):
        second = [(x + 2.05, y) for x, y in SQUARE]   # leaves a 0.05 gap at x 6..6.05
        pieces = clip_segment((0, 0), (10, 0), [SQUARE, second], min_length=0.1)
        self.assertEqual(pieces, [((0, 0), (4, 0)), ((8.05, 0), (10, 0))])


class PlanFromDrc(unittest.TestCase):
    def test_owners_and_value_fields_are_named(self):
        report = {'violations': [
            {'type': 'silk_over_copper', 'items': [
                {'description': 'Segment of J5 on B.Silkscreen'},
                {'description': 'Pad 1 [GND] of J5 on B.Cu'}]},
            {'type': 'silk_overlap', 'items': [
                {'description': 'Value field of J10 (X)'},
                {'description': 'Value field of J5 (X)'}]},
            {'type': 'silk_edge_clearance', 'items': [
                {'description': 'Segment on Edge.Cuts'},
                {'description': 'Value field of J2 (Y)'}]},
            {'type': 'clearance', 'items': [
                {'description': 'Segment of J7 on B.Silkscreen'}]},
        ]}
        self.assertEqual(silk.plan_from_drc(report),
                         {'trim_refs': ['J5'], 'value_to_fab_refs': ['J10', 'J2', 'J5']})

    def test_silk_count_ignores_other_findings(self):
        self.assertEqual(silk.silk_count({'violations': [
            {'type': 'silk_overlap'}, {'type': 'clearance'}, {'type': 'silk_over_copper'}]}), 2)


if __name__ == '__main__':
    unittest.main()
