"""Rule profiles are a human decision: applied with a record, checked against it."""

import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import rules


class RuleProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pro = Path(tmp.name) / 'p.kicad_pro'
        self.pro.write_text(json.dumps({'board': {'design_settings': {'rules': {
            'min_clearance': 0.2}}}, 'net_settings': {'classes': [
                {'name': 'Default', 'via_diameter': 0.8, 'via_drill': 0.4}]}}), encoding='utf-8')

    def test_the_shipped_profiles_are_complete(self):
        profiles = rules.load()
        self.assertEqual(profiles['high_bga']['rules']['min_via_diameter']['value'], 0.4)
        self.assertEqual(profiles['low_cost']['rules']['min_through_hole_diameter']['value'], 0.35)

    def test_applying_needs_a_person_and_a_date(self):
        with self.assertRaisesRegex(rules.RuleProfileError, 'authorized-by'):
            rules.apply(self.pro, 'high_bga', '', '2026-11-18')
        with self.assertRaisesRegex(rules.RuleProfileError, 'date'):
            rules.apply(self.pro, 'high_bga', 'owner', 'today')

    def test_apply_records_what_it_replaced_and_check_matches(self):
        record = rules.apply(self.pro, 'high_bga', 'owner', '2026-11-18')
        self.assertEqual(record['replaced']['rules']['min_clearance'], 0.2)
        self.assertEqual(record['replaced']['default_via'], {'diameter': 0.8, 'drill': 0.4})
        doc = json.loads(self.pro.read_text(encoding='utf-8'))
        self.assertEqual(doc['net_settings']['classes'][0]['via_drill'], 0.2)
        code, report = rules.check(self.pro)
        # every high_bga value is in the fabricator's published capabilities
        self.assertEqual((code, report['verdict']), (rules.EXIT_OK, 'match'))

    def test_an_unconfirmed_value_in_force_is_not_verified(self):
        import copy
        profiles = copy.deepcopy(rules.load())
        profiles['high_bga']['rules']['min_clearance']['confirmed'] = False
        rules.apply(self.pro, 'high_bga', 'owner', '2026-11-18', profiles=profiles)
        code, report = rules.check(self.pro, profiles=profiles)
        self.assertEqual((code, report['unconfirmed']), (rules.EXIT_NOT_VERIFIED, ['min_clearance']))

    def test_a_silent_rule_edit_is_a_finding(self):
        rules.apply(self.pro, 'low_cost', 'owner', '2026-11-18')
        doc = json.loads(self.pro.read_text(encoding='utf-8'))
        doc['board']['design_settings']['rules']['min_through_hole_diameter'] = 0.2
        self.pro.write_text(json.dumps(doc), encoding='utf-8')
        code, report = rules.check(self.pro)
        self.assertEqual(code, rules.EXIT_FINDINGS)
        self.assertIn('min_through_hole_diameter', report['differ'])

    def test_a_stricter_project_rule_is_never_lowered(self):
        doc = json.loads(self.pro.read_text(encoding='utf-8'))
        doc['board']['design_settings']['rules']['min_copper_edge_clearance'] = 1.016
        self.pro.write_text(json.dumps(doc), encoding='utf-8')
        record = rules.apply(self.pro, 'high_bga', 'owner', '2026-11-18')
        self.assertEqual(record['kept_stricter']['min_copper_edge_clearance']['project'], 1.016)
        after = json.loads(self.pro.read_text(encoding='utf-8'))['board']['design_settings']['rules']
        self.assertEqual(after['min_copper_edge_clearance'], 1.016)
        self.assertNotEqual(rules.check(self.pro)[0], rules.EXIT_FINDINGS)

    def test_a_project_without_a_profile_is_not_verified(self):
        self.assertEqual(rules.check(self.pro)[0], rules.EXIT_NOT_VERIFIED)


if __name__ == '__main__':
    unittest.main()
