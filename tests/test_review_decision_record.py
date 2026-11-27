"""The decision record, the owner statements and their links to requirement rows.

Synthetic Markdown and synthetic rows only.  What is defended: a decision is a
decision only when the record makes it one (the ``Not decided`` items never
are), who decided is read from the record and never guessed, the text of the
file reaches the page as data and not as markup, and a link between a row and a
decision or a statement exists only where the specification writes it.
"""
import unittest

from kicad_fusion.review import decision_record, markdown_blocks, owner_statements, spec_links

RECORD = '''# Engineering decisions, demo (r1)

**Status: decisions taken by the owner, recorded by the agent.**

| Mark | Meaning |
|---|---|
| **Owner** | Stated or chosen by the owner |
| **Open** | Proposed by the agent; not yet accepted |

## 0. What the numbers rest on

| Input | Value |
|---|---|
| Supply | 5 V from USB |

## DD-001 LED current

**Decided: Owner, on recommendation** ("we go with your recommendations").

| Element | Decision |
|---|---|
| LED current | 2 mA, set by one 1 kΩ resistor |

**Why**

- Every element is inside a known limit:
  4 mA of 500 mA.
- The LEDs read in daylight (*estimate*), see `spec.yaml`.

**Depends on, still to confirm**

1. Whether the host supplies 5 V or 3.3 V.
2. The LED colour.

**Reopens when:** the measured value is far from the estimate (DD-002).

## DD-002 Two colours

**Decided: Owner.**

One layout, two LED colours.

**Open:** the colour of the second LED.

## DD-003 Construction

**Decided: Owner** for the layer count; **Owner, on
recommendation** for the layer use.

Two layers.

## DD-004 Proposed resistor array

**Decided: Open.**

One array instead of two resistors.

## DD-005 No decided line

Text only.

## Not decided

| Item | State |
|---|---|
| Brightness | Agent proposal: 2 mA. **Not yet accepted** |
| Resistor array | Agent proposal |

## Where the reasoning is

In another file.
'''

STATEMENTS = '''# Owner statements made later

These were stated by the owner. They are **not yet rows**.

| # | Statement (owner) | Replaces or adds |
|---|---|---|
| 1 | The board survives a short on either LED. | New protection requirement |
| 2 | "USB power is enough." | Supply |
| 3 | Thickness 1.6 mm. | Manufacturing; closes the `board thickness` question |

Also established (reference facts, not owner statements):

- USB current limit 500 mA.
'''


def row(ident, refs=(), statement='', rationale='', superseded=None):
    return {'id': ident, 'refs': list(refs), 'statement': statement, 'rationale': rationale,
            'superseded': superseded}


class MarkdownBlocksTest(unittest.TestCase):

    def test_blocks_come_back_in_document_order_as_data(self):
        blocks = markdown_blocks.parse('# T\n\nOne *two* **three** `four`\nfive.\n\n- a\n  b\n- c\n\n'
                                       '1. x\n2. y\n\n---\n\n| h | i |\n|---|:-:|\n| 1 | a \\| b |\n')
        self.assertEqual([b['type'] for b in blocks], ['heading', 'p', 'list', 'list', 'table'])
        self.assertEqual(blocks[1]['spans'], [['One ', ''], ['two', 'i'], [' ', ''], ['three', 'b'],
                                              [' ', ''], ['four', 'c'], [' five.', '']])
        self.assertEqual((blocks[2]['ordered'], blocks[2]['items']),
                         (False, [[['a b', '']], [['c', '']]]))
        self.assertEqual((blocks[3]['ordered'], len(blocks[3]['items'])), (True, 2))
        self.assertEqual(blocks[4]['rows'], [[[['1', '']], [['a | b', '']]]])

    def test_markup_in_a_record_stays_text(self):
        blocks = markdown_blocks.parse('<script>alert(1)</script> [link](http://x) ![i](y)\n')
        self.assertEqual(blocks, [{'type': 'p', 'line': 1,
                                   'spans': [['<script>alert(1)</script> [link](http://x) ![i](y)', '']]}])

    def test_a_table_with_a_short_row_or_without_a_delimiter_is_refused(self):
        with self.assertRaisesRegex(ValueError, r'doc\.md:3: table row has 1 cells, the header has 2'):
            markdown_blocks.parse('| a | b |\n|---|---|\n| 1 |\n', source='doc.md')
        with self.assertRaisesRegex(ValueError, 'no delimiter row'):
            markdown_blocks.parse('| a | b |\n| 1 | 2 |\n', source='doc.md')

    def test_an_underscore_run_and_a_lone_asterisk_are_not_emphasis(self):
        self.assertEqual(markdown_blocks.spans('fill ___ in, 2 * 3 * 4'), [['fill ___ in, 2 * 3 * 4', '']])


