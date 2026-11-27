"""Read a board spec: the input the synthesizer starts from.

A spec is a small, hand-written YAML document naming the components, the
footprint each one lands in, and the nets that connect them.  It is the
*source of truth* for intended connectivity -- everything downstream is judged
against it -- so the reader's job is to be boring and refuse anything it does
not fully understand.

Why not use a YAML library.  This package runs on the standard library alone,
and that is load-bearing: the whole verification story is "anyone can re-run
this and get the same answer", and a dependency is one more thing that can
differ between two machines.  The cost of that choice is that YAML must be
read here, and YAML is a large language full of constructs whose correct
handling is subtle (anchors, block scalars, flow mappings, tags, merge keys).

The danger is not a rejected spec -- that is a loud, cheap failure.  The danger
is a spec that *parses into something other than what it says*, because every
check downstream would then agree with a wrong intent.  So this reader accepts
a deliberately closed subset and raises on everything else, naming the line:

    mappings, sequences, flow sequences of scalars, quoted and plain scalars,
    ``#`` comments, blank lines

Refused, with a reason: tab indentation, document markers, anchors and aliases,
flow mappings, block scalars, tags, merge keys, and duplicate keys.  The
subset is chosen so that the constructs a spec actually needs are all
available and every omission fails loudly rather than quietly.

Numeric keys are not a thing in this dialect: a key is always a plain
identifier, which keeps the grammar small enough to be obviously correct.

Opt-in flow grammar.  ``parse_document(text, flow=True)`` additionally reads
flow mappings and nested flow collections, which may continue over several
lines until their brackets balance.  It exists for documents this package only
*displays* (a project specification written by people, where a row is one
``{key: value, ...}`` line); the board spec itself is still read without it, so
``parse_spec`` and ``load_spec`` keep the closed subset above and the refusals
that protect intended connectivity.  With the flag, quotes are scanned the way
YAML defines them -- a quote opens a scalar only where a scalar can begin, and
a backslash escapes inside double quotes -- because one flow line carries many
quoted strings and a mis-read quote would move a key.  Everything else stays
refused: anchors, tags, block scalars, merge keys, duplicate keys, an empty
entry, and a collection that never closes.

One YAML rule is read as written rather than refused, because refusing it would
make this reader disagree with every other YAML reader about a file people
exchange: inside a flow mapping, an entry without ``: `` is a key whose value
is null (``{lead: a, b}`` is ``lead`` = ``a`` plus a key ``b``).  That is
nearly always an unquoted comma, so each one is reported through the ``notes``
list of ``parse_document`` with its line -- read faithfully, and said aloud.
"""

import json
import re
from pathlib import Path

from .. import board_thickness

__all__ = ['SpecError', 'parse_spec', 'parse_document', 'load_spec', 'spec_summary']

_PAPERS = ('A4', 'A3', 'A2')
_REF = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
_PROJECT = re.compile(r'^[A-Za-z0-9._-]+$')
_NET = re.compile(r'^[A-Za-z0-9_+.\-]+$')
_TERMINAL = re.compile(r'^([A-Za-z][A-Za-z0-9_]*)\.(\S+)$')
# ASCII digits only: Python's \d also matches every other script's digits, and a
# number the grammar accepts must be one the command line accepts too
# (kicad_fusion.board_thickness.thickness_mm states the shared spelling).
_INT = re.compile(r'^-?[0-9]+$')
_FLOAT = re.compile(r'^-?[0-9]+\.[0-9]+$')

_COMPONENT_KEYS = frozenset([
    'ref', 'value', 'symbol', 'mpn', 'hint', 'footprint',
    'unit', 'rotate', 'mirror', 'near', 'around', 'supply', 'merge_units'])
_SELECTORS = ('symbol', 'mpn', 'hint')
_TOP_KEYS = frozenset(['project', 'paper', 'seed', 'mpn_map', 'libs', 'fabnotes',
                       'board_thickness_mm', 'board_thickness_range_mm', 'rule_profile',
                       'components', 'nets'])


class SpecError(ValueError):
    """Raised when a spec cannot be read, or says something unusable."""


