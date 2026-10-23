"""Tests for the spec reader.

Two things are being defended here.

The reader must accept the specs we write -- that is the easy half.  The half
that matters is that it *refuses* everything outside its dialect.  A YAML reader
that guesses produces a document that parses into something other than what it
says, and every check downstream would then faithfully agree with a wrong
intent.  So most of this file is refusals: one case each, each asserting the
reason, so that a dialect that quietly widened would fail here.
"""
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.ir import spec as spec_module

BOARDS = Path(__file__).resolve().parents[1] / 'boards'

BASE = '''project: blink
components:
  - ref: R1
    value: 470R
    mpn: RC0805
nets:
  - name: A
    terminals: [R1.1]
'''


class ShippedSpecTest(unittest.TestCase):
    """The acceptance spec must load, and must still be the thing we think."""

    def test_the_acceptance_spec_loads(self):
        loaded = spec_module.load_spec(BOARDS / 'blink.yaml')
        self.assertEqual(loaded['project'], 'blink')
        self.assertEqual(loaded['paper'], 'A4')
        self.assertEqual(loaded['seed'], 0)
        self.assertEqual(len(loaded['components']), 6)
        self.assertEqual(len(loaded['nets']), 4)
        self.assertEqual(spec_module.spec_summary(loaded)['terminal_count'], 13)
        self.assertEqual(loaded['path'], str(BOARDS / 'blink.yaml'))

    def test_no_private_keys_leak_into_the_result(self):
        # Validation must not decorate the document it is checking.
        loaded = spec_module.load_spec(BOARDS / 'blink.yaml')
        self.assertEqual([key for key in loaded if key.startswith('_')], [])

    def test_the_spec_names_no_kicad_symbol(self):
        # The milestone's first acceptance clause is that resolution needs no
        # hand-supplied lib_id.  That is only a real test while the spec has none.
        text = (BOARDS / 'blink.yaml').read_text(encoding='utf-8')
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith('#'):
                continue
            self.assertNotIn('symbol:', stripped)

    def test_the_mpn_map_is_read_by_the_same_grammar(self):
        # The map is a YAML document too, and the grammar lives in one place.
        text = (BOARDS / 'mpn-map.yaml').read_text(encoding='utf-8')
        mapping = spec_module.parse_document(text, source='mpn-map.yaml')
        self.assertEqual(mapping['LM7805'], 'Regulator_Linear:LM7805_TO220')
        self.assertEqual(len(mapping), 6)

    def test_a_document_is_not_validated_as_a_spec(self):
        # parse_document imposes no schema; parse_spec does.  Same text, two jobs.
        # The refusal here is the schema's own vocabulary, not a grammar complaint --
        # which is the point: the MPN map is a valid document and an invalid spec.
        text = (BOARDS / 'mpn-map.yaml').read_text(encoding='utf-8')
        with self.assertRaises(spec_module.SpecError) as caught:
            spec_module.parse_spec(text, source='mpn-map.yaml')
        self.assertIn('unknown top-level key', str(caught.exception))
        self.assertIn('LM7805', str(caught.exception))


class ParseTest(unittest.TestCase):

    def test_scalars_keep_their_types(self):
        parsed = spec_module.parse_document(
            'a: 1\nb: 1.27\nc: true\nd: false\ne: null\nf: 100n\ng: "a b"\n'
            'h: [1, two, "three four"]\n', source='t')
        self.assertEqual(parsed['a'], 1)
        self.assertEqual(parsed['b'], 1.27)
        self.assertIs(parsed['c'], True)
        self.assertIs(parsed['d'], False)
        self.assertIsNone(parsed['e'])
        self.assertEqual(parsed['f'], '100n')
        self.assertEqual(parsed['g'], 'a b')
        self.assertEqual(parsed['h'], [1, 'two', 'three four'])

    def test_nested_blocks_and_comments(self):
        parsed = spec_module.parse_spec(
            '# leading comment\n'
            'project: p   # trailing comment\n'
            'components:\n'
            '  - ref: R1\n'
            '    value: 470R   # not a # in a value\n'
            '    mpn: X\n'
            'nets:\n'
            '  - name: A\n'
            '    terminals:\n'
            '      - R1.1\n', source='t')
        self.assertEqual(parsed['project'], 'p')
        self.assertEqual(parsed['components'][0]['value'], '470R')
        self.assertEqual(parsed['nets'][0]['terminals'], ['R1.1'])

    def test_defaults_are_applied(self):
        parsed = spec_module.parse_spec(BASE, source='t')
        self.assertEqual(parsed['paper'], 'A4')
        self.assertEqual(parsed['seed'], 0)
        self.assertEqual(parsed['mpn_map'], 'mpn-map.yaml')

    def test_summary_counts_without_quoting_content(self):
        parsed = spec_module.parse_spec(BASE, source='t')
        summary = spec_module.spec_summary(parsed)
        self.assertEqual(summary['component_count'], 1)
        self.assertEqual(summary['net_count'], 1)
        self.assertEqual(summary['terminal_count'], 1)
        self.assertNotIn('components', summary)

    def test_a_missing_file_is_a_spec_error(self):
        with self.assertRaises(spec_module.SpecError):
            spec_module.load_spec(Path(tempfile.gettempdir()) / 'no-such-spec.yaml')


