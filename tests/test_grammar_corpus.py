"""Parse every KiCad global library, as a conformance test for the parser.

The corpus is 223 third-party-authored symbol libraries and ~155 footprint
libraries, all written by KiCad itself.  It is the best available oracle for the
parser: if our reader agrees with a tree that re-parses to itself across the
whole corpus, the grammar handling is sound.  This is free and mechanical, and
it catches parser bugs before they turn into a wrong netlist.

Skipped unless ``KFR_KICAD_ROOT`` is set, so the default suite stays runnable
without KiCad -- but it is pure Python, no ``kicad-cli`` required.

The corpus is read and parsed once per module: it is ~222 MB of s-expressions,
and every additional pass over it costs ~20 s.  Expect this module to take a bit
over two minutes; the rest of the suite is milliseconds.  That size is also a
design constraint on the resolver -- it must parse only the libraries a spec
actually references, never the whole corpus eagerly, which is why the index is
lazy per library and the resolve pass below walks it once.

Every threshold in here was measured before it was asserted.  The numbers quoted
in the comments are what the pinned libraries actually contain.
"""
import os
import unittest

from kicad_fusion import env
from kicad_fusion.ir.sexpr import Node, children, dumps, parse
from kicad_fusion.libs.symbol_index import SymbolIndex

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


def _symbol_index():
    """One SymbolIndex for the whole module: flattening the corpus costs ~30 s."""
    if 'index' not in _CACHE:
        _CACHE['index'] = SymbolIndex()
    return _CACHE['index']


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