class DecisionRecordTest(unittest.TestCase):

    def setUp(self):
        self.record = decision_record.parse(RECORD, source='record.md')

    def test_every_identified_heading_is_one_decision_in_file_order(self):
        self.assertEqual([(d['id'], d['title']) for d in self.record['decisions']],
                         [('DD-001', 'LED current'), ('DD-002', 'Two colours'),
                          ('DD-003', 'Construction'), ('DD-004', 'Proposed resistor array'),
                          ('DD-005', 'No decided line')])
        self.assertEqual(self.record['title'], 'Engineering decisions, demo (r1)')

    def test_who_decided_is_read_from_the_record_and_never_guessed(self):
        marks = {d['id']: (d['marks'], d['mark'], d['mark_text']) for d in self.record['decisions']}
        self.assertEqual(marks['DD-001'], (['owner-on-recommendation'], 'owner-on-recommendation',
                                           'your decision on recommendation'))
        self.assertEqual(marks['DD-002'], (['owner'], 'owner', 'your decision'))
        self.assertEqual(marks['DD-003'][:2], (['owner', 'owner-on-recommendation'], 'mixed'))
        self.assertEqual(marks['DD-004'][:2], (['open'], 'open'))
        self.assertEqual(marks['DD-005'], ([], 'not-stated', 'who decided is not stated in the record'))
        decided = {d['id']: d['decided'] for d in self.record['decisions']}
        self.assertEqual(decided['DD-001'], 'Owner, on recommendation ("we go with your recommendations").')
        self.assertEqual(decided['DD-003'],
                         'Owner for the layer count; Owner, on recommendation for the layer use.')
        self.assertEqual(decided['DD-005'], '')

    def test_the_full_text_of_a_decision_is_kept_as_blocks(self):
        first = self.record['decisions'][0]
        self.assertEqual([b['type'] for b in first['blocks']],
                         ['table', 'p', 'list', 'p', 'list', 'p'])
        self.assertEqual(markdown_blocks.text_of(first['blocks'][0]['rows'][0][1]),
                         '2 mA, set by one 1 kΩ resistor')
        self.assertEqual(first['blocks'][2]['items'][0], [['Every element is inside a known limit: 4 mA of 500 mA.', '']])
        self.assertEqual(first['blocks'][2]['items'][1],
                         [['The LEDs read in daylight (', ''], ['estimate', 'i'], ['), see ', ''],
                          ['spec.yaml', 'c'], ['.', '']])
        self.assertTrue(first['blocks'][4]['ordered'])
        # the Decided line is the card's own field, not repeated in the body
        self.assertNotIn('Decided', markdown_blocks.text_of(first['blocks']))

    def test_open_points_inside_a_decision_are_flagged(self):
        self.assertEqual({d['id']: d['open_points'] for d in self.record['decisions']},
                         {'DD-001': False, 'DD-002': True, 'DD-003': False, 'DD-004': False,
                          'DD-005': False})

    def test_not_decided_items_are_never_decisions(self):
        open_items = self.record['not_decided']
        self.assertEqual(open_items['columns'], ['Item', 'State'])
        self.assertEqual([r['item'] for r in open_items['rows']], ['Brightness', 'Resistor array'])
        self.assertEqual(open_items['rows'][0]['state'],
                         [['Agent proposal: 2 mA. ', ''], ['Not yet accepted', 'b']])
        ids = [d['id'] for d in self.record['decisions']]
        titles = [d['title'] for d in self.record['decisions']]
        for item in open_items['rows']:
            self.assertNotIn(item['item'], ids + titles)

    def test_other_sections_and_the_preamble_are_background(self):
        self.assertEqual([s['title'] for s in self.record['sections']],
                         ['0. What the numbers rest on', 'Where the reasoning is'])
        self.assertEqual([b['type'] for b in self.record['preamble']], ['p', 'table'])

    def test_a_record_without_decisions_has_none(self):
        record = decision_record.parse('# Notes\n\nNothing decided.\n')
        self.assertEqual((record['decisions'], record['not_decided'], record['sections']), ([], None, []))

    def test_a_duplicate_identifier_and_a_second_open_table_are_refused(self):
        with self.assertRaisesRegex(ValueError, r'record\.md:5: duplicate decision id DD-001'):
            decision_record.parse('## DD-001 A\n\nx\n\n## DD-001 B\n', source='record.md')
        with self.assertRaisesRegex(ValueError, 'second not-decided section'):
            decision_record.parse('## Not decided\n\n## Not decided\n', source='record.md')