class FabnotesSpecTest(unittest.TestCase):
    """``fabnotes`` names the designer's notes, next to the spec.

    The notes are never generated by anything downstream -- a spec without the
    key has no notes, and that is the finding F9 reports, not a gap to fill in.
    """

    def test_the_acceptance_specs_notes_load_as_text(self):
        loaded = spec_module.load_spec(BOARDS / 'blink.yaml')
        notes = (BOARDS / 'blink-fab-notes.md').read_text(encoding='utf-8')
        self.assertEqual(loaded['fabnotes'], 'blink-fab-notes.md')
        self.assertEqual(loaded['fabnotes_text'], notes)

    def test_a_spec_without_the_key_has_no_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 's.yaml'
            path.write_text(BASE, encoding='utf-8')
            self.assertNotIn('fabnotes_text', spec_module.load_spec(path))

    def test_a_missing_notes_file_is_a_spec_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 's.yaml'
            path.write_text(BASE + 'fabnotes: nope.md\n', encoding='utf-8')
            with self.assertRaises(spec_module.SpecError) as caught:
                spec_module.load_spec(path)
            self.assertIn('nope.md', str(caught.exception))

    def test_the_key_names_a_file_not_a_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 's.yaml'
            path.write_text(BASE + 'fabnotes: 3\n', encoding='utf-8')
            with self.assertRaises(spec_module.SpecError):
                spec_module.load_spec(path)


class RefusalTest(unittest.TestCase):
    """One case per construct the dialect does not have.  Each names its reason."""

    CASES = [
        ('tab indentation', 'project: p\n\tcomponents: []\n', 'tab indentation'),
        ('document marker', '---\nproject: p\n', 'document markers'),
        ('anchor', 'project: p\ncomponents: &x\n  - ref: R1\n', 'anchors'),
        ('block scalar', 'project: |\n  p\n', 'block scalars'),
        ('flow mapping', 'project: {a: b}\n', 'flow mappings'),
        ('tag', 'project: !foo p\n', 'tags'),
        ('merge key', 'project: p\ncomponents:\n  <<: x\n', 'merge keys'),
        ('unterminated flow sequence', 'project: p\ncomponents: [R1\n', 'unterminated'),
        ('duplicate key', 'project: p\nproject: q\n', 'duplicate key'),
        ('indented document', '  project: p\n', 'must start in column 0'),
        ('empty document', '# only a comment\n', 'the spec is empty'),
        ('unknown top-level key', 'project: p\ncomponents: []\nwidgets: 1\n',
         'unknown top-level key'),
        ('missing project', 'components: []\nnets: []\n', 'project is required'),
        ('empty components', 'project: p\ncomponents: []\nnets: []\n',
         'components must be a non-empty list'),
        ('a nested block that is only a flow sequence',
         'project: p\ncomponents:\n  []\n', 'expected "key: value" or a "-" item'),
        ('component without a selector',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\nnets:\n  - name: A\n'
         '    terminals: [R1.1]\n', 'one of symbol, mpn or hint'),
        ('unknown component key',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\n    mpn: m\n'
         '    colour: red\nnets:\n  - name: A\n    terminals: [R1.1]\n',
         'unknown key(s) on a component'),
        ('duplicate ref',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\n    mpn: m\n'
         '  - ref: R1\n    value: w\n    mpn: m\nnets:\n  - name: A\n'
         '    terminals: [R1.1]\n', 'duplicate component ref'),
        ('bad rotate',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\n    mpn: m\n'
         '    rotate: 45\nnets:\n  - name: A\n    terminals: [R1.1]\n',
         'must be 0, 90, 180 or 270'),
        ('near an undeclared component',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\n    mpn: m\n'
         '    near: U9\nnets:\n  - name: A\n    terminals: [R1.1]\n',
         'names a component that is not declared'),
        ('terminal on an undeclared component', BASE.replace('R1.1', 'U9.1'),
         'names a component that is not declared'),
        ('a slash in a net name', BASE.replace('name: A', 'name: A/B'),
         'must hold only letters'),
        ('duplicate net name',
         'project: p\ncomponents:\n  - ref: R1\n    value: v\n    mpn: m\n'
         'nets:\n  - name: A\n    terminals: [R1.1]\n  - name: A\n'
         '    terminals: [R1.1]\n', 'duplicate net name'),
        ('empty net terminals', BASE.replace('terminals: [R1.1]', 'terminals: []'),
         'terminals must be a non-empty list'),
        ('a terminal that is not REF.PIN', BASE.replace('R1.1', 'R1'),
         'must be "REF.PIN"'),
        ('ragged indentation',
         'project: p\ncomponents:\n  - ref: R1\n      value: v\n', 'indentation'),
    ]

    def test_every_refusal_names_its_reason(self):
        for name, text, expected in self.CASES:
            with self.subTest(case=name):
                with self.assertRaises(spec_module.SpecError) as caught:
                    spec_module.parse_spec(text, source='case.yaml')
                self.assertIn(expected, str(caught.exception))

    def test_the_refusal_matrix_is_not_vacuous(self):
        # If BASE ever stopped parsing, most cases above would "pass" for the
        # wrong reason -- they are built by mutating it.
        spec_module.parse_spec(BASE, source='t')


if __name__ == '__main__':
    unittest.main()
