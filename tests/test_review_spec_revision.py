"""What a revised specification and its sheet add: superseded rows, the decided
mark, source references, and the questions answered since the last sheet.

Synthetic text only.  A superseded row is kept and linked to its successor but
is not an open requirement; who decided is passed through as written; the
answered list is what the sheet itself says was answered.
"""
import unittest

from kicad_fusion.review import decision_sheet, project_spec

SPEC = '''schema_version: 1
kind: project_specification
project: demo
title: "Demo board"
revision: 2
draft: true
references:
  - {id: REF-DD, what: "Decisions", path: "spec/decisions/record-r1.md"}
  - {id: REF-ADD, path: "spec/drafts/later-r1.md"}
  - {what: "an entry without an id"}
requirements:
  - id: REQ-001
    statement: "The excitation shall come from the stated output."
    source: {origin: proposed-by-agent, ref: [REF-DD, REF-X]}
    status: superseded
    superseded_by: REQ-002
    superseded_reason: "DD-001: the open choice is closed"
    r1_status: tbd
  - id: REQ-002
    statement: "The excitation shall be 10 V."
    source: {origin: stated-by-owner, ref: DD-001, decided: owner-on-recommendation}
    status: proposed
  - id: REQ-003
    statement: "The board shall survive 200 N."
    source: {origin: stated-by-owner, ref: [REF-ADD, REF-DD], decided: owner, wording: agent}
    status: proposed
  - id: REQ-004
    statement: "A row decided by somebody else."
    source: {origin: derived, decided: committee}
    status: tbd
  - id: REQ-005
    statement: "A superseded row whose successor is not in the file."
    source: {origin: derived}
    status: superseded
    superseded_by: REQ-404
  - id: REQ-006
    statement: "A superseded row that names no successor."
    source: {origin: derived}
    status: superseded
'''

SHEET = '''# Sheet r2

## A. First sitting

| # | Question | Why it matters | Unblocks |
|---|---|---|---|
| 1 | Noise or error? | Factor of three. | PER-001 |

### Answered since sheet r1 (not asked again)

| r1 question | Your answer | Row it produced |
|---|---|---|
| 2: measured or survived? | "0.4 N to 40 N"; survives **200 N** | PER-006, PER-016 |
| — | Sensors not trimmed for now | PER-017 |

### Later sitting

| # | Question | Unblocks |
|---|---|---|
| L1 | How long? | PER-003 |

## B. Every row

### Answered elsewhere

| question | answer | row |
|---|---|---|
| outside section A | ignored | X |
'''