class OwnerStatementsTest(unittest.TestCase):

    def setUp(self):
        self.model = owner_statements.parse(STATEMENTS, source='later.md')

    def test_every_numbered_row_is_one_statement_with_its_effect(self):
        self.assertEqual([r['number'] for r in self.model['rows']], ['1', '2', '3'])
        self.assertEqual(self.model['rows'][1]['statement'], [['"USB power is enough."', '']])
        self.assertEqual(self.model['rows'][2]['effect'],
                         [['Manufacturing; closes the ', ''], ['board thickness', 'c'], [' question', '']])
        self.assertEqual((self.model['statement_label'], self.model['effect_label']),
                         ('Statement (owner)', 'Replaces or adds'))
        self.assertEqual(self.model['title'], 'Owner statements made later')

    def test_text_after_the_table_is_kept_apart_and_is_not_a_statement(self):
        self.assertEqual([b['type'] for b in self.model['after']], ['p', 'list'])
        self.assertEqual([b['type'] for b in self.model['intro']], ['p'])
        self.assertNotIn('16 mA', ' '.join(markdown_blocks.text_of(r['statement']) for r in self.model['rows']))

    def test_a_file_without_the_table_has_no_statements(self):
        model = owner_statements.parse('# Notes\n\n| a | b |\n|---|---|\n| 1 | 2 |\n')
        self.assertEqual(model['rows'], [])

    def test_a_missing_or_repeated_number_is_refused(self):
        head = '| # | Statement | Effect |\n|---|---|---|\n'
        with self.assertRaisesRegex(ValueError, 'needs a number and a statement'):
            owner_statements.parse(head + '|  | words | x |\n', source='later.md')
        with self.assertRaisesRegex(ValueError, 'statement number 1 is used twice'):
            owner_statements.parse(head + '| 1 | a | x |\n| 1 | b | y |\n', source='later.md')


class SpecLinksTest(unittest.TestCase):

    def test_a_decision_is_cited_only_through_source_ref(self):
        rows = [row('R-1', ['REF-A', 'DD-001']), row('R-2', ['DD-002', 'DD-001', 'DD-002']),
                row('R-3', ['REF-A'], rationale='see DD-001'), row('R-4', ['DD-0011'])]
        links = spec_links.decision_links(rows, ['DD-001', 'DD-002'])
        self.assertEqual(links, {'R-1': ['DD-001'], 'R-2': ['DD-002', 'DD-001'], 'R-3': [], 'R-4': []})
        self.assertEqual(spec_links.reverse(links), {'DD-001': ['R-1', 'R-2'], 'DD-002': ['R-2']})

    def test_a_bound_file_is_cited_through_the_reference_whose_path_ends_in_its_name(self):
        references = [{'id': 'REF-DD', 'path': 'spec/decisions/record-r1.md'},
                      {'id': 'REF-X', 'path': 'spec/other/xrecord-r1.md'},
                      {'id': 'REF-W', 'path': 'spec\\decisions\\record-r1.md'}, {'id': 'REF-N', 'path': ''}]
        self.assertEqual(spec_links.document_refs(references, 'record-r1.md'), ['REF-DD', 'REF-W'])
        self.assertEqual(spec_links.document_refs(references, ''), [])
        rows = [row('R-1', ['REF-DD']), row('R-2', ['REF-X']), row('R-3', ['DD-001', 'REF-W'])]
        self.assertEqual(spec_links.record_links(rows, ['REF-DD', 'REF-W']), ['R-1', 'R-3'])

    def test_statement_numbers_are_read_literally_from_the_row_text(self):
        cases = {'Owner (addendum 2): "USB power is enough."': ['2'],
                 'fixed (addendum 12 and 15). In 4 layers': ['12', '15'],
                 'confirmed by statements 1 to 3 of the list': ['1', '2', '3'],
                 '(DD-006; addendum 9) 12-way, 1.00 mm': ['9'],
                 'Addendum 4: 0.1 mV is the worst': ['4'],
                 'statement 2, 3 and 5 hold': ['2', '3', '5'],
                 'no citation: 12 conductors, 50 mm, addendums': [],
                 'addendum 10) ... (addendum 11) ... addendum 10': ['10', '11']}
        for text, expected in cases.items():
            self.assertEqual(spec_links.cited_numbers(text), expected, text)

    def test_statement_links_use_statement_rationale_and_supersession_reason_only(self):
        rows = [row('R-1', rationale='Owner (addendum 2).'),
                row('R-2', statement='As statement 1 says.'),
                row('R-3', superseded={'reason': 'addendum 3: replaced'}),
                row('R-4', rationale='addendum 9 does not exist in the list'),
                row('R-5', ['REF-ADD'])]
        links = spec_links.statement_links(rows, ['1', '2', '3'])
        self.assertEqual(links, {'R-1': ['2'], 'R-2': ['1'], 'R-3': ['3'], 'R-4': [], 'R-5': []})
        self.assertIn('not an approved trace', spec_links.STATEMENT_BASIS)


if __name__ == '__main__':
    unittest.main()
