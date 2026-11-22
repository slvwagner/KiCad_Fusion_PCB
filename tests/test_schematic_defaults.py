"""Schematic net-class defaults: every writer carries them, the repair adds only them.

No KiCad.  What the engine does with a class that lacks them is measured in
``tests/test_schematic_defaults_engine.py``.
"""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import rules, schematic_defaults as sd
from kicad_fusion.emit import kicad_pcb
from kicad_fusion.verify import pour_fill_fixture

from tests.test_kicad_pcb import EAGLE_BOARD

BOARD_FIELDS = {'clearance': 0.1524, 'diff_pair_gap': 0.25, 'diff_pair_width': 0.2,
                'track_width': 0.1524, 'via_diameter': 0.6, 'via_drill': 0.3}


def project(classes, **extra):
    doc = {'board': {'design_settings': {'rules': {'min_clearance': 0.1524, 'min_track_width': 0.1}}},
           'meta': {'filename': 'p.kicad_pro', 'version': 3},
           'net_settings': {'classes': classes, 'meta': {'version': 5}}}
    doc.update(extra)
    return doc


class Case(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.values = sd.load()['values']

    def write(self, doc, name='p.kicad_pro', **layout):
        path = self.dir / name
        layout = dict({'indent': 2}, **layout)
        path.write_bytes((json.dumps(doc, **layout) + '\n').encode('utf-8'))
        return path

    def assertCarriesDefaults(self, cls):
        self.assertEqual({key: cls.get(key) for key in sd.FIELDS}, self.values, cls)


class RecordedDefaultsTests(Case):

    def test_the_recorded_defaults_state_their_source_and_exactly_three_fields(self):
        loaded = sd.load()
        self.assertEqual(set(loaded['values']), {'wire_width', 'bus_width', 'line_style'})
        for key in ('engine', 'read_from', 'measured', 'recheck'):
            self.assertTrue(loaded['source'][key])

    def test_no_default_value_is_written_in_the_module(self):
        code = Path(sd.__file__).read_text(encoding='utf-8').split('"""', 2)[2]
        for key in sd.FIELDS:
            self.assertNotRegex(code, r"'%s'\s*:\s*[0-9]" % key)

    def test_defaults_can_be_read_from_an_engine_written_project_file(self):
        template = self.write(project([dict(BOARD_FIELDS, name='Default', wire_width=8,
                                            bus_width=16, line_style=1)]), 'template.kicad_pro')
        read = sd.defaults_from(template)
        self.assertEqual(read['values'], {'bus_width': 16, 'line_style': 1, 'wire_width': 8})
        self.assertEqual(read['source']['sha256'], hashlib.sha256(template.read_bytes()).hexdigest())
        bare = self.write(project([dict(BOARD_FIELDS, name='Default')]), 'bare.kicad_pro')
        with self.assertRaisesRegex(sd.SchematicDefaultsError, 'states no'):
            sd.defaults_from(bare)


class FillTests(Case):

    def test_only_absent_fields_are_added_and_a_present_value_is_never_changed(self):
        doc = project([dict(BOARD_FIELDS, name='Default', wire_width=20),
                       dict(BOARD_FIELDS, name='Power')])
        before = json.loads(json.dumps(doc))
        added = sd.fill(doc)
        default, power = doc['net_settings']['classes']
        self.assertEqual(default['wire_width'], 20)
        self.assertEqual((default['bus_width'], default['line_style']),
                         (self.values['bus_width'], self.values['line_style']))
        self.assertCarriesDefaults(power)
        self.assertEqual([(a['class'], a['field']) for a in added],
                         [('Default', 'bus_width'), ('Default', 'line_style'),
                          ('Power', 'bus_width'), ('Power', 'line_style'), ('Power', 'wire_width')])
        for cls, original in zip(doc['net_settings']['classes'], before['net_settings']['classes']):
            self.assertEqual({k: v for k, v in cls.items() if k in original}, original)
        self.assertEqual(doc['board'], before['board'])

    def test_a_project_without_a_net_class_gets_none(self):
        for doc in ({'meta': {}}, {'net_settings': {}}, project([])):
            before = json.loads(json.dumps(doc))
            self.assertEqual(sd.fill(doc), [])
            self.assertEqual(doc, before)

    def test_fill_is_idempotent(self):
        doc = project([dict(BOARD_FIELDS, name='Default')])
        sd.fill(doc)
        once = json.loads(json.dumps(doc))
        self.assertEqual(sd.fill(doc), [])
        self.assertEqual(doc, once)


class WriterTests(Case):
    """Each of these fails when its writer stops calling ``schematic_defaults.fill``."""

    def test_the_conversion_writes_net_classes_with_their_schematic_fields(self):
        eagle = self.dir / 'b.brd'
        eagle.write_text(EAGLE_BOARD, encoding='utf-8')
        pro = self.dir / 'p.kicad_pro'
        pro.write_text(json.dumps({'meta': {'filename': 'p.kicad_pro'}}), encoding='utf-8')
        kicad_pcb.apply_design_rules(pro, eagle)
        classes = json.loads(pro.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertTrue(classes)
        for cls in classes:
            self.assertCarriesDefaults(cls)
            self.assertIn('clearance', cls)
        self.assertEqual(sd.check(pro)[0], 0)

    def test_the_synthesized_board_project_carries_them(self):
        model = {'project': 'demo', 'clearance': 0.2, 'track_width': 0.25}
        kicad_pcb._write_design_rules(model, self.dir)
        doc = json.loads((self.dir / 'demo.kicad_pro').read_text(encoding='utf-8'))
        (cls,) = doc['net_settings']['classes']
        self.assertCarriesDefaults(cls)
        self.assertEqual((cls['clearance'], cls['track_width']), (0.2, 0.25))

    def test_a_default_class_created_by_a_rule_profile_is_created_whole(self):
        pro = self.write({'board': {'design_settings': {'rules': {}}}})
        rules.apply(pro, 'low_cost', 'owner', '2026-01-15')
        (cls,) = json.loads(pro.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertCarriesDefaults(cls)

    def test_a_rule_profile_does_not_touch_the_schematic_fields_of_an_existing_class(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default', wire_width=20)]))
        rules.apply(pro, 'low_cost', 'owner', '2026-01-15')
        (cls,) = json.loads(pro.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertEqual(cls['wire_width'], 20)
        self.assertNotIn('bus_width', cls)        # applying rules is not a repair

    def test_the_generated_fill_test_project_carries_them(self):
        description = Path(__file__).resolve().parents[1] / 'boards' / 'pour-fill-test.json'
        pour_fill_fixture.write_board(description, self.dir / 'fixture')
        pro = next((self.dir / 'fixture').glob('*.kicad_pro'))
        classes = json.loads(pro.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertTrue(classes)
        for cls in classes:
            self.assertCarriesDefaults(cls)


class RepairTests(Case):

    def test_exit_five_adds_exactly_the_missing_fields_and_reports_both_hashes(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]), sort_keys=True)
        before = pro.read_bytes()
        code, report = sd.repair(pro)
        after = pro.read_bytes()
        self.assertEqual(code, 5)
        self.assertEqual((report['sha256_before'], report['sha256_after']),
                         (hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest()))
        self.assertNotEqual(report['sha256_before'], report['sha256_after'])
        self.assertEqual([(a['class'], a['field'], a['value']) for a in report['added']],
                         [('Default', key, self.values[key]) for key in sd.FIELDS])
        self.assertIn('a finding was repaired', report['statement'])
        self.assertEqual(report['verdict'], 'repaired')
        # every line that was there is still there, byte for byte; only lines were added
        old, new = before.decode().split('\n'), after.decode().split('\n')
        position = 0
        for line in old:
            candidates = (line, line + ',')
            while new[position] not in candidates:
                self.assertRegex(new[position], r'^\s*"(?:%s)": ' % '|'.join(sd.FIELDS))
                position += 1
            position += 1
        self.assertEqual(len(new) - len(old), 3)

    def test_board_rules_and_every_present_value_stay_exactly(self):
        doc = project([dict(BOARD_FIELDS, name='Default', wire_width=20),
                       dict(BOARD_FIELDS, name='HV', clearance=1.5)],
                      erc={'rule_severities': {'pin_not_connected': 'error'}})
        pro = self.write(doc)
        sd.repair(pro)
        after = json.loads(pro.read_text(encoding='utf-8'))
        self.assertEqual(after['board'], doc['board'])
        self.assertEqual(after['erc'], doc['erc'])
        self.assertEqual(after['net_settings']['classes'][0]['wire_width'], 20)
        for cls, original in zip(after['net_settings']['classes'], doc['net_settings']['classes']):
            for key, value in original.items():
                self.assertEqual(cls[key], value)
            self.assertEqual(set(cls) - set(original), set(sd.FIELDS) - set(original))

    def test_exit_zero_writes_nothing_when_nothing_is_missing(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default', **self.values)]))
        before = pro.read_bytes()
        code, report = sd.repair(pro)
        self.assertEqual((code, report['verdict'], report['added'], pro.read_bytes()),
                         (0, 'nothing_to_add', [], before))
        self.assertEqual(report['sha256_before'], report['sha256_after'])

    def test_a_second_repair_finds_nothing(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]))
        self.assertEqual(sd.repair(pro)[0], 5)
        repaired = pro.read_bytes()
        self.assertEqual(sd.repair(pro)[0], 0)
        self.assertEqual(pro.read_bytes(), repaired)

    def test_every_layout_this_package_writes_is_reproduced_or_refused(self):
        doc = project([dict(BOARD_FIELDS, name='Default')])
        for layout in ({'indent': 2}, {'indent': 2, 'sort_keys': True}, {'indent': 4}, {'indent': None}):
            with self.subTest(layout=layout):
                pro = self.write(doc, **layout)
                self.assertEqual(sd.repair(pro)[0], 5)
                self.assertEqual(sd.check(pro)[0], 0)
        odd = self.dir / 'odd.kicad_pro'
        odd.write_text(json.dumps(doc, indent=3) + '\n\n\n', encoding='utf-8')
        before = odd.read_bytes()
        with self.assertRaisesRegex(sd.SchematicDefaultsError, 'byte for byte'):
            sd.repair(odd)
        self.assertEqual(odd.read_bytes(), before)

    def test_windows_line_ends_are_kept(self):
        pro = self.dir / 'crlf.kicad_pro'
        pro.write_bytes(json.dumps(project([dict(BOARD_FIELDS, name='Default')]), indent=2)
                        .replace('\n', '\r\n').encode('utf-8'))
        self.assertEqual(sd.repair(pro)[0], 5)
        data = pro.read_bytes()
        self.assertEqual(data.count(b'\n'), data.count(b'\r\n'))

    def test_check_reads_and_never_writes(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]))
        before = pro.read_bytes()
        code, report = sd.check(pro)
        self.assertEqual((code, report['verdict'], len(report['missing']), pro.read_bytes()),
                         (5, 'missing', 3, before))


class CommandTests(Case):

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sd.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes_and_the_written_report(self):
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]))
        report_path = self.dir / 'repair.json'
        code, out, _err = self.run_main('repair', pro, '--report', report_path)
        self.assertEqual(code, 5)
        written = json.loads(report_path.read_text(encoding='utf-8'))
        self.assertEqual(written, json.loads(out))
        self.assertEqual((written['kind'], len(written['added'])), ('schematic_defaults_repair', 3))
        self.assertEqual(self.run_main('repair', pro)[0], 0)
        self.assertEqual(self.run_main('check', pro)[0], 0)

    def test_bad_input_is_exit_two_and_writes_nothing(self):
        self.assertEqual(self.run_main('repair', self.dir / 'absent.kicad_pro')[0], 2)
        broken = self.dir / 'broken.kicad_pro'
        broken.write_text('{not json', encoding='utf-8')
        self.assertEqual(self.run_main('repair', broken)[0], 2)
        self.assertEqual(broken.read_text(encoding='utf-8'), '{not json')
        shaped = self.write({'net_settings': {'classes': 'Default'}}, 'shaped.kicad_pro')
        self.assertEqual(self.run_main('repair', shaped)[0], 2)
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]))
        before = pro.read_bytes()
        self.assertEqual(self.run_main('repair', pro, '--report', pro)[0], 2)
        self.assertEqual(pro.read_bytes(), before)

    def test_the_template_option_reads_the_values_from_an_engine_written_file(self):
        template = self.write(project([dict(BOARD_FIELDS, name='Default', wire_width=8,
                                            bus_width=16, line_style=0)]), 'template.kicad_pro')
        pro = self.write(project([dict(BOARD_FIELDS, name='Default')]))
        code, out, _err = self.run_main('repair', pro, '--template', template)
        self.assertEqual(code, 5)
        (cls,) = json.loads(pro.read_text(encoding='utf-8'))['net_settings']['classes']
        self.assertEqual((cls['wire_width'], cls['bus_width']), (8, 16))
        self.assertEqual(json.loads(out)['defaults_source']['file'], 'template.kicad_pro')


if __name__ == '__main__':
    unittest.main()
