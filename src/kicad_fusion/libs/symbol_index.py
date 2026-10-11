"""Index KiCad's symbol libraries and hand back a part's pins.

This is the from-scratch half of the project.  The source project never read a
``.kicad_sym`` file: it only ever *wrote* them, from symbol geometry embedded in
an EAGLE schematic.  So resolving a part to a library symbol -- and then knowing
what its pins are called and where they sit -- had no code to port.

Three things about the real grammar drive the design, each measured against the
223 libraries shipped with the pinned KiCad rather than assumed:

* **``extends`` is the normal case, not an edge case.**  170 of the 223 libraries
  use it, across 13,293 symbols.  A derived symbol carries ``(extends "Base")``
  and its own properties and *nothing else* -- no pins, no graphics, no units.
  All of that comes from the base.  A resolver that ignores ``extends`` reports
  zero pins for most of the library set, and does it quietly, which is why
  ``tests/test_grammar_corpus.py`` asserts the opposite in so many words.
* **Pins live inside nested unit sub-symbols**, named ``<Symbol>_<unit>_<style>``.
  Unit 0 is the part common to every unit; units 1..N are the individual units --
  63 libraries declare a unit 2 or higher, so multi-unit parts are ordinary.
* **A unit has several *styles*, and they are all part of it.**  ``_<unit>_0`` is
  the body common to every style, ``_1`` the default drawing, ``_2`` the De Morgan
  alternate.  Keying units by the unit index alone therefore *loses* whichever
  styles collide -- and 1,788 unit indices carry more than one.  Getting that wrong
  is quiet and expensive: 1,035 of the 23,892 symbols came back with **no pins at
  all**, including ``power:PWR_FLAG``, whose single pin sits in ``_0_0`` while the
  flag's drawing sits in ``_0_1``.  No pin number ever occurs in two styles of the
  same unit, which is what makes keeping all of them safe.
* **A pin number is an opaque string.**  ``1``, ``EP``, ``SHIELD``, ``A`` and
  ``K`` all occur.  Anything that calls ``int()`` on one will work on the
  resistor and raise on the regulator.

The index is lazy per library: the corpus is 235 MB and a spec names a handful of
parts, so parsing everything up front would cost about 20 s to answer a question
about six symbols.
"""

import collections
import re
from pathlib import Path

from .. import env
from ..ir.sexpr import Node, atoms, child, children, parse, value

__all__ = ['SymbolIndexError', 'SymbolIndex', 'SymbolDef', 'PinDef', 'iter_library_paths']

_UNIT_NAME = re.compile(r'^(?P<base>.+)_(?P<unit>\d+)_(?P<style>\d+)$')


class SymbolIndexError(RuntimeError):
    """Raised when a library cannot be read or a symbol cannot be resolved."""


PinDef = collections.namedtuple(
    'PinDef', 'number name type unit hidden alternates at length style')
# ``property_nodes`` and ``unit_nodes`` carry the *parsed nodes* rather than the
# summarized values, because a caller that has to write the symbol back out needs
# the property's own ``at`` and ``effects`` and the unit body's graphics -- none of
# which survive ``properties`` and ``units``.  They are kept here, dialect-neutral,
# rather than reconstructed by the emitter, because reconstruction would be this
# module's flattening done a second time and the two could disagree.
SymbolDef = collections.namedtuple(
    'SymbolDef', 'library name lib_id units pins power properties node '
                 'property_nodes unit_nodes')


def iter_library_paths():
    """Every installed symbol library, sorted.  A thin alias for the reader."""
    return env.symbol_libraries()