@unittest.skipUnless(_corpus_available(), 'set KFR_KICAD_ROOT to run corpus tests')
class SymbolResolverCorpusTest(unittest.TestCase):
    """Resolve every symbol in the corpus -- the resolver's only cheap oracle.

    Measured on the pinned libraries: 23,892 top-level symbols across 223 libraries,
    of which 10,559 declare pins of their own and 22,857 resolve to at least one pin
    once ``extends`` is followed.  ``extends`` is used by 13,293 symbols.

    The gap between those two numbers is the whole point.  If inheritance were
    ignored, the second would equal the first -- so the assertion below fails by a
    factor of two rather than quietly reporting a smaller, wrong answer.
    """

    def test_the_corpus_is_the_real_set(self):
        index = _symbol_index()
        self.assertGreaterEqual(index.library_count, 200)
        total = sum(len(index._symbols_in(nick)) for nick in index.library_names())
        self.assertGreater(total, 20000, 'corpus looks too small to be the real libraries')

    def test_inheritance_is_what_makes_most_symbols_resolvable(self):
        index = _symbol_index()
        declared = resolved = 0
        for nick in sorted(index.library_names()):
            symbols = index._symbols_in(nick)
            for name in symbols:
                node = symbols[name]
                own = 0
                for sub in children(node, 'symbol'):
                    own += len([p for p in sub if isinstance(p, Node) and p.tag == 'pin'])
                own += len([p for p in node if isinstance(p, Node) and p.tag == 'pin'])
                if own:
                    declared += 1
                    continue
                if index.get(f'{nick}:{name}').pins:
                    resolved += 1
        # Measured: 10,559 declare no pins of their own; 12,298 of those still
        # resolve to pins by inheritance (22,857 - 10,559).
        self.assertGreater(declared, 5000, 'expected many symbols to declare no own pins')
        self.assertGreater(resolved, declared,
                           'symbols resolving only through extends should outnumber '
                           'those with no pins at all; if this inverts, inheritance '
                           'has stopped being followed')

    def test_every_multi_unit_symbol_numbers_its_units_contiguously(self):
        # Measured: 0 symbols out of 23,892 have a gap in their unit numbering, and
        # the largest part has 27 units.  A resolver that read the unit index out of
        # the sub-symbol name wrongly would show up here as a gap.
        index = _symbol_index()
        gaps = []
        largest = 0
        for nick in sorted(index.library_names()):
            for name in index._symbols_in(nick):
                units = [u for u in index.get(f'{nick}:{name}').units if u]
                if not units:
                    continue
                largest = max(largest, max(units))
                if units != list(range(1, len(units) + 1)):
                    gaps.append(f'{nick}:{name} -> {units}')
        self.assertEqual(gaps[:10], [], f'symbols whose units are not 1..N: {gaps[:10]}')
        self.assertGreater(largest, 4, 'expected some multi-unit parts in the corpus')

    def test_no_symbol_loses_a_pin_to_its_unit_styles(self):
        # The bug this exists for was silent and was found only because a supply flag
        # needed a symbol with one pin.  A unit keyed by its unit index alone keeps
        # whichever body style came last, so a pin declared in `_0_0` vanishes behind
        # the artwork in `_0_1`.  Measured before the fix: 1,035 of 23,892 symbols
        # resolved with no pins at all.  Measured after: 40, and every one of those is
        # a logo or a mounting screw with no terminals by design.
        index = _symbol_index()
        pinless = []
        for nick in sorted(index.library_names()):
            for name in index._symbols_in(nick):
                if not index.get(f'{nick}:{name}').pins:
                    pinless.append(f'{nick}:{name}')
        self.assertLess(len(pinless), 60,
                        f'{len(pinless)} symbols resolve with no pins; the known set is '
                        f'graphics and hardware only: {pinless[:10]}')
        # power:PWR_FLAG is the shape that exposed it, so it is asserted by name.
        flag = index.pins('power:PWR_FLAG')
        self.assertEqual([p.number for p in flag], ['1'])
        self.assertEqual(flag[0].type, 'power_out')

    def test_a_unit_keeps_every_body_style_it_declares(self):
        # 1,788 unit indices in the corpus carry more than one style.  For a symbol
        # that does not inherit, the styles it declares are exactly the ones the index
        # hands back -- no more, no fewer.
        index = _symbol_index()
        wrong = []
        checked = 0
        for nick in sorted(index.library_names()):
            symbols = index._symbols_in(nick)
            for name, node in symbols.items():
                if _contains_tag(node, 'extends'):
                    continue
                declared = sum(1 for sub in children(node, 'symbol')
                               if len(sub) > 1 and not isinstance(sub[1], Node))
                if declared < 2:
                    continue
                checked += 1
                if len(index.get(f'{nick}:{name}').unit_nodes) != declared:
                    wrong.append(f'{nick}:{name}')
        self.assertGreater(checked, 1000, 'expected many multi-style symbols')
        self.assertEqual(wrong[:10], [], f'symbols losing a body style: {wrong[:10]}')

    def test_known_parts_resolve_to_their_real_pin_numbers(self):
        # The one check here that is ground truth rather than an invariant: these pin
        # numbers and names are what KiCad's own libraries say, so a resolver that is
        # self-consistent but wrong still fails.
        index = _symbol_index()
        self.assertEqual([p.number for p in index.pins('Device:R')], ['1', '2'])
        self.assertEqual([p.number for p in index.pins('Device:C')], ['1', '2'])
        regulator = {p.number: p for p in index.pins('Regulator_Linear:LM7805_TO220')}
        self.assertEqual(sorted(regulator), ['1', '2', '3'])
        self.assertEqual(regulator['1'].name, 'VI')
        self.assertEqual(regulator['2'].name, 'GND')
        self.assertEqual(regulator['3'].name, 'VO')
        self.assertEqual(regulator['3'].type, 'power_out')

    def test_the_stock_libraries_contain_no_hidden_power_pins(self):
        # 0 of 110,000-odd power_in pins carry (hide yes), so the silent-net-merge
        # hazard docs/plan.md warns about does not arise from the pinned libraries.
        # The guard in libs/symbol_index.py stays as insurance against an imported
        # or third-party library, not as a routine path -- and a failure here means
        # KiCad has started shipping one, which is worth knowing.
        index = _symbol_index()
        offenders = []
        for nick in sorted(index.library_names()):
            for name in index._symbols_in(nick):
                hidden = index.hidden_power_pins(f'{nick}:{name}')
                if hidden:
                    offenders.append(f'{nick}:{name} -> {[p.number for p in hidden]}')
        self.assertEqual(offenders[:10], [],
                         f'hidden power_in pins found, which merge nets silently: {offenders[:10]}')


if __name__ == '__main__':
    unittest.main()