def _strip_comment(line):
    """Remove a trailing ``#`` comment, ignoring ``#`` inside quotes."""
    quote = None
    for index, character in enumerate(line):
        if quote:
            if character == quote:
                quote = None
            continue
        if character in '"\'':
            quote = character
        elif character == '#':
            if index == 0 or line[index - 1] in ' \t':
                return line[:index]
    return line


def _closing_quote(line, index):
    """Index of the quote that closes the scalar opened at ``index``, or -1."""
    quote = line[index]
    position = index + 1
    while position < len(line):
        character = line[position]
        if quote == '"' and character == '\\':
            position += 2
            continue
        if character == quote:
            if quote == "'" and line[position + 1:position + 2] == "'":
                position += 2
                continue
            return position
        position += 1
    return -1


def _scan(line, depth, source, number):
    """Classify one physical line for the opt-in flow grammar.

    Returns ``(levels, end, depth)``.  ``levels[i]`` is the flow depth in force
    at character ``i`` (an opening bracket and its closing bracket carry the
    depth of the collection that contains them), or ``-1`` inside a quoted
    scalar; ``end`` is where a comment starts, ``len(line)`` when there is
    none; ``depth`` is the flow depth after the line.

    A quote opens a scalar only where a scalar may begin (line start, after
    ``- ``, after ``: ``, and after ``{ [ ,`` inside a flow collection), so an
    apostrophe inside a plain word stays a letter.
    """
    levels = [depth] * len(line)
    start = True
    index = 0
    while index < len(line):
        character = line[index]
        if character in ' \t':
            index += 1
            continue
        if character == '#' and (index == 0 or line[index - 1] in ' \t'):
            return levels[:index], index, depth
        if start and character in '"\'':
            close = _closing_quote(line, index)
            if close < 0:
                raise SpecError(f'{source}:{number}: unterminated string')
            for inside in range(index, close + 1):
                levels[inside] = -1
            index = close + 1
            start = False
            continue
        following = line[index + 1:index + 2]
        if character in '{[' and (start or depth):
            levels[index] = depth
            depth += 1
            start = True
        elif character in '}]' and depth:
            depth -= 1
            levels[index] = depth
            start = False
        else:
            levels[index] = depth
            if character == ',' and depth:
                start = True
            elif character == ':' and (following in ('', ' ', '\t')
                                       or (depth and following in (',', '}', ']'))):
                start = True
            elif character == '-' and start and not depth and following in ('', ' '):
                start = True
            else:
                start = False
        index += 1
    return levels, len(line), depth


def _flow_rows(text, source):
    """``_rows`` for the opt-in flow grammar: one row per balanced construct.

    A line that leaves a flow collection open is joined with the lines that
    follow until the brackets balance, and keeps the number of its first line.
    """
    rows = []
    depth = 0
    pending = None
    for number, raw in enumerate(text.splitlines(), 1):
        if '\t' in raw[:len(raw) - len(raw.lstrip(' \t'))]:
            raise SpecError(f'{source}:{number}: tab indentation is not '
                            f'supported; use spaces')
        _, end, after = _scan(raw, depth, source, number)
        line = raw[:end].rstrip()
        if not line.strip():
            continue
        stripped = line.lstrip(' ')
        if pending is not None:
            pending[2] += ' ' + stripped
        else:
            if stripped.startswith('---') or stripped.startswith('...'):
                raise SpecError(f'{source}:{number}: document markers (--- / ...) '
                                f'are not supported')
            pending = [number, len(line) - len(stripped), stripped]
        depth = after
        if depth == 0:
            rows.append(tuple(pending))
            pending = None
    if pending is not None:
        raise SpecError(f'{source}:{pending[0]}: unterminated flow collection')
    if not rows:
        raise SpecError(f'{source}: the spec is empty')
    return rows


def _rows(text, source):
    """Split into (lineno, indent, text) rows, dropping blanks and comments.

    Tabs are refused outright rather than expanded.  An indentation error that
    is guessed at produces a document that parses -- into the wrong shape.
    """
    rows = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        stripped = line.lstrip(' ')
        indent = len(line) - len(stripped)
        if '\t' in line[:indent] or stripped.startswith('\t'):
            raise SpecError(f'{source}:{number}: tab indentation is not '
                            f'supported; use spaces')
        if stripped.startswith('---') or stripped.startswith('...'):
            raise SpecError(f'{source}:{number}: document markers (--- / ...) '
                            f'are not supported')
        rows.append((number, indent, stripped))
    if not rows:
        raise SpecError(f'{source}: the spec is empty')
    return rows