class SymbolIndex:
    """A lazy, per-library view of the installed symbol libraries."""

    def __init__(self, libraries=None):
        self._paths = list(libraries) if libraries is not None else env.symbol_libraries()
        self._by_name = {}
        for path in sorted(self._paths):
            self._by_name.setdefault(Path(path).stem, Path(path))
        self._trees = {}
        self._symbols = {}
        self._flattened = {}

    # -- identity ---------------------------------------------------------

    @property
    def library_count(self):
        return len(self._by_name)

    def libraries(self):
        """The library paths, sorted."""
        return sorted(self._by_name.values())

    def library_names(self):
        """``{library nickname: path}``.  The nickname is the filename stem."""
        return dict(self._by_name)

    # -- lookup -----------------------------------------------------------

    def has(self, lib_id):
        """Whether ``Lib:Name`` exists, without flattening it."""
        nick, _, name = str(lib_id).partition(':')
        if not nick or not name or nick not in self._by_name:
            return False
        return name in self._symbols_in(nick)

    def get(self, lib_id):
        """Resolve ``Lib:Name`` to a :class:`SymbolDef`, or ``None``."""
        nick, _, name = str(lib_id).partition(':')
        if not nick or not name:
            return None
        if nick not in self._by_name:
            return None
        symbols = self._symbols_in(nick)
        if name not in symbols:
            return None
        key = f'{nick}:{name}'
        flat = self._flattened.get(key)
        if flat is None:
            flat = self._flatten(nick, name, ())
            self._flattened[key] = flat
        pins = tuple(self._pin(node, unit) for unit in sorted(flat['units'])
                     for node in flat['units'][unit]
                     for node in self._pin_nodes(node))
        pins = tuple(sorted(pins, key=lambda p: (p.unit, p.number, p.style)))
        return SymbolDef(
            library=nick, name=name, lib_id=key,
            units=tuple(sorted(flat['units'])),
            pins=pins,
            power=flat['power'],
            properties=flat['properties'],
            node=flat['node'],
            property_nodes=flat['property_nodes'],
            unit_nodes=tuple((unit, sub) for unit in sorted(flat['units'])
                             for sub in flat['units'][unit]))

    def names(self, nick):
        """Every top-level symbol name in a library, sorted."""
        return sorted(self._symbols_in(nick))

    def pins(self, lib_id, unit=1):
        """The pins a part uses in ``unit``, including the common unit 0."""
        definition = self.get(lib_id)
        if definition is None:
            return ()
        return tuple(pin for pin in definition.pins if pin.unit in (0, unit))

    def hidden_power_pins(self, lib_id):
        """Pins that are both hidden and ``power_in``.

        A hidden power pin connects its whole symbol to a global net of the pin's
        name, silently -- which would rename a net behind the spec's back.  The
        pinned libraries contain none of them (0 of 111,673 ``power_in`` pins
        across all 223 libraries), so this is a guard rather than a routine path:
        it exists so an imported or third-party library cannot reintroduce one
        unnoticed.  Whatever we emit keeps the pin and re-types it instead.
        """
        definition = self.get(lib_id)
        if definition is None:
            return ()
        return tuple(pin for pin in definition.pins if pin.hidden and pin.type == 'power_in')

    # -- reading ----------------------------------------------------------

    def _tree(self, nick):
        if nick not in self._by_name:
            raise SymbolIndexError(f'no symbol library named {nick!r}')
        tree = self._trees.get(nick, False)
        if tree is False:
            path = self._by_name[nick]
            try:
                tree = parse(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                raise SymbolIndexError(f'{path}: {error}') from None
            if tree.tag != 'kicad_symbol_lib':
                raise SymbolIndexError(
                    f'{path}: root is {tree.tag!r}, not kicad_symbol_lib')
            self._trees[nick] = tree
        return tree

    def _symbols_in(self, nick):
        if nick not in self._symbols:
            found = {}
            for node in children(self._tree(nick), 'symbol'):
                if len(node) > 1 and not isinstance(node[1], Node):
                    found[str(node[1])] = node
            self._symbols[nick] = found
        return self._symbols[nick]

    def _flatten(self, nick, name, seen):
        """Resolve ``extends`` chains into one symbol that owns its own pins.

        A derived symbol has no units of its own, so the base's unit sub-symbols
        are re-based onto the derived name -- KiCad names them after the symbol
        that owns them, and a copy that kept the base's name would be a symbol
        claiming pins belonging to a different part.
        """
        if name in seen:
            chain = ' -> '.join(seen + (name,))
            raise SymbolIndexError(f'{nick}: extends cycle: {chain}')
        symbols = self._symbols_in(nick)
        if name not in symbols:
            raise SymbolIndexError(f'{nick}: no symbol named {name!r}')
        node = symbols[name]
        own_units = _group_units(self._unit_nodes(node))
        own_properties = tuple(children(node, 'property'))
        base_ref = child(node, 'extends')
        if base_ref is None:
            return {'name': name, 'node': node, 'units': own_units,
                    'properties': self._properties(node),
                    'property_nodes': own_properties,
                    'power': child(node, 'power') is not None}
        if len(base_ref) < 2 or isinstance(base_ref[1], Node):
            raise SymbolIndexError(f'{nick}:{name}: extends names no symbol')
        base_name = str(base_ref[1])
        base = self._flatten(nick, base_name, seen + (name,))
        # The base's units, renamed onto this symbol.  A derived symbol may still
        # declare its own units; they win, because they are the more specific.
        units = {}
        for index, subs in base['units'].items():
            units[index] = [self._rename_unit(sub, name, index) for sub in subs]
        units.update(own_units)
        properties = dict(base['properties'])
        properties.update(self._properties(node))
        return {'name': name, 'node': node, 'units': units,
                'properties': properties,
                'property_nodes': _merge_properties(base['property_nodes'],
                                                    own_properties),
                'power': base['power']}

    @staticmethod
    def _rename_unit(sub, name, index):
        """Rewrite ``<base>_<unit>_<style>`` to belong to ``name``."""
        if len(sub) < 2 or isinstance(sub[1], Node):
            return sub
        match = _UNIT_NAME.match(str(sub[1]))
        if not match:
            return sub
        renamed = Node(sub)
        renamed[1] = f'{name}_{match.group("unit")}_{match.group("style")}'
        return renamed

    def _unit_nodes(self, node):
        """The nested unit sub-symbols of a symbol, as ``(unit, style, node)``."""
        for sub in children(node, 'symbol'):
            if len(sub) < 2 or isinstance(sub[1], Node):
                continue
            match = _UNIT_NAME.match(str(sub[1]))
            if match:
                yield (int(match.group('unit')), int(match.group('style')), sub)

    def _pin_nodes(self, node):
        """Every pin in a unit sub-symbol, including any declared directly."""
        for item in node:
            if isinstance(item, Node) and item.tag == 'pin':
                yield item

    @staticmethod
    def _properties(node):
        """``{property name: value}`` for a symbol, last one winning."""
        found = {}
        for prop in children(node, 'property'):
            if len(prop) > 2 and not isinstance(prop[1], Node):
                found[str(prop[1])] = prop[2] if len(prop) > 2 else None
        return found

    @staticmethod
    def _pin(node, unit):
        at = child(node, 'at')
        point = (0.0, 0.0, 0.0)
        if at is not None and len(at) >= 4:
            point = (_number(at[1]), _number(at[2]), _number(at[3]))
        length = value(node, 'length')
        return PinDef(
            number=_text(value(node, 'number')),
            name=_text(value(node, 'name')),
            type=str(node[1]) if len(node) > 1 and not isinstance(node[1], Node) else '',
            unit=unit,
            hidden=child(node, 'hide') is not None or 'hide' in atoms(node),
            alternates=tuple(str(alt[1]) for alt in children(node, 'alternate')
                             if len(alt) > 1 and not isinstance(alt[1], Node)),
            at=point,
            length=_number(length),
            style=str(node[2]) if len(node) > 2 and not isinstance(node[2], Node) else '')


def _merge_properties(base_nodes, own_nodes):
    """Base property nodes with the derived symbol's own overriding them by name.

    Order is the base's, so a derived symbol that overrides ``Value`` keeps the
    base's position in the list -- which is what KiCad writes, because the field
    order in the library is a display convention, not an artefact of inheritance.
    """
    merged = {}
    for node in base_nodes:
        if len(node) > 1 and not isinstance(node[1], Node):
            merged[str(node[1])] = node
    for node in own_nodes:
        if len(node) > 1 and not isinstance(node[1], Node):
            # Assigning to an existing key keeps its position, so an override stays
            # where the base put it.
            merged[str(node[1])] = node
    return tuple(merged.values())


def _group_units(pairs):
    """``{unit index: [sub-symbol, ...]}``, each unit's styles in ascending order.

    A unit is a *list* of styles, not one style, because ``_<unit>_0`` holds what is
    common to every drawing of that unit while ``_<unit>_1`` holds the default
    drawing itself.  Keeping only one loses the other: for ``power:PWR_FLAG`` that
    means losing the pin, and a symbol with no pins resolves, netlists and passes
    every check that does not involve its pins.
    """
    grouped = {}
    for index, style, sub in pairs:
        grouped.setdefault(index, []).append((style, sub))
    return {index: [sub for _, sub in sorted(styles)]
            for index, styles in grouped.items()}


def _text(raw):
    """A pin name or number as text.  ``~`` is KiCad's 'unnamed'."""
    if raw is None:
        return ''
    text = str(raw)
    return '' if text == '~' else text

def _number(raw):
    """A coordinate or length as a float; anything unparseable is 0.0.

    Geometry is a hint for placement, never evidence of connectivity, so a
    malformed coordinate must not be able to fail a resolution that is otherwise
    sound.  Correctness is asserted by KiCad's own netlist, not by these numbers.
    """
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0
