"""S-expression reader and writer for KiCad files.

KiCad's ``.kicad_sch``, ``.kicad_sym``, ``.kicad_pcb`` and netlist formats are
all s-expressions.  This is a *real* parser rather than the seventeen-line one
in the source project, which left quoted strings quoted and made every caller
call ``.strip('"')``.  That is adequate for a netlist or a file fingerprint but
not for the symbol resolver, which must read values like
``(property "Value" "10k 1% \\"A\\"")`` and names containing newlines.

The tree model is a :class:`Node` -- a ``list`` subclass whose first element is
the tag -- holding nested :class:`Node` objects and ``str`` leaves.  A leaf that
was quoted in the source, or that must be quoted on output, is a :class:`Q`
(itself a ``str`` subclass), so plain string comparison still works::

    node = parse('(version 20250114)')
    node.tag       -> 'version'
    node[1]        -> '20250114'
    child.name     -> Node('name', Q('GND'))

Writing is not byte-faithful to KiCad's own formatting (KiCad's exact
whitespace is not part of any contract we rely on), but it is *stable*: parsing
its own output yields an equal tree, which is what the round-trip test asserts.
"""

import re

WHITESPACE = ' \t\r\n\f\v'

_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\'}
_UNESCAPES = {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\t': '\\t', '\r': '\\r'}

# Scanning is regex-driven rather than character-by-character.  The symbol
# resolver parses the whole ~10 MB global library corpus at run time, where a
# per-character loop dominates.
_WHITESPACE_RE = re.compile(r'[ \t\r\n\f\v]+')
_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_ATOM_RE = re.compile(r'[^\s()"]+')
_UNESCAPE_RE = re.compile(r'\\(.)', re.DOTALL)

__all__ = ['Node', 'Q', 'SExprError', 'parse', 'parse_all', 'dumps', 'child', 'children', 'atoms', 'value']


class SExprError(ValueError):
    """Raised when input is not a well-formed s-expression."""


class Q(str):
    """A string leaf that is quoted when written out.

    Subclasses ``str`` so ``Q('GND') == 'GND'`` and it can be used as a dict key
    or compared directly.  Only the writer cares about the distinction, and only
    so that free text like ``Device:R`` is emitted quoted while structural atoms
    like ``20250114`` are not.
    """

    __slots__ = ()


class Node(list):
    """An s-expression list.  ``node[0]`` is the tag; the rest are children.

    Subclasses ``list`` so it indexes, iterates and compares like one, and can
    be built literally: ``Node(['symbol', Q('Device:R')])``.
    """

    __slots__ = ()

    @property
    def tag(self):
        """The head of the list, or ``None`` for an empty node."""
        return self[0] if len(self) else None

    def __repr__(self):  # keeps failure output readable
        return f'Node({list.__repr__(self)})'


def parse(text):
    """Parse exactly one top-level expression and return it."""
    found = parse_all(text)
    if not found:
        raise SExprError('no expression found')
    if len(found) > 1:
        raise SExprError(f'expected one expression, found {len(found)}')
    return found[0]


def parse_all(text):
    """Parse every top-level expression in ``text`` into a list of nodes.

    Iterative rather than recursive: KiCad nests deeply, and a scanner with a
    stack is both faster and immune to a recursion limit on a pathological file.
    """
    if text.startswith('﻿'):
        text = text[1:]
    pos = 0
    end = len(text)
    roots = []
    stack = []
    while True:
        if pos < end and text[pos] in WHITESPACE:
            pos = _WHITESPACE_RE.match(text, pos).end()
        if pos >= end:
            if stack:
                raise SExprError('unterminated list')
            return roots
        char = text[pos]
        if char == '(':
            node = Node()
            if stack:
                stack[-1].append(node)
            else:
                roots.append(node)
            stack.append(node)
            pos += 1
            continue
        if char == ')':
            if not stack:
                raise SExprError(f'unexpected ")" at {pos}')
            stack.pop()
            pos += 1
            continue
        token, pos = _scan_token(text, pos)
        if not stack:
            raise SExprError(f'atom outside a list at {pos}')
        stack[-1].append(token)


def _scan_token(text, pos):
    """Read one quoted string or bare atom.  Returns (token, new_pos)."""
    if text[pos] == '"':
        match = _STRING_RE.match(text, pos)
        if match is None:
            raise SExprError('unterminated string')
        raw = match.group(0)[1:-1]
        if '\\' in raw:
            return Q(_UNESCAPE_RE.sub(_unescape, raw)), match.end()
        return Q(raw), match.end()
    match = _ATOM_RE.match(text, pos)
    if match is None:
        raise SExprError(f'unexpected {text[pos]!r} at {pos}')
    return match.group(0), match.end()


def _unescape(match):
    escaped = match.group(1)
    return _ESCAPES.get(escaped, escaped)


def dumps(node):
    """Serialize a node (or a bare leaf) to KiCad-style indented text."""
    return _write(node, 0)


def _write(item, depth):
    if not isinstance(item, Node):
        return _leaf(item)
    if not len(item):
        return '()'
    inline = []
    nested = []
    for child_item in item[1:]:
        if nested or isinstance(child_item, Node):
            nested.append(child_item)
        else:
            inline.append(child_item)
    line = '(' + _leaf(item[0])
    if inline:
        line += ' ' + ' '.join(_leaf(a) for a in inline)
    if not nested:
        return line + ')'
    pad = '\t' * (depth + 1)
    body = ''.join('\n' + pad + _write(c, depth + 1) for c in nested)
    return line + body + '\n' + '\t' * depth + ')'


def _leaf(item):
    if isinstance(item, Q):
        return '"' + ''.join(_UNESCAPES.get(c, c) for c in item) + '"'
    return str(item)


def children(node, tag):
    """Every direct child of ``node`` whose tag is ``tag``."""
    return [c for c in node if isinstance(c, Node) and c.tag == tag]


def child(node, tag):
    """The first direct child of ``node`` whose tag is ``tag``, or ``None``."""
    for candidate in node:
        if isinstance(candidate, Node) and candidate.tag == tag:
            return candidate
    return None


def atoms(node):
    """The bare leaves of a list, in order, excluding the tag.

    ``atoms(parse('(at 0 3.81 270)'))`` is ``['0', '3.81', '270']``.  Skipping
    the tag is what lets :func:`value` mean "the first argument of this child"
    rather than "the name of this child".
    """
    return [c for c in node[1:] if not isinstance(c, Node)]


def value(node, tag, default=None):
    """The first argument of the first child of ``node`` named ``tag``.

    On ``(pin (at 0 3.81 270))``, ``value(node, 'at')`` returns ``'0'``; use
    :func:`atoms` on the child for the remaining arguments.
    """
    found = child(node, tag)
    if found is None:
        return default
    leaves = atoms(found)
    return leaves[0] if leaves else default


def footprint_reference(fp):
    """The Reference property of a KiCad footprint; a clear error when it has none."""
    for node in children(fp, 'property'):
        if len(node) > 2 and node[1] == 'Reference':
            return str(node[2])
    at = child(fp, 'at')
    raise ValueError('A footprint (%s at %s) has no Reference property'
                     % (fp[1] if len(fp) > 1 else '?', ' '.join(map(str, at[1:3])) if at is not None else '?'))