def _flow_split_key(text, source, number):
    """``_split_key`` for the opt-in flow grammar: only a colon outside quotes
    and outside every flow collection separates a block key from its value."""
    if text[:1] in ('{', '['):
        return None
    levels, _, _ = _scan(text, 0, source, number)
    for index, character in enumerate(text):
        if character == ':' and levels[index] == 0:
            rest = text[index + 1:]
            if rest == '' or rest.startswith(' '):
                return text[:index].strip(), rest.strip()
    return None


def _flow_key(text, source, number):
    """A flow-mapping key: a plain word or a quoted string, never a collection."""
    if not text:
        raise SpecError(f'{source}:{number}: empty key')
    if text[0] in '{[&*!|><':
        raise SpecError(f'{source}:{number}: unsupported flow mapping key: {text!r}')
    if text[0] in '"\'':
        key = _scalar(text, source, number)
        if not key:
            raise SpecError(f'{source}:{number}: empty key')
        return key
    return text


class _Flow:
    """The opt-in grammar's context: always true, and the collector of notes."""

    def __init__(self, notes):
        self.notes = notes if notes is not None else []


def _flow_collection(token, source, number, flow):
    """A complete ``{...}`` or ``[...]``, nested to any depth (opt-in grammar)."""
    levels, end, depth = _scan(token, 0, source, number)
    if depth or end != len(token):
        raise SpecError(f'{source}:{number}: unterminated flow collection: {token!r}')

    def value(lo, hi):
        while lo < hi and token[lo] in ' \t':
            lo += 1
        while hi > lo and token[hi - 1] in ' \t':
            hi -= 1
        if lo == hi:
            raise SpecError(f'{source}:{number}: empty entry in a flow collection')
        if token[lo] in '{[' and levels[lo] >= 0:
            return collection(lo, hi)
        for index in range(lo, hi):
            if levels[index] < 0:
                continue
            if token[index] in '{}[]' or (token[index] == ':' and (
                    index + 1 == hi or token[index + 1] in ' \t')):
                raise SpecError(f'{source}:{number}: unexpected {token[index]!r} in a '
                                f'flow scalar: {token[lo:hi]!r}')
        return _scalar(token[lo:hi], source, number)

    def collection(lo, hi):
        opener, level = token[lo], levels[lo]
        closer = '}' if opener == '{' else ']'
        close = next((index for index in range(lo + 1, hi)
                      if levels[index] == level and token[index] in '}]'), -1)
        if close != hi - 1 or token[close] != closer:
            raise SpecError(f'{source}:{number}: malformed flow collection: '
                            f'{token[lo:hi]!r}')
        spans, begin = [], lo + 1
        for index in range(lo + 1, close):
            if token[index] == ',' and levels[index] == level + 1:
                spans.append((begin, index))
                begin = index + 1
        if spans or token[begin:close].strip():
            spans.append((begin, close))
        if opener == '[':
            return [value(a, b) for a, b in spans]
        result = {}
        for a, b in spans:
            split = next((index for index in range(a, b)
                          if token[index] == ':' and levels[index] == level + 1
                          and (index + 1 == b or token[index + 1] in ' \t')), -1)
            if split < 0:
                if not token[a:b].strip():
                    raise SpecError(f'{source}:{number}: empty entry in a flow collection')
                key = _flow_key(token[a:b].strip(), source, number)
                if key in result:
                    raise SpecError(f'{source}:{number}: duplicate key {key!r}')
                result[key] = None
                flow.notes.append(f'{source}:{number}: flow mapping entry {key!r} has no '
                                  f'"key: value" form and was read as a key without a value')
                continue
            key = _flow_key(token[a:split].strip(), source, number)
            if key in result:
                raise SpecError(f'{source}:{number}: duplicate key {key!r}')
            if not token[split + 1:b].strip():
                raise SpecError(f'{source}:{number}: {key!r} has no value')
            result[key] = value(split + 1, b)
        return result

    return collection(0, len(token))


