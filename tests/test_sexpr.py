"""Unit tests for the s-expression reader and writer."""
import unittest

from kicad_fusion.ir.sexpr import (
    Node, Q, SExprError, atoms, child, children, dumps, parse, parse_all, value,
)


class ParseTest(unittest.TestCase):

    def test_bare_atoms(self):
        node = parse('(version 20250114)')
        self.assertEqual(node.tag, 'version')
        self.assertEqual(node[1], '20250114')
        self.assertNotIsInstance(node[1], Q)

    def test_quoted_string_is_a_Q(self):
        node = parse('(generator "eeschema")')
        self.assertEqual(node[1], 'eeschema')
        self.assertIsInstance(node[1], Q)

    def test_quoted_and_bare_atoms_compare_equal(self):
        # The distinction only matters to the writer, so lookups must not care.
        self.assertEqual(parse('(a "x")')[1], parse('(a x)')[1])

    def test_nesting(self):
        node = parse('(symbol "Device:R" (property "Reference" "R"))')
        self.assertEqual(node.tag, 'symbol')
        prop = child(node, 'property')
        self.assertEqual(prop[1], 'Reference')
        self.assertEqual(prop[2], 'R')

    def test_escaped_quote_inside_a_value(self):
        # The case the old seventeen-line parser could not handle.
        node = parse(r'(property "Value" "10k 1% \"A\"")')
        self.assertEqual(node[2], '10k 1% "A"')

    def test_escaped_backslash_and_newline(self):
        node = parse(r'(t "a\\b\nc")')
        self.assertEqual(node[1], 'a\\b\nc')

    def test_empty_node(self):
        node = parse('(empty)')
        self.assertEqual(node.tag, 'empty')
        self.assertEqual(len(node), 1)

    def test_parse_all_returns_every_expression(self):
        found = parse_all('(a 1) (b 2)')
        self.assertEqual([n.tag for n in found], ['a', 'b'])

    def test_whitespace_only_is_no_expressions(self):
        self.assertEqual(parse_all('  \n\t '), [])

    def test_byte_order_mark_is_ignored(self):
        self.assertEqual(parse('﻿(a 1)').tag, 'a')

    def test_parse_rejects_multiple_roots(self):
        with self.assertRaises(SExprError):
            parse('(a) (b)')

    def test_parse_rejects_empty_input(self):
        with self.assertRaises(SExprError):
            parse('   ')

    def test_unterminated_list_is_an_error(self):
        with self.assertRaises(SExprError):
            parse('(a (b)')

    def test_unterminated_string_is_an_error(self):
        with self.assertRaises(SExprError):
            parse('(a "b')

    def test_unterminated_escape_is_an_error(self):
        with self.assertRaises(SExprError):
            parse('(a "b\\')

    def test_unexpected_close_paren_is_an_error(self):
        with self.assertRaises(SExprError):
            parse(')')

    def test_tab_and_newline_are_separators(self):
        node = parse('(at\t0\n3.81\r\n270)')
        self.assertEqual(atoms(node), ['0', '3.81', '270'])


class WriteTest(unittest.TestCase):

    def test_writes_quoted_as_quoted_and_bare_as_bare(self):
        node = Node(['symbol', Q('Device:R')])
        self.assertEqual(dumps(node), '(symbol "Device:R")')

    def test_escapes_are_restored(self):
        node = Node(['t', Q('a"b\\c\nd')])
        self.assertEqual(dumps(node), '(t "a\\"b\\\\c\\nd")')

    def test_nested_goes_on_its_own_line(self):
        node = Node(['a', '1', Node(['b', '2'])])
        self.assertEqual(dumps(node), '(a 1\n\t(b 2)\n)')

    def test_idempotent_reparse(self):
        source = '(symbol "Device:R" (pin passive line (at 0 3.81 270) (length 1.27)))'
        once = parse(source)
        twice = parse(dumps(once))
        self.assertEqual(once, twice)

    def test_leaves_after_a_nested_node_stay_nested(self):
        # Order must survive: a bare atom after a sublist cannot be pulled back
        # onto the opening line.
        node = Node(['a', Node(['b']), 'c'])
        self.assertEqual(parse(dumps(node)), node)


class HelperTest(unittest.TestCase):

    def test_children_filters_by_tag(self):
        node = parse('(r (p 1) (q 2) (p 3))')
        self.assertEqual([c[1] for c in children(node, 'p')], ['1', '3'])

    def test_child_returns_first_match(self):
        node = parse('(r (p 1) (p 2))')
        self.assertEqual(child(node, 'p')[1], '1')

    def test_child_returns_none_when_absent(self):
        self.assertIsNone(child(parse('(r)'), 'p'))

    def test_atoms_excludes_the_tag(self):
        self.assertEqual(atoms(parse('(at 0 3.81 270)')), ['0', '3.81', '270'])

    def test_atoms_skips_nodes(self):
        self.assertEqual(atoms(parse('(r 1 (x) 2)')), ['1', '2'])

    def test_value_reads_first_argument_of_a_child(self):
        node = parse('(pin passive line (at 0 3.81 270) (length 1.27))')
        self.assertEqual(value(node, 'at'), '0')
        self.assertEqual(value(node, 'length'), '1.27')

    def test_value_returns_default_when_absent(self):
        self.assertEqual(value(parse('(at 0 1)'), 'nope', 'fallback'), 'fallback')

    def test_empty_node_has_no_tag(self):
        self.assertIsNone(Node().tag)


if __name__ == '__main__':
    unittest.main()