class RevisedRowsTest(unittest.TestCase):

    def setUp(self):
        self.model = project_spec.read(SPEC, source='spec.yaml')
        self.rows = {row['id']: row for row in self.model['rows']}

    def test_a_superseded_row_is_kept_with_its_successor_reason_and_previous_status(self):
        self.assertEqual(self.rows['REQ-001']['superseded'],
                         {'by': 'REQ-002', 'reason': 'DD-001: the open choice is closed',
                          'previous_status': 'tbd', 'previous_revision': 'r1', 'known': True})
        self.assertIsNone(self.rows['REQ-002']['superseded'])

    def test_a_successor_that_is_missing_or_not_in_the_file_is_said_not_invented(self):
        self.assertEqual(self.rows['REQ-005']['superseded'],
                         {'by': 'REQ-404', 'reason': '', 'previous_status': '',
                          'previous_revision': '', 'known': False})
        self.assertEqual(self.rows['REQ-006']['superseded']['by'], '')
        self.assertFalse(self.rows['REQ-006']['superseded']['known'])

    def test_superseded_rows_are_not_counted_as_open_requirements(self):
        self.assertEqual((len(self.model['rows']), self.model['open_rows'],
                          self.model['superseded_rows']), (6, 3, 3))
        self.assertEqual(self.model['counts']['verdict'], [{'name': 'not_verified', 'count': 3}])
        # the status count still shows them, as their own status
        self.assertIn({'name': 'superseded', 'count': 3}, self.model['counts']['status'])

    def test_the_decided_mark_is_passed_through_with_a_plain_reading(self):
        self.assertEqual((self.rows['REQ-002']['decided'], self.rows['REQ-002']['decided_text']),
                         ('owner-on-recommendation', 'your decision on recommendation'))
        self.assertEqual((self.rows['REQ-003']['decided'], self.rows['REQ-003']['decided_text'],
                          self.rows['REQ-003']['wording']), ('owner', 'your decision', 'agent'))
        self.assertEqual(self.rows['REQ-004']['decided_text'], 'committee')     # as written
        self.assertEqual((self.rows['REQ-001']['decided'], self.rows['REQ-001']['wording']), ('', ''))
        self.assertEqual(self.model['counts']['decided'],
                         [{'name': 'committee', 'count': 1}, {'name': 'owner', 'count': 1},
                          {'name': 'owner-on-recommendation', 'count': 1}])

    def test_source_references_are_a_list_whether_written_as_one_word_or_a_list(self):
        self.assertEqual(self.rows['REQ-001']['refs'], ['REF-DD', 'REF-X'])
        self.assertEqual(self.rows['REQ-002']['refs'], ['DD-001'])
        self.assertEqual(self.rows['REQ-004']['refs'], [])

    def test_the_reference_list_is_returned_as_written(self):
        self.assertEqual(self.model['references'],
                         [{'id': 'REF-DD', 'path': 'spec/decisions/record-r1.md', 'what': 'Decisions'},
                          {'id': 'REF-ADD', 'path': 'spec/drafts/later-r1.md', 'what': ''}])

    def test_a_successor_on_a_row_that_is_not_superseded_is_refused(self):
        text = SPEC.replace('    status: superseded\n    superseded_by: REQ-002',
                            '    status: tbd\n    superseded_by: REQ-002')
        with self.assertRaisesRegex(ValueError, 'REQ-001 names a successor but its status is not superseded'):
            project_spec.read(text, source='spec.yaml')

    def test_a_malformed_reference_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'malformed source.ref'):
            project_spec.read(SPEC.replace('ref: DD-001', 'ref: [{a: 1}]'), source='spec.yaml')
        with self.assertRaisesRegex(ValueError, 'references is not a list of mappings'):
            project_spec.read(SPEC.replace('references:\n', 'references: nothing\nother:\n'),
                              source='spec.yaml')


class AnsweredTest(unittest.TestCase):

    def test_the_answered_table_of_section_a_is_read_by_its_headers(self):
        answered = decision_sheet.answered(SHEET, source='sheet.md')
        self.assertEqual(answered['title'], 'Answered since sheet r1 (not asked again)')
        self.assertEqual(answered['rows'], [
            {'question': '2: measured or survived?', 'answer': '"0.4 N to 40 N"; survives 200 N',
             'rows': 'PER-006, PER-016'},
            {'question': '—', 'answer': 'Sensors not trimmed for now', 'rows': 'PER-017'}])

    def test_the_first_questions_are_still_the_first_table_only(self):
        self.assertEqual([q['number'] for q in decision_sheet.first_questions(SHEET)], ['1'])

    def test_a_sheet_without_the_heading_or_the_section_has_no_answered_rows(self):
        self.assertEqual(decision_sheet.answered('## A. First\n\n| # | Question | Why it matters | Unblocks |\n'
                                                 '|---|---|---|---|\n| 1 | q | w | u |\n'),
                         {'title': '', 'rows': []})
        self.assertEqual(decision_sheet.answered('# only a title\n'), {'title': '', 'rows': []})
        self.assertEqual(decision_sheet.answered('## A. x\n\n### Answered\n\nnothing yet\n'),
                         {'title': 'Answered', 'rows': []})

    def test_a_malformed_answered_table_is_refused(self):
        head = '## A. x\n\n### Answered earlier\n\n'
        with self.assertRaisesRegex(ValueError, r"sheet\.md:5: the answered table needs exactly one 'answer' column"):
            decision_sheet.answered(head + '| question | row |\n|---|---|\n| a | b |\n', source='sheet.md')
        with self.assertRaisesRegex(ValueError, 'table row has 2 cells, the header has 3'):
            decision_sheet.answered(head + '| question | answer | row |\n|---|---|---|\n| a | b |\n',
                                    source='sheet.md')
        with self.assertRaisesRegex(ValueError, 'an answered row needs an answer'):
            decision_sheet.answered(head + '| question | answer | row |\n|---|---|---|\n| a |  | c |\n',
                                    source='sheet.md')
        with self.assertRaisesRegex(ValueError, 'no delimiter row'):
            decision_sheet.answered(head + '| question | answer | row |\n| a | b | c |\n', source='sheet.md')


if __name__ == '__main__':
    unittest.main()