def _split_key(text):
    """``key: rest`` -> ``(key, rest)``, else ``None``.  Quotes are respected."""
    quote = None
    for index, character in enumerate(text):
        if quote:
            if character == quote:
                quote = None
            continue
        if character in '"\'':
            quote = character
        elif character == ':':
            rest = text[index + 1:]
            if rest == '' or rest.startswith(' '):
                return text[:index].strip(), rest.strip()
    return None


def _scalar(token, source, number, flow=False):
    """A plain or quoted scalar.  Refuses the YAML constructs this dialect omits."""
    if flow and token[:1] in ('{', '['):
        return _flow_collection(token, source, number, flow)
    if token.startswith('{'):
        raise SpecError(f'{source}:{number}: flow mappings are not supported')
    if token.startswith('|') or token.startswith('>'):
        raise SpecError(f'{source}:{number}: block scalars (| and >) are not '
                        f'supported')
    if token.startswith('&') or token.startswith('*'):
        raise SpecError(f'{source}:{number}: anchors and aliases (& and *) are '
                        f'not supported')
    if token.startswith('!'):
        raise SpecError(f'{source}:{number}: tags (!) are not supported')
    if token.startswith('['):
        return _flow_sequence(token, source, number)
    if token.startswith('"'):
        try:
            return json.loads(token)
        except ValueError:
            raise SpecError(f'{source}:{number}: unterminated or badly escaped '
                            f'string: {token!r}') from None
    if token.startswith("'"):
        if len(token) < 2 or not token.endswith("'"):
            raise SpecError(f'{source}:{number}: unterminated string: {token!r}')
        return token[1:-1].replace("''", "'")
    if token in ('true', 'false'):
        return token == 'true'
    if token in ('null', '~'):
        return None
    if _INT.match(token):
        return int(token)
    if _FLOAT.match(token):
        return float(token)
    return token


def _flow_sequence(token, source, number):
    """``[a, b, c]`` of scalars.  Nested collections are refused."""
    if not token.endswith(']'):
        raise SpecError(f'{source}:{number}: unterminated flow sequence: {token!r}')
    body = token[1:-1].strip()
    if not body:
        return []
    items, current, quote = [], '', None
    for character in body:
        if quote:
            current += character
            if character == quote:
                quote = None
            continue
        if character in '"\'':
            quote = character
            current += character
        elif character == ',':
            items.append(current.strip())
            current = ''
        else:
            current += character
    items.append(current.strip())
    return [_scalar(item, source, number) for item in items]


def _key(text, source, number, flow):
    return _flow_split_key(text, source, number) if flow else _split_key(text)


def _parse_block(rows, index, indent, source, flow=False):
    """Parse the block whose first row sits at ``indent``."""
    number, actual, text = rows[index]
    if actual != indent:
        raise SpecError(f'{source}:{number}: expected indentation {indent}, '
                        f'found {actual}')
    if text == '-' or text.startswith('- '):
        return _parse_sequence(rows, index, indent, source, flow)
    if _key(text, source, number, flow) is None:
        raise SpecError(f'{source}:{number}: expected "key: value" or a "-" '
                        f'item, found {text!r}')
    return _parse_mapping(rows, index, indent, source, flow)


def _parse_mapping(rows, index, indent, source, flow=False):
    result = {}
    while index < len(rows):
        number, actual, text = rows[index]
        if actual < indent:
            break
        if actual > indent:
            raise SpecError(f'{source}:{number}: unexpected indentation '
                            f'{actual}, expected {indent}')
        split = _key(text, source, number, flow)
        if split is None:
            break
        key, rest = split
        if key.startswith('<<'):
            raise SpecError(f'{source}:{number}: merge keys (<<) are not supported')
        if not key:
            raise SpecError(f'{source}:{number}: empty key')
        if key in result:
            raise SpecError(f'{source}:{number}: duplicate key {key!r}')
        if rest:
            result[key] = _scalar(rest, source, number, flow)
            index += 1
            continue
        if index + 1 >= len(rows) or rows[index + 1][1] <= indent:
            raise SpecError(f'{source}:{number}: {key!r} has no value')
        result[key], index = _parse_block(rows, index + 1, rows[index + 1][1], source, flow)
    return result, index


