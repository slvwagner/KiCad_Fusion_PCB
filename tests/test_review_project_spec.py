"""The project-specification reader of the workbench page, on synthetic text."""
import unittest

from kicad_fusion.review import project_spec

SPEC = '''schema_version: 1
kind: project_specification
project: demo
title: "Demo board - proposed specification"
revision: 2
draft: true
profiles:
  discipline: [electronics]
  firmware: {state: not_applicable, ruling: {reason: "none", authorized_by: owner}}
  mechanics: TBD
  manufacturer: {boards: FabA, assembly: FabB}
requirements:
  - {id: REQ-001, kind: requirement, statement: "The board shall connect J1 to the card.",
     source: {origin: stated-by-owner, by: owner}, priority: MUST, status: proposed,
     verification: [{method: T, stage: bench, criterion: "J2 reads the J1 signal"}]}
  - {id: REQ-002, kind: constraint, statement: "Supply voltage.", value: {min: 8, max: 36, unit: V},
     source: {origin: proposed-by-agent}, priority: MUST, status: tbd, verification: []}
  - {id: REQ-003, kind: design_target, statement: "Layer count.", value: {nominal: 4, unit: layers},
     rationale: "as built", source: {origin: recovered-from-design}, priority: NICE, status: tbr,
     verification: [{method: I, stage: review, criterion: "count the layers"}]}
'''


class ReadTest(unittest.TestCase):

    def setUp(self):
        self.model = project_spec.read(SPEC, source='spec.yaml')

    def test_every_requirement_is_a_row_in_file_order(self):
        self.assertEqual([r['id'] for r in self.model['rows']], ['REQ-001', 'REQ-002', 'REQ-003'])
        row = self.model['rows'][0]
        self.assertEqual(row['statement'], 'The board shall connect J1 to the card.')
        self.assertEqual(row['status'], 'proposed')
        self.assertEqual(row['origin'], 'stated-by-owner')
        self.assertEqual(row['criteria'], [{'method': 'T', 'stage': 'bench',
                                            'criterion': 'J2 reads the J1 signal'}])

    def test_origin_separates_owner_from_agent(self):
        self.assertEqual([r['origin_class'] for r in self.model['rows']],
                         ['owner', 'agent', 'other'])

    def test_counts_stay_per_status_and_per_origin(self):
        counts = self.model['counts']
        self.assertEqual(counts['status'], [{'name': 'proposed', 'count': 1},
                                            {'name': 'tbd', 'count': 1},
                                            {'name': 'tbr', 'count': 1}])
        self.assertEqual(counts['origin'], [{'name': 'proposed-by-agent', 'count': 1},
                                            {'name': 'recovered-from-design', 'count': 1},
                                            {'name': 'stated-by-owner', 'count': 1}])

    def test_every_row_is_not_verified(self):
        self.assertEqual({r['verdict'] for r in self.model['rows']}, {'not_verified'})
        self.assertEqual(self.model['counts']['verdict'], [{'name': 'not_verified', 'count': 3}])

    def test_value_text(self):
        self.assertEqual([r['value'] for r in self.model['rows']], ['', '8 to 36 V', '4 layers'])
        self.assertEqual(project_spec.value_text({'max': 40, 'unit': 'mA'}), 'max 40 mA')
        self.assertEqual(project_spec.value_text({'min': 2.5, 'unit': 'V'}), 'min 2.5 V')
        self.assertEqual(project_spec.value_text({'nominal': 6, 'max': 9, 'unit': 'mA'}),
                         '6 / max 9 mA')
        self.assertEqual(project_spec.value_text({'nominal': 1, 'unit': 'V', 'at': '25 C'}),
                         '1 V · at 25 C')
        self.assertEqual(project_spec.value_text({'unit': 'V', 'note': 'open'}),
                         'unit V, note open')
        self.assertEqual(project_spec.value_text('free text'), 'free text')

    def test_profiles_keep_not_applicable_and_tbd(self):
        self.assertEqual(self.model['profiles'], [
            {'name': 'discipline', 'text': 'electronics', 'state': '', 'open': False},
            {'name': 'firmware', 'text': 'not_applicable', 'state': 'not_applicable', 'open': False},
            {'name': 'mechanics', 'text': 'TBD', 'state': '', 'open': True},
            {'name': 'manufacturer', 'text': 'boards FabA, assembly FabB', 'state': '', 'open': False}])

    def test_document_facts(self):
        self.assertEqual((self.model['title'], self.model['project'], self.model['revision'],
                          self.model['draft']),
                         ('Demo board - proposed specification', 'demo', '2', True))
        self.assertEqual(self.model['notes'], [])

    def test_a_null_key_entry_is_reported_as_a_note(self):
        text = SPEC + '  - {id: REQ-004, statement: "x", status: tbd, lead: a, b c, ' \
                      'source: {origin: derived}, verification: []}\n'
        notes = project_spec.read(text, source='spec.yaml')['notes']
        self.assertEqual(len(notes), 1)
        self.assertIn("'b c'", notes[0])


class RefusalTest(unittest.TestCase):

    def refused(self, text, reason):
        with self.assertRaises(ValueError) as caught:
            project_spec.read(text, source='spec.yaml')
        self.assertIn(reason, str(caught.exception))
        self.assertIn('spec.yaml', str(caught.exception))

    def test_another_kind_of_document(self):
        self.refused(SPEC.replace('kind: project_specification', 'kind: board'),
                     'not a project_specification')

    def test_a_missing_schema_version(self):
        self.refused(SPEC.replace('schema_version: 1', 'schema_version: 2'), 'schema_version 1')

    def test_a_duplicate_id(self):
        self.refused(SPEC.replace('REQ-002', 'REQ-001'), 'duplicate requirement id REQ-001')

    def test_a_missing_statement(self):
        self.refused(SPEC.replace('statement: "Supply voltage.", ', ''), 'REQ-002 has no statement')

    def test_a_missing_origin(self):
        self.refused(SPEC.replace('source: {origin: proposed-by-agent}', 'source: {by: agent}'),
                     'REQ-002 has no source.origin')

    def test_no_requirements_list(self):
        self.refused('schema_version: 1\nkind: project_specification\n', 'no requirements list')

    def test_text_the_grammar_refuses(self):
        self.refused(SPEC + '  - {id: X, statement: "open\n', 'unterminated')


if __name__ == '__main__':
    unittest.main()
