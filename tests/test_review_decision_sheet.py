"""The decision-sheet reader of the workbench page, on synthetic Markdown."""
import unittest

from kicad_fusion.review import decision_sheet

SHEET = '''# Decision sheet

Intro | with a pipe that is not a table.

## A. First sitting

Some words first.

| # | Question | Why it matters | Unblocks |
|---|---|:--|---|
| 1 | Is it **noise** or the *largest* error? | Factor of three. | PER-001, 003 |
| 2 | Quantity ___ , cost ___ ? | Constraints \\| budget. | PRJ-002 |

### A note with another table

| a | b |
|---|---|
| 9 | not a question |

## B. Every row

| # | Question | Why it matters | Unblocks |
|---|---|---|---|
| 7 | Later table | ignored | X |
'''


class FirstQuestionsTest(unittest.TestCase):

    def test_the_first_table_of_section_a_is_read_by_header_name(self):
        rows = decision_sheet.first_questions(SHEET, source='sheet.md')
        self.assertEqual(rows, [
            {'number': '1', 'question': 'Is it noise or the largest error?',
             'why': 'Factor of three.', 'unblocks': 'PER-001, 003'},
            {'number': '2', 'question': 'Quantity ___ , cost ___ ?',
             'why': 'Constraints | budget.', 'unblocks': 'PRJ-002'}])

    def test_columns_may_come_in_another_order(self):
        text = ('## A. First\n\n| Unblocks | # | Why it matters | Question |\n|---|---|---|---|\n'
                '| U | 3 | W | Q |\n')
        self.assertEqual(decision_sheet.first_questions(text),
                         [{'number': '3', 'question': 'Q', 'why': 'W', 'unblocks': 'U'}])

    def test_a_sheet_without_the_section_has_no_questions(self):
        self.assertEqual(decision_sheet.first_questions('# Sheet\n\n## B. Rows\n\n| # |\n|---|\n'), [])

    def test_a_section_without_a_table_has_no_questions(self):
        self.assertEqual(decision_sheet.first_questions('## A. First\n\nNothing yet.\n\n## B. x\n'
                                                        '| # | Question |\n'), [])

    def test_a_row_with_a_missing_cell_is_refused(self):
        text = SHEET.replace('| 1 | Is it **noise** or the *largest* error? | Factor of three. |'
                             ' PER-001, 003 |', '| 1 | Question only |')
        with self.assertRaises(ValueError) as caught:
            decision_sheet.first_questions(text, source='sheet.md')
        self.assertIn('sheet.md:11', str(caught.exception))
        self.assertIn('2 cells', str(caught.exception))

    def test_a_missing_column_is_refused(self):
        text = '## A. First\n\n| # | Question | Unblocks |\n|---|---|---|\n| 1 | Q | U |\n'
        with self.assertRaises(ValueError) as caught:
            decision_sheet.first_questions(text)
        self.assertIn("'why it matters'", str(caught.exception))

    def test_a_table_without_a_delimiter_row_is_refused(self):
        text = '## A. First\n\n| # | Question | Why it matters | Unblocks |\n| 1 | Q | W | U |\n'
        with self.assertRaises(ValueError) as caught:
            decision_sheet.first_questions(text)
        self.assertIn('delimiter', str(caught.exception))

    def test_an_empty_question_is_refused(self):
        text = '## A. First\n\n| # | Question | Why it matters | Unblocks |\n|---|---|---|---|\n| 1 |  | W | U |\n'
        with self.assertRaises(ValueError):
            decision_sheet.first_questions(text)


if __name__ == '__main__':
    unittest.main()