def _parse_sequence(rows, index, indent, source, flow=False):
    items = []
    while index < len(rows):
        number, actual, text = rows[index]
        if actual < indent:
            break
        if actual > indent:
            raise SpecError(f'{source}:{number}: unexpected indentation '
                            f'{actual}, expected {indent}')
        if not (text == '-' or text.startswith('- ')):
            break
        remainder = text[1:].strip()
        if not remainder:
            if index + 1 >= len(rows) or rows[index + 1][1] <= indent:
                raise SpecError(f'{source}:{number}: empty sequence item')
            value, index = _parse_block(rows, index + 1, rows[index + 1][1], source, flow)
            items.append(value)
            continue
        if _key(remainder, source, number, flow) is None:
            items.append(_scalar(remainder, source, number, flow))
            index += 1
            continue
        # A mapping item.  The dash stands in for the indentation of the mapping's
        # first key, so the item's own rows are re-read at one level in from the
        # dash -- which is exactly how YAML's block-sequence-of-mappings is written.
        nested = [(number, indent + 2, remainder)]
        following = index + 1
        while following < len(rows) and rows[following][1] > indent:
            nested.append(rows[following])
            following += 1
        value, consumed = _parse_mapping(nested, 0, indent + 2, source, flow)
        if consumed != len(nested):
            line, _, stray = nested[consumed]
            raise SpecError(f'{source}:{line}: unexpected indentation in a '
                            f'sequence item: {stray!r}')
        items.append(value)
        index = following
    return items, index


def parse_document(text, source='<memory>', flow=False, notes=None):
    """Parse the dialect into plain dicts and lists, imposing no schema.

    The MPN map is a YAML document too, so the grammar lives in exactly one place
    and this is how the other readers reach it.

    ``flow=True`` opts in to flow mappings and nested, multi-line flow
    collections (module docstring).  The default refuses them, as before.
    ``notes``, a list, receives one line per construct that was read as YAML
    defines it although it is probably not what the author meant.
    """
    flow = _Flow(notes) if flow else None
    rows = _flow_rows(text, source) if flow else _rows(text, source)
    if rows[0][1] != 0:
        raise SpecError(f'{source}:{rows[0][0]}: the document is indented; a '
                        f'top-level key must start in column 0')
    value, index = _parse_block(rows, 0, 0, source, flow)
    if index != len(rows):
        number, _, stray = rows[index]
        raise SpecError(f'{source}:{number}: trailing content after the document: '
                        f'{stray!r}')
    return value


def parse_spec(text, source='<memory>'):
    """Parse spec text into a plain dict, or raise :class:`SpecError`."""
    spec = parse_document(text, source)
    _validate(spec, source)
    return spec


