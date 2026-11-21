"""The literal requirement-to-design link of the workbench page."""
import unittest

from kicad_fusion.review import requirement_links


def row(ident, statement, *criteria):
    return {'id': ident, 'statement': statement,
            'criteria': [{'criterion': text} for text in criteria]}


ROWS = [
    row('A', 'Connector J1 carries the signal to U$1.'),
    row('B', 'Pins of J10 and XJ1 and J1_A are not J-one.'),
    row('C', 'The supply is filtered.', 'measure at R2, then at J1'),
    row('D', 'Nothing is named here.'),
    row('E', 'J1, (R2) and R2/J1; also Q9 which is not in the design.'),
]
REFERENCES = ['J1', 'J10', 'R2', 'U$1', 'J1', '', None]


class NamedElementsTest(unittest.TestCase):

    def setUp(self):
        self.named = requirement_links.named_elements(ROWS, REFERENCES)

    def test_every_row_has_an_entry_in_row_order(self):
        self.assertEqual(list(self.named), ['A', 'B', 'C', 'D', 'E'])

    def test_a_literal_reference_is_found_including_one_with_a_dollar(self):
        self.assertEqual(self.named['A'], [{'reference': 'J1', 'fields': ['statement']},
                                           {'reference': 'U$1', 'fields': ['statement']}])

    def test_a_reference_does_not_match_inside_a_longer_name(self):
        self.assertEqual(self.named['B'], [{'reference': 'J10', 'fields': ['statement']}])

    def test_a_criterion_only_match_says_so(self):
        self.assertEqual(self.named['C'], [{'reference': 'J1', 'fields': ['criterion']},
                                           {'reference': 'R2', 'fields': ['criterion']}])

    def test_a_row_that_names_nothing_links_to_nothing(self):
        self.assertEqual(self.named['D'], [])

    def test_punctuation_bounds_a_reference_and_unknown_names_are_ignored(self):
        self.assertEqual([e['reference'] for e in self.named['E']], ['J1', 'R2'])

    def test_the_reverse_index_lists_requirements_per_reference(self):
        self.assertEqual(requirement_links.reverse_index(self.named),
                         {'J1': ['A', 'C', 'E'], 'U$1': ['A'], 'J10': ['B'], 'R2': ['C', 'E']})

    def test_no_references_means_no_links(self):
        self.assertEqual(requirement_links.named_elements(ROWS, []),
                         {r['id']: [] for r in ROWS})


if __name__ == '__main__':
    unittest.main()
