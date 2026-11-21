"""Tests for the opt-in flow grammar of the spec reader.

``tests/test_spec.py`` defends the closed dialect and its refusals; nothing here
loosens it.  This file defends the second, opt-in reading used for documents the
package only displays: every construct it accepts is checked against the value
it must produce, every construct it still refuses is checked for its reason, and
the default reading is shown to refuse exactly what it refused before.
"""
import unittest

from kicad_fusion.ir import spec as spec_module


def read(text, notes=None):
    return spec_module.parse_document(text, source='doc.yaml', flow=True, notes=notes)


class FlowGrammarTest(unittest.TestCase):

    def test_a_flow_mapping_is_a_mapping(self):
        self.assertEqual(read('row: {id: A-1, value: 5, ok: true, none: null}\n'),
                         {'row': {'id': 'A-1', 'value': 5, 'ok': True, 'none': None}})

    def test_mappings_and_sequences_nest(self):
        document = read('row: {a: {b: [1, {c: [x, y]}], d: {}}, e: []}\n')
        self.assertEqual(document, {'row': {'a': {'b': [1, {'c': ['x', 'y']}], 'd': {}},
                                            'e': []}})

    def test_a_sequence_item_may_be_a_flow_mapping(self):
        document = read('rows:\n  - {id: A, n: 1}\n  - {id: B, n: 2}\n  - [1, [2, 3]]\n')
        self.assertEqual(document, {'rows': [{'id': 'A', 'n': 1}, {'id': 'B', 'n': 2},
                                             [1, [2, 3]]]})

    def test_a_flow_collection_continues_until_its_brackets_balance(self):
        document = read('rows:\n'
                        '  - {n: 1, name: first,\n'
                        '     note: "second line", list: [a,\n'
                        '       b]}\n'
                        'after: 2\n')
        self.assertEqual(document, {'rows': [{'n': 1, 'name': 'first', 'note': 'second line',
                                              'list': ['a', 'b']}], 'after': 2})

    def test_quoted_text_keeps_its_punctuation(self):
        document = read('row: {a: "x, y: {z} [w] # not a comment", b: \'it\'\'s: fine, yes\'}\n')
        self.assertEqual(document, {'row': {'a': 'x, y: {z} [w] # not a comment',
                                            'b': "it's: fine, yes"}})

    def test_a_backslash_escapes_a_quote_inside_double_quotes(self):
        document = read('row: {a: "say \\"no: never\\", then", b: 1}\n'
                        'items:\n  - "a \\"b: c\\" d"\n')
        self.assertEqual(document, {'row': {'a': 'say "no: never", then', 'b': 1},
                                    'items': ['a "b: c" d']})

    def test_an_apostrophe_inside_a_plain_word_is_a_letter(self):
        document = read("note: the owner's mark   # a comment\nrow: {who: owner's, n: 1}\n")
        self.assertEqual(document, {'note': "the owner's mark", 'row': {'who': "owner's", 'n': 1}})

    def test_a_comment_after_a_flow_collection_is_dropped(self):
        self.assertEqual(read('row: {a: 1}   # trailing\nlist: [1, 2] # more\n'),
                         {'row': {'a': 1}, 'list': [1, 2]})

    def test_a_plain_value_may_carry_a_colon_without_a_space(self):
        self.assertEqual(read('row: {url: http://example.invalid/a, ratio: 9/10}\n'),
                         {'row': {'url': 'http://example.invalid/a', 'ratio': '9/10'}})

    def test_a_quoted_flow_key_is_unquoted(self):
        self.assertEqual(read('row: {"a b": 1}\n'), {'row': {'a b': 1}})

    def test_block_structure_is_read_as_before(self):
        text = 'project: demo\nitems:\n  - ref: R1\n    value: 470R\n  - plain\n'
        self.assertEqual(read(text), spec_module.parse_document(text))

    def test_an_entry_without_a_value_is_a_null_key_and_is_reported(self):
        notes = []
        document = read('rows:\n  - {id: A, lead: one thing, another thing}\n', notes)
        self.assertEqual(document, {'rows': [{'id': 'A', 'lead': 'one thing',
                                              'another thing': None}]})
        self.assertEqual(len(notes), 1)
        self.assertIn('doc.yaml:2', notes[0])
        self.assertIn("'another thing'", notes[0])

    def test_a_clean_document_reports_nothing(self):
        notes = []
        read('row: {a: 1, b: [2, 3]}\n', notes)
        self.assertEqual(notes, [])