def _validate(spec, source):
    """Check the schema.  Everything refused here would be a finding later."""
    def bad(message):
        raise SpecError(f'{source}: {message}')

    unknown = sorted(set(spec) - _TOP_KEYS)
    if unknown:
        bad(f'unknown top-level key(s): {", ".join(unknown)}')
    for key in ('project', 'components', 'nets'):
        if key not in spec:
            bad(f'{key} is required')

    if not isinstance(spec['project'], str) or not _PROJECT.match(spec['project']):
        bad(f'project {spec["project"]!r} must be a KiCad-safe name '
            f'(letters, digits, dot, dash, underscore)')
    spec.setdefault('paper', 'A4')
    if spec['paper'] not in _PAPERS:
        bad(f'paper {spec["paper"]!r} must be one of {", ".join(_PAPERS)}')
    spec.setdefault('seed', 0)
    if not isinstance(spec['seed'], int) or isinstance(spec['seed'], bool):
        bad(f'seed {spec["seed"]!r} must be an integer')
    spec.setdefault('mpn_map', 'mpn-map.yaml')
    spec.setdefault('libs', [])
    if not isinstance(spec['libs'], list):
        bad('libs must be a list of paths to KiCad symbol libraries')
    for entry in spec['libs']:
        if not isinstance(entry, str) or not entry.strip():
            bad(f'each entry in libs must be a non-empty path, found {entry!r}')
    if 'fabnotes' in spec:
        # A path relative to the spec file, not inline text: the YAML subset here
        # has no block scalars on purpose, and notes are prose, not grammar.
        if not isinstance(spec['fabnotes'], str) or not spec['fabnotes'].strip():
            bad('fabnotes must name a markdown file next to the spec')

    if 'rule_profile' in spec:
        # The fabrication rules the board is designed to: a profile a person chose
        # (rules.py, rule_profiles.json). Absent, the synthesized board's rules are
        # the tool's own choice, and the gate says so (R1_rule_source, not_verified).
        from .. import rules as rule_module
        name = spec['rule_profile']
        known = sorted(json.loads(rule_module.PROFILES.read_text(encoding='utf-8'))['profiles'])
        if not isinstance(name, str) or name not in known:
            bad('rule_profile must name one of %s, found %r' % (', '.join(known), name))

    low = high = None
    if 'board_thickness_range_mm' in spec:
        bounds = spec['board_thickness_range_mm']
        if not isinstance(bounds, list) or len(bounds) != 2:
            bad('board_thickness_range_mm must be [low, high] in millimetres')
        try:
            low, high = board_thickness.accepted_range_mm(*bounds)
        except board_thickness.BoardThicknessError as error:
            bad(f'board_thickness_range_mm: {error}')

    if 'board_thickness_mm' in spec:
        # A board constraint, so it is stated or it is absent -- never defaulted
        # here.  A spec without the key gets no ``setdefault``: the absence has to
        # stay visible to the writer, which then writes the engine default and
        # labels it not_verified (kicad_fusion.board_thickness.declaration).  The
        # number is a plain decimal in millimetres; the grammar has no units and no
        # exponents, so "1.0mm" and "1e0" arrive as strings and are refused.
        # The value itself is read by the one reader the command line also uses
        # (board_thickness.thickness_mm), so the two cannot disagree about a
        # spelling or about the accepted range.  That range is a guard against a
        # slipped key, not a rule: a board outside it states its own with
        # ``board_thickness_range_mm: [low, high]``, as ``set`` takes --min-mm and
        # --max-mm.
        value = spec['board_thickness_mm']
        try:
            board_thickness.thickness_mm(
                value, 'board_thickness_mm', minimum_mm=low, maximum_mm=high,
                restate_with='board_thickness_range_mm: [low, high]')
        except board_thickness.BoardThicknessError as error:
            spelled = isinstance(value, (int, float)) and not isinstance(value, bool)
            bad(str(error) + ('' if spelled else
                              '; it is written as a plain decimal (for example 1.0)'))
    elif 'board_thickness_range_mm' in spec:
        bad('board_thickness_range_mm is the range board_thickness_mm is accepted in; '
            'it means nothing without that key')

    components = spec['components']
    if not isinstance(components, list) or not components:
        bad('components must be a non-empty list')
    refs = {}
    for entry in components:
        ref = _check_component(entry, bad)
        if ref in refs:
            bad(f'duplicate component ref {ref!r}')
        refs[ref] = entry

    # near: and around: are placement instructions, so each must name a real
    # component.  A hint that names nothing is a layout the author asked for and did
    # not get, which would otherwise pass silently as a merely ugly sheet.
    for ref, entry in refs.items():
        for key in ('near', 'around'):
            target = entry.get(key)
            if target is None:
                continue
            if not isinstance(target, str):
                bad(f'{ref}: {key} must name a component')
            if target not in refs:
                bad(f'{ref}: {key} {target!r} names a component that is not declared')
    for ref, entry in refs.items():
        if 'merge_units' in entry and not isinstance(entry['merge_units'], bool):
            bad(f'{ref}: merge_units must be true or false')

    nets = spec['nets']
    if not isinstance(nets, list) or not nets:
        bad('nets must be a non-empty list')
    seen = set()
    for entry in nets:
        name = _check_net(entry, refs, bad)
        if name in seen:
            bad(f'duplicate net name {name!r}')
        seen.add(name)


