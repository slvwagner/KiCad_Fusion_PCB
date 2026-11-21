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
                       'board_thickness_mm', 'board_thickness_range_mm',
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


def _scalar(token, source, number):
    """A plain or quoted scalar.  Refuses the YAML constructs this dialect omits."""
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


def _parse_block(rows, index, indent, source):
    """Parse the block whose first row sits at ``indent``."""
    number, actual, text = rows[index]
    if actual != indent:
        raise SpecError(f'{source}:{number}: expected indentation {indent}, '
                        f'found {actual}')
    if text == '-' or text.startswith('- '):
        return _parse_sequence(rows, index, indent, source)
    if _split_key(text) is None:
        raise SpecError(f'{source}:{number}: expected "key: value" or a "-" '
                        f'item, found {text!r}')
    return _parse_mapping(rows, index, indent, source)


def _parse_mapping(rows, index, indent, source):
    result = {}
    while index < len(rows):
        number, actual, text = rows[index]
        if actual < indent:
            break
        if actual > indent:
            raise SpecError(f'{source}:{number}: unexpected indentation '
                            f'{actual}, expected {indent}')
        split = _split_key(text)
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
            result[key] = _scalar(rest, source, number)
            index += 1
            continue
        if index + 1 >= len(rows) or rows[index + 1][1] <= indent:
            raise SpecError(f'{source}:{number}: {key!r} has no value')
        result[key], index = _parse_block(rows, index + 1, rows[index + 1][1], source)
    return result, index


def _parse_sequence(rows, index, indent, source):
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
            value, index = _parse_block(rows, index + 1, rows[index + 1][1], source)
            items.append(value)
            continue
        if _split_key(remainder) is None:
            items.append(_scalar(remainder, source, number))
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
        value, consumed = _parse_mapping(nested, 0, indent + 2, source)
        if consumed != len(nested):
            line, _, stray = nested[consumed]
            raise SpecError(f'{source}:{line}: unexpected indentation in a '
                            f'sequence item: {stray!r}')
        items.append(value)
        index = following
    return items, index


def parse_document(text, source='<memory>'):
    """Parse the dialect into plain dicts and lists, imposing no schema.

    The MPN map is a YAML document too, so the grammar lives in exactly one place
    and this is how the other readers reach it.
    """
    rows = _rows(text, source)
    if rows[0][1] != 0:
        raise SpecError(f'{source}:{rows[0][0]}: the document is indented; a '
                        f'top-level key must start in column 0')
    value, index = _parse_block(rows, 0, 0, source)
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
        'component_count': len(spec['components']),
        'net_count': len(spec['nets']),
        'terminal_count': sum(len(net['terminals']) for net in spec['nets']),
        'path': spec.get('path'),
    }