class FlowRefusalTest(unittest.TestCase):

    def refused(self, text, reason):
        with self.assertRaises(spec_module.SpecError) as caught:
            read(text)
        self.assertIn(reason, str(caught.exception))
        self.assertIn('doc.yaml', str(caught.exception))

    def test_a_duplicate_flow_key(self):
        self.refused('row: {a: 1, a: 2}\n', "duplicate key 'a'")

    def test_a_duplicate_key_against_a_null_key(self):
        self.refused('row: {a, a: 2}\n', "duplicate key 'a'")

    def test_a_collection_that_never_closes(self):
        self.refused('row: {a: 1,\n  b: 2\nnext: 3\n', 'unterminated flow collection')

    def test_the_unterminated_collection_names_its_first_line(self):
        with self.assertRaises(spec_module.SpecError) as caught:
            read('ok: 1\nrow: {a: [1, 2\n')
        self.assertIn('doc.yaml:2', str(caught.exception))

    def test_a_string_that_never_closes(self):
        self.refused('row: {a: "open, b: 2}\n', 'unterminated string')

    def test_an_empty_entry(self):
        self.refused('row: {a: 1, , b: 2}\n', 'empty entry')
        self.refused('row: [1, , 2]\n', 'empty entry')

    def test_a_trailing_comma(self):
        self.refused('row: [1, 2, ]\n', 'empty entry')

    def test_a_key_with_nothing_after_its_colon(self):
        self.refused('row: {a: , b: 2}\n', "'a' has no value")

    def test_mismatched_brackets(self):
        self.refused('row: {a: [1, 2}]\n', 'malformed flow collection')

    def test_text_after_the_closing_bracket(self):
        self.refused('row: {a: 1} tail\n', 'malformed flow collection')

    def test_a_second_colon_inside_a_plain_flow_value(self):
        self.refused('row: {a: b: c}\n', "unexpected ':'")

    def test_anchors_tags_and_block_scalars_stay_refused(self):
        self.refused('row: {a: &x 1}\n', 'anchors and aliases')
        self.refused('row: {a: *x}\n', 'anchors and aliases')
        self.refused('row: {a: !!str 1}\n', 'tags')
        self.refused('row: [|]\n', 'block scalars')
        self.refused('a: |\n  text\n', 'block scalars')

    def test_a_collection_as_a_key(self):
        self.refused('row: {[a]: 1}\n', 'unsupported flow mapping key')

    def test_merge_keys_duplicate_block_keys_and_tabs_stay_refused(self):
        self.refused('a:\n  <<: {b: 1}\n', 'merge keys')
        self.refused('a: 1\na: 2\n', "duplicate key 'a'")
        self.refused('a:\n\tb: 1\n', 'tab indentation')

    def test_document_markers_stay_refused(self):
        self.refused('---\na: 1\n', 'document markers')


class DefaultReadingUnchangedTest(unittest.TestCase):
    """Without the flag the reader refuses what it refused before."""

    def test_a_flow_mapping_is_still_refused(self):
        with self.assertRaises(spec_module.SpecError) as caught:
            spec_module.parse_document('row: {a: 1}\n', source='doc.yaml')
        self.assertIn('flow mappings are not supported', str(caught.exception))

    def test_a_nested_flow_sequence_is_still_a_flat_scalar_list(self):
        # The closed dialect reads [a, b] of scalars only; a multi-line one is refused.
        with self.assertRaises(spec_module.SpecError):
            spec_module.parse_document('row: [a,\n  b]\n', source='doc.yaml')

    def test_the_board_spec_reader_takes_no_flag(self):
        with self.assertRaises(spec_module.SpecError):
            spec_module.parse_spec('project: demo\ncomponents: {ref: R1}\n')


if __name__ == '__main__':
    unittest.main()
