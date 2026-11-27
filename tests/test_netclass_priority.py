"""Resolve stored netclass priorities per property before applying global minima."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import AutorouteError, campaign


class NetclassPriority(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.board = Path(self.tmp.name) / 'board.kicad_pcb'
        self.board.write_text('(kicad_pcb (net 1 "SIG"))')
        self.classes = [
            {'name': 'Default', 'priority': -1, 'track_width': .2,
             'clearance': .2, 'via_diameter': .6, 'via_drill': .3},
            {'name': 'Fine', 'priority': 0, 'track_width': .1, 'via_drill': None},
            {'name': 'Wide', 'priority': 1, 'track_width': .5,
             'clearance': .3, 'via_drill': .4, 'via_diameter': .8}]

    def resolve(self, names=None, minima=None, **kwargs):
        doc = {'board': {'design_settings': {'rules': minima or {}}},
               'net_settings': {'classes': self.classes,
                                'netclass_assignments': {'SIG': names or ['Wide', 'Fine']}}}
        path = self.board.with_suffix('.kicad_pro')
        path.write_text(json.dumps(doc))
        before = path.read_bytes()
        profiles, mapping = campaign.class_profiles(self.board, campaign.project_rules(self.board), **kwargs)
        self.assertEqual(before, path.read_bytes())
        return profiles[mapping['SIG']]

    def test_each_property_uses_its_highest_priority_definition(self):
        p = self.resolve()
        self.assertEqual((p.track_width, p.clearance, p.via_drill, p.via_diameter), (.1, .3, .4, .8))
        self.assertEqual(self.resolve(['Fine', 'Wide']), p)
        self.classes.reverse()
        self.assertEqual(self.resolve(), p)

    def test_switching_priority_switches_winner(self):
        self.classes[2]['priority'] = -2
        self.assertEqual(self.resolve().track_width, .5)

    def test_equal_priorities_use_alphabetical_order(self):
        self.classes[2]['priority'] = 0
        self.assertEqual(self.resolve().track_width, .1)

    def test_default_is_only_a_property_fallback(self):
        self.assertEqual(self.resolve(['Fine']).via_diameter, .6)
        self.assertEqual(self.resolve(['Fine']).track_width, .1)

    def test_global_minima_and_power_apply_after_resolution(self):
        p = self.resolve(minima={'min_track_width': .15, 'min_via_annular_width': .25})
        self.assertEqual((p.track_width, p.via_diameter), (.15, .9))
        self.assertEqual(self.resolve(power={'SIG'}, power_width_mm=.35).track_width, .35)

    def test_missing_or_invalid_conflicting_priority_is_refused(self):
        original = copy.deepcopy(self.classes)
        for value in (None, '0', True, .5):
            with self.subTest(value=value):
                self.classes = copy.deepcopy(original)
                self.classes[1]['priority'] = value
                with self.assertRaisesRegex(AutorouteError, 'complete integer priorities'):
                    self.resolve()