def _check_component(entry, bad):
    if not isinstance(entry, dict):
        bad(f'each component must be a mapping, found {type(entry).__name__}')
    unknown = sorted(set(entry) - _COMPONENT_KEYS)
    if unknown:
        bad(f'unknown key(s) on a component: {", ".join(unknown)}')
    ref = entry.get('ref')
    if not isinstance(ref, str) or not _REF.match(ref):
        bad(f'component ref {ref!r} must start with a letter and hold only '
            f'letters, digits and underscores')
    for key in ('value', 'symbol', 'mpn', 'hint', 'footprint', 'near'):
        if key in entry and not isinstance(entry[key], str):
            bad(f'{ref}: {key} must be a string')
    if 'value' not in entry:
        bad(f'{ref}: value is required')
    if not any(selector in entry for selector in _SELECTORS):
        bad(f'{ref}: one of symbol, mpn or hint is required to identify the part')
    if 'rotate' in entry and entry['rotate'] not in (0, 90, 180, 270):
        bad(f'{ref}: rotate {entry["rotate"]!r} must be 0, 90, 180 or 270')
    if 'mirror' in entry and entry['mirror'] not in ('x', 'y'):
        bad(f'{ref}: mirror {entry["mirror"]!r} must be "x" or "y"')
    if 'unit' in entry and (not isinstance(entry['unit'], int)
                            or isinstance(entry['unit'], bool)
                            or entry['unit'] < 1):
        bad(f'{ref}: unit {entry["unit"]!r} must be a positive integer')
    if 'supply' in entry and not isinstance(entry['supply'], bool):
        bad(f'{ref}: supply must be true or false')
    return ref


def _check_net(entry, refs, bad):
    if not isinstance(entry, dict):
        bad(f'each net must be a mapping, found {type(entry).__name__}')
    unknown = sorted(set(entry) - {'name', 'terminals', 'supply'})
    if unknown:
        bad(f'unknown key(s) on a net: {", ".join(unknown)}')
    name = entry.get('name')
    if not isinstance(name, str) or not _NET.match(name):
        bad(f'net name {name!r} must hold only letters, digits, _ + . - '
            f'(KiCad escapes / and spaces, which would break name matching)')
    terminals = entry.get('terminals')
    if not isinstance(terminals, list) or not terminals:
        bad(f'{name}: terminals must be a non-empty list')
    for terminal in terminals:
        if not isinstance(terminal, str):
            bad(f'{name}: terminal {terminal!r} must be "REF.PIN"')
        match = _TERMINAL.match(terminal)
        if not match:
            bad(f'{name}: terminal {terminal!r} must be "REF.PIN"')
        if match.group(1) not in refs:
            bad(f'{name}: terminal {terminal!r} names a component that is not '
                f'declared')
    if 'supply' in entry and not isinstance(entry['supply'], bool):
        bad(f'{name}: supply must be true or false')
    return name


def load_spec(path):
    """Read and validate a spec file.  Adds ``path`` to the result.

    A spec with a ``fabnotes`` key additionally gains ``fabnotes_text``: the
    file's bytes, resolved against the spec's own directory.  The notes are
    designer intent, so they are never generated by anything downstream --
    a spec without the key simply has no notes, and that is a finding, not
    something to fill in.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as error:
        raise SpecError(f'{path}: {error}') from None
    spec = parse_spec(text, source=str(path))
    spec['path'] = str(path)
    if 'fabnotes' in spec:
        notes_path = path.parent / spec['fabnotes']
        try:
            spec['fabnotes_text'] = notes_path.read_text(encoding='utf-8')
        except OSError as error:
            raise SpecError(f'{path}: fabnotes {spec["fabnotes"]!r}: {error}') \
                from None
    return spec


def spec_summary(spec):
    """The shape of a spec, for a manifest: counts and identity, never content."""
    return {
        'project': spec['project'],
        'paper': spec['paper'],
        'seed': spec['seed'],
        'mpn_map': spec['mpn_map'],
        'libs': list(spec['libs']),
        'board_thickness_mm': spec.get('board_thickness_mm'),
        'rule_profile': spec.get('rule_profile'),
        'component_count': len(spec['components']),
        'net_count': len(spec['nets']),
        'terminal_count': sum(len(net['terminals']) for net in spec['nets']),
        'path': spec.get('path'),
    }
