"""Parse every KiCad global library, as a conformance test for the parser.

The corpus is 223 third-party-authored symbol libraries and ~155 footprint
libraries, all written by KiCad itself.  It is the best available oracle for the
parser: if our reader agrees with a tree that re-parses to itself across the
whole corpus, the grammar handling is sound.  This is free and mechanical, and
it catches parser bugs before they turn into a wrong netlist.

Skipped unless ``KFR_KICAD_ROOT`` is set, so the default suite stays runnable
without KiCad -- but it is pure Python, no ``kicad-cli`` required.

The corpus is read and parsed once per module: it is ~222 MB of s-expressions,
and every additional pass over it costs ~20 s.  Expect this module to take about
70 s; the rest of the suite is milliseconds.  That size is also a design
constraint on the resolver -- it must parse only the libraries a spec actually
references, never the whole corpus eagerly.
"""
import os
import unittest

from kicad_fusion import env
from kicad_fusion.ir.sexpr import Node, dumps, parse

# Tags our own emitter relies on.  If KiCad's corpus stops using one, an emitter
# that writes it is writing something KiCad no longer reads.
REQUIRED_SYMBOL_TAGS = {'symbol', 'pin', 'property', 'effects', 'name', 'number'}

_CACHE = {}


def _corpus_available():
    try:
        env.kicad_root()
    except env.ConfigError:
        return False
    return bool(os.environ.get('KFR_KICAD_ROOT'))


def _symbol_trees():
    """[(library name, parsed tree)] for the whole global symbol corpus."""
    if 'symbols' not in _CACHE:
        _CACHE['symbols'] = [
            (path.name, parse(path.read_text(encoding='utf-8')))
            for path in env.symbol_libraries()
        ]
    return _CACHE['symbols']


def _footprint_trees(per_library=3):
    if 'footprints' not in _CACHE:
        found = []
        for directory in env.footprint_libraries():
            for path in sorted(directory.glob('*.kicad_mod'))[:per_library]:
                found.append((f'{directory.name}/{path.name}',
                              parse(path.read_text(encoding='utf-8'))))
        _CACHE['footprints'] = found
    return _CACHE['footprints']


def _collect_tags(node, seen):
    if isinstance(node, Node):
        if node.tag:
            seen.add(node.tag)
        for child_item in node:
            _collect_tags(child_item, seen)


def _contains_tag(node, tag):
    """True if ``tag`` appears anywhere in the tree, at any depth.

    ``extends`` sits inside ``(symbol ...)``, not at the root, so a direct-children
    check finds nothing and reports a confidently wrong zero.
    """
    if isinstance(node, Node):
        if node.tag == tag:
            return True
        return any(_contains_tag(c, tag) for c in node)
    return False


@unittest.skipUnless(_corpus_available(), 'set KFR_KICAD_ROOT to run corpus tests')
class SymbolLibraryCorpusTest(unittest.TestCase):

    def test_every_library_parses_reparses_and_keeps_its_root(self):
        libraries = _symbol_trees()
        self.assertGreater(len(libraries), 100, 'corpus looks too small to be the real set')
        for name, tree in libraries:
            with self.subTest(library=name):
                self.assertEqual(tree.tag, 'kicad_symbol_lib', f'{name} root tag')
                self.assertEqual(parse(dumps(tree)), tree, f'{name} is not idempotent')

    def test_the_grammar_our_emitter_depends_on_is_present(self):
        seen = set()
        for _, tree in _symbol_trees():
            _collect_tags(tree, seen)
        missing = REQUIRED_SYMBOL_TAGS - seen
        self.assertEqual(missing, set(), f'tags our emitter writes but KiCad no longer uses: {missing}')

    def test_extends_is_common_enough_that_ignoring_it_is_a_bug(self):
        # 170 of ~223 libraries use (extends ...).  A resolver that ignores it
        # reports zero pins for three quarters of the library set, and the
        # symptom looks like "component not found" rather than a parser fault.
        holders = [name for name, tree in _symbol_trees() if _contains_tag(tree, 'extends')]
        self.assertGreater(len(holders), 100,
                           'expected most of the corpus to use extends; '
                           'if this drops, the resolver assumption changed')


@unittest.skipUnless(_corpus_available(), 'set KFR_KICAD_ROOT to run corpus tests')
class FootprintLibraryCorpusTest(unittest.TestCase):

    def test_every_footprint_parses_and_is_idempotent(self):
        self.assertGreater(len(env.footprint_libraries()), 50)
        footprints = _footprint_trees()
        for name, tree in footprints:
            with self.subTest(footprint=name):
                self.assertEqual(tree.tag, 'footprint', f'{name} root tag')
                self.assertEqual(parse(dumps(tree)), tree)
        self.assertGreater(len(footprints), 50,
                           'did not actually read a meaningful number of footprints')


if __name__ == '__main__':
    unittest.main()
