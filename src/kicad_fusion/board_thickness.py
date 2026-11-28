"""Board thickness: declared, never silently defaulted; set by a person, with a record.

A board's thickness is a board constraint.  A fabricator builds to it, the 3D
export hangs every bottom-side part off it, and no file format forces anyone to
state it: the engine fills in its own default when nothing does, and from then on
the default reads exactly like a decision.  This module is the one place that
names that default, so everything else can say where a value came from:

- ``declaration`` -- the thickness a synthesized board is written with, and
  whether the spec stated it (``stated``) or the engine default was written in its
  place (``not_verified``).
- ``read`` -- what a ``.kicad_pcb`` declares: ``(general (thickness ...))`` and,
  when the board carries a detailed ``(setup (stackup ...))``, that stack's own
  sum.  The two can disagree, and the engine then exports the stack, not the
  general value -- which is why ``set`` refuses to leave them disagreeing.
- ``source_stack`` -- what an EAGLE/Fusion source document says about its layer
  stack, computed and labelled as computed: the legacy ``layerSetup`` /
  ``mtCopper`` / ``mtIsolate`` parameters and, when present, the per-layer
  ``layerstackup`` table.  Neither is applied to a board by this module.
- ``import_statement`` -- the two put side by side for an import report, so an
  importer's default can never pass as a design fact.
- ``thickness_mm`` -- the one reader of a thickness somebody typed.  The spec key
  and the command line both go through it: a plain positive decimal (no sign, no
  exponent, no digit separator, no unit) inside a stated range, or a refusal.
- ``set_thickness`` -- writes a NEW board file with the thickness a person
  decided, and ``<new board>.board-thickness.json`` beside it: who, when, the old
  and new value, and the hashes of both files.  It refuses without
  ``--authorized-by`` and a real calendar ``--date``, and never writes its input.
- ``check`` -- the board against its record.  Exit 0 only when a record names a
  person and a date, is bound to exactly these board bytes, and the board carries
  the recorded thickness.  5 when the thickness differs (a silent edit), when the
  board's stack contradicts its own general thickness (with or without a record),
  or when the board is not the bytes the record is bound to.  6 when no decision
  is recorded, or the record names no person, no date or no board bytes
  (``not_verified``, never a pass).  2 on a tooling failure.
- ``bind`` -- after later work on a board: appends the board's present hash to
  its record, by a named person on a date, and only when the board still carries
  the recorded thickness.  It changes no board and no decision.

Why ``check`` is bound to bytes.  A number is not a decision: a record that only
has to state the value the board already carries is satisfied by the engine
default, by a file copied from beside another board, and by a record nobody
signed.  So the record is checked for who and when, and against the sha256 of
the board it was made about; a board that has moved on is a finding until a
person binds the record to it again.

The stack rule ``set`` implements -- nothing is scaled silently.  The engine counts
a board's thickness as copper + dielectric + solder mask of its stack.  When the
board has a detailed stack whose sum differs from the new thickness, ``set``
writes nothing and exits 5 naming every layer and the difference.  The way
through is ``--dielectric-plan``: a JSON object mapping a dielectric layer's name
to its new thickness (a list for a layer with sublayers).  Only dielectric layers
may be named -- copper weight and mask are separate fabrication decisions -- and
the planned stack must sum to the new thickness, or that is exit 5 as well.

The thickness is the designer's requirement, not a fabricator's confirmation:
every record carries ``fabricator_confirmed: false``.

CLI: ``python -m kicad_fusion.board_thickness set <board.kicad_pcb> <mm> --out
<new.kicad_pcb> --authorized-by NAME --date YYYY-MM-DD [--dielectric-plan
plan.json] [--min-mm MM] [--max-mm MM] | check <board.kicad_pcb> | bind
<board.kicad_pcb> --authorized-by NAME --date YYYY-MM-DD | show
<board.kicad_pcb> | source <board.brd>``.
"""

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .ir.eagle_compat import EagleCompatError, _copper_stack
from .ir.sexpr import Node, Q, SExprError, atoms, child, children, parse

__all__ = ['BoardThicknessError', 'ThicknessFinding', 'ENGINE_DEFAULT_MM',
           'THICKNESS_MIN_MM', 'THICKNESS_MAX_MM', 'thickness_mm', 'accepted_range_mm',
           'iso_date',
           'declaration', 'read', 'source_stack', 'import_statement',
           'source_stackup', 'with_source_stack',
           'set_thickness', 'check', 'bind', 'engine_outer_allowance_mm',
           'format_mm']

EXIT_OK, EXIT_FINDINGS, EXIT_NOT_VERIFIED, EXIT_TOOLING = 0, 5, 6, 2

# The engine's own default: what a board gets when neither its file nor the
# importer that wrote it states a thickness.  It is named here, once, so that a
# writer falling back to it has to say so; it is never a design value.  Re-check:
# ``tests/test_board_thickness_engine.py`` imports a source that states no stack
# and reads this figure back from the board the importer wrote.
ENGINE_DEFAULT_MM = 1.6

# Two thicknesses are the same thickness within a nanometre: the engine stores
# lengths as integer nanometres, so anything closer is one stored value.
TOLERANCE_MM = 1e-6

RECORD_SUFFIX = '.board-thickness.json'
RECORD_KIND = 'board_thickness_decision'

# The range a stated board thickness is accepted in, unless the caller states
# another.  It is a guard against a slipped key -- 100 and 0.01 are caught, 1.6
# typed for 1.0 is not -- and not a fabrication rule: no fabricator's limits are
# implied.  A board outside it is set by stating the range (``--min-mm`` /
# ``--max-mm``), and the record carries the range that was used.
THICKNESS_MIN_MM, THICKNESS_MAX_MM = 0.1, 10.0

# A thickness as a person may type it: digits, optionally a point and more
# digits.  ASCII digits only, so a string the eye reads one way is never parsed
# another: no sign, no exponent, no ``_`` separator, no unit, no whitespace.
# It is the spec grammar's own number token without the sign.
_PLAIN_DECIMAL = re.compile(r'[0-9]+(?:\.[0-9]+)?')
_ISO_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_SHA256 = re.compile(r'[0-9a-f]{64}')

# The layer kinds the engine adds up to a board thickness.  Silkscreen and paste
# carry no thickness in the stack and are not part of it.
_COUNTED = ('copper', 'dielectric', 'solder_mask')
STACK_RULE = ('board thickness = copper + dielectric + solder mask of the stack; '
              'a stack that sums to another total is refused unless a dielectric '
              'plan makes it sum to the new thickness; nothing is scaled silently')


class BoardThicknessError(ValueError):
    """A board, plan or request that cannot be used as asked (exit 2)."""


class ThicknessFinding(Exception):
    """The request is understood and refused on its merits (exit 5)."""

    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _is_number(value):
    """A number that arrived as a number: JSON's or the spec grammar's, not text."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _positive(value, what):
    """A positive, finite length that arrived as a number -- never as text.

    Nothing a person states reaches a bare ``float()``: it reads ``1_0`` as ten
    and ``1e1`` as ten, and either is a typing slip to the person who wrote it.
    (The tokens of a board file and of a source document are still read with it;
    those are written by tools, and how the engine reads an odd one is not
    established here.)
    """
    if not _is_number(value):
        raise BoardThicknessError(f'{what} must be a number of millimetres, '
                                  f'found {value!r}')
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise BoardThicknessError(f'{what} must be a positive, finite number of '
                                  f'millimetres, found {value!r}')
    return number


def _plain_decimal(text, what):
    """The number a plain decimal spells, or a refusal that names the spelling."""
    if not isinstance(text, str) or not _PLAIN_DECIMAL.fullmatch(text):
        raise BoardThicknessError(
            f'{what} {text!r} must be written as a plain decimal number of '
            f'millimetres (for example 1.0): digits and at most one point, with no '
            f'sign, exponent, digit separator, unit or space')
    number = float(text)
    if number <= 0:
        raise BoardThicknessError(f'{what} must be a positive number of millimetres, '
                                  f'found {text!r}')
    return number


def _stated(value, what, typed):
    """A length somebody stated: a number, or (``typed``) a plain decimal's text."""
    if isinstance(value, str):
        if not typed:
            raise BoardThicknessError(f'{what} must be a number of millimetres, '
                                      f'found the text {value!r}')
        return _plain_decimal(value, what)
    return _positive(value, what)


def accepted_range_mm(minimum_mm=None, maximum_mm=None, typed=False):
    """``(low, high)``: the range a stated thickness is accepted in.

    Either bound left out is the module's (``THICKNESS_MIN_MM``,
    ``THICKNESS_MAX_MM``); a stated bound is read as strictly as a thickness.
    """
    low = THICKNESS_MIN_MM if minimum_mm is None else _stated(
        minimum_mm, 'the lower bound of the accepted range', typed)
    high = THICKNESS_MAX_MM if maximum_mm is None else _stated(
        maximum_mm, 'the upper bound of the accepted range', typed)
    if not low < high:
        raise BoardThicknessError(f'the accepted range, {_fmt(low)} to {_fmt(high)} mm, '
                                  f'is empty')
    return low, high


def thickness_mm(value, what='the board thickness', *, minimum_mm=None, maximum_mm=None,
                 typed=False, restate_with='minimum_mm / maximum_mm'):
    """A board thickness somebody stated, in millimetres -- or a refusal.

    The one reader for a thickness a person wrote, shared by the spec key and
    the command line so the two cannot disagree about a spelling.  ``value`` is
    a number as the spec grammar produced it or, with ``typed=True``, the text
    of a command-line argument, which must be a plain decimal: ``1_0``, ``1e1``,
    ``+1.0``, ``1.0mm`` and ``' 1.0'`` are refused rather than read.  Text is
    refused outright without ``typed``, as the spec refuses a quoted number.

    ``minimum_mm`` and ``maximum_mm`` are inputs (:func:`accepted_range_mm`);
    a value outside them is refused with the range named, and with
    ``restate_with`` -- how this caller's user states another range.  Raises
    :class:`BoardThicknessError`.
    """
    low, high = accepted_range_mm(minimum_mm, maximum_mm, typed)
    number = _stated(value, what, typed)
    if not low <= number <= high:
        raise BoardThicknessError(
            f'{what} {_fmt(number)} mm is outside the accepted range of {_fmt(low)} to '
            f'{_fmt(high)} mm; a board that really is that thick or thin states its '
            f'own range ({restate_with})')
    return number


def iso_date(value, what='the date'):
    """``value`` when it is a real calendar date written YYYY-MM-DD, else a refusal.

    The pattern alone accepts the 30th of February; the calendar alone accepts
    spellings without hyphens and week dates.  Both are asked.
    """
    if isinstance(value, str) and _ISO_DATE.fullmatch(value):
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            pass
        else:
            return value
    raise BoardThicknessError(f'{what} must be a real calendar date written '
                              f'YYYY-MM-DD, found {value!r}')


def _named(value):
    return isinstance(value, str) and bool(value.strip())


def _fmt(value):
    """A length as the board file spells it: no exponent, no trailing zeros."""
    text = f'{float(value):.6f}'.rstrip('0').rstrip('.')
    return text or '0'


format_mm = _fmt


def _same(a, b):
    return a is not None and b is not None and abs(a - b) <= TOLERANCE_MM


# -- what a synthesized board is written with --------------------------------

def declaration(stated_mm):
    """The thickness to write for a spec that states ``stated_mm`` (or nothing).

    A spec that states none still needs a board file, and the engine applies its
    default to a file that says nothing, silently (measured: such a board is
    exported at the default).  So the default is written explicitly and labelled
    for what it is: ``status`` is ``not_verified`` and stays that way until the
    spec states a thickness.  No caller may turn this into a pass.
    """
    if stated_mm is None:
        return {'value_mm': ENGINE_DEFAULT_MM, 'origin': 'engine_default',
                'status': 'not_verified',
                'label': 'not stated by the spec: engine default'}
    # A number, never text.  The accepted range is asked where a person states the
    # value -- the spec loader, which may carry its own range -- and not again here.
    return {'value_mm': _positive(stated_mm, 'board_thickness_mm'), 'origin': 'spec',
            'status': 'stated', 'label': 'stated by the spec'}


# -- reading a board ----------------------------------------------------------

def _end(text, start):
    """Index just past the list opening at ``text[start]``; strings respected."""
    depth, index, quoted, size = 0, start, False, len(text)
    while index < size:
        character = text[index]
        if quoted:
            if character == '\\':
                index += 2
                continue
            if character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character == '(':
            depth += 1
        elif character == ')':
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise BoardThicknessError('the board text is not a balanced expression')


_TAG = re.compile(r'\(\s*([^\s()"]+)')


def _child_spans(text, start, end):
    """``(tag, start, end)`` of every direct child list of the list at ``start``."""
    spans, index, quoted = [], start + 1, False
    while index < end - 1:
        character = text[index]
        if quoted:
            if character == '\\':
                index += 2
                continue
            if character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character == '(':
            stop = _end(text, index)
            match = _TAG.match(text, index)
            spans.append((match.group(1) if match else '', index, stop))
            index = stop
            continue
        index += 1
    return spans


def _one(spans, tag, where):
    found = [span for span in spans if span[0] == tag]
    if len(found) > 1:
        raise BoardThicknessError(f'{where} carries {len(found)} ({tag} ...) lists')
    return found[0] if found else None


def _locate(text):
    """Where the thickness tokens of a board live in its text."""
    start = text.find('(')
    if start < 0:
        raise BoardThicknessError('not a KiCad board: no expression found')
    root = (start, _end(text, start))
    match = _TAG.match(text, start)
    if not match or match.group(1) != 'kicad_pcb':
        raise BoardThicknessError('not a KiCad board: root is not (kicad_pcb ...)')
    top = _child_spans(text, *root)
    general = _one(top, 'general', 'the board')
    thickness = None
    if general is not None:
        thickness = _one(_child_spans(text, general[1], general[2]), 'thickness',
                         '(general ...)')
    setup = _one(top, 'setup', 'the board')
    stackup = None
    if setup is not None:
        stackup = _one(_child_spans(text, setup[1], setup[2]), 'stackup', '(setup ...)')
    return {'general': general, 'thickness': thickness, 'stackup': stackup}


def _kind(name, type_text):
    lowered = (type_text or '').lower()
    if lowered == 'copper' or name.endswith('.Cu'):
        return 'copper'
    if 'solder mask' in lowered or name.endswith('.Mask'):
        return 'solder_mask'
    if lowered in ('core', 'prepreg') or name.lower().startswith('dielectric'):
        return 'dielectric'
    return 'other'


def _stack_layers(text, stackup):
    """The stack's layers, each with the text span of every thickness it states."""
    layers = []
    for tag, start, stop in _child_spans(text, stackup[1], stackup[2]):
        if tag != 'layer':
            continue
        try:
            node = parse(text[start:stop])
        except SExprError as error:
            raise BoardThicknessError(f'unreadable stack layer: {error}') from None
        name = str(node[1]) if len(node) > 1 and not isinstance(node[1], Node) else ''
        type_node = child(node, 'type')
        type_text = str(type_node[1]) if type_node is not None and len(type_node) > 1 else ''
        spans, values = [], []
        for inner_tag, inner_start, inner_stop in _child_spans(text, start, stop):
            if inner_tag != 'thickness':
                continue
            leaves = atoms(parse(text[inner_start:inner_stop]))
            if not leaves:
                raise BoardThicknessError(f'stack layer {name!r} has an empty thickness')
            try:
                values.append(float(leaves[0]))
            except ValueError:
                raise BoardThicknessError(
                    f'stack layer {name!r} has a non-numeric thickness') from None
            spans.append((inner_start, inner_stop))
        layers.append({'name': name, 'type': type_text, 'kind': _kind(name, type_text),
                       'thickness_mm': values, '_spans': spans})
    return layers


def _stack_report(layers):
    counted = [layer for layer in layers if layer['kind'] in _COUNTED]
    total = sum(sum(layer['thickness_mm']) for layer in counted)
    by_kind = {kind: round(sum(sum(layer['thickness_mm']) for layer in counted
                               if layer['kind'] == kind), 6) for kind in _COUNTED}
    return {
        'layers': [{key: value for key, value in layer.items() if not key.startswith('_')}
                   for layer in layers],
        'sum_mm': round(total, 6), 'by_kind_mm': by_kind,
        'counted': 'copper + dielectric + solder mask',
    }


def _text(source):
    if isinstance(source, Path):
        return source.read_text(encoding='utf-8-sig')
    if isinstance(source, str) and not source.lstrip(' \t\r\n\ufeff').startswith('('):
        return Path(source).read_text(encoding='utf-8-sig')
    return source


def read(source):
    """What a board declares about its thickness (path or board text).

    ``general_mm`` is ``(general (thickness ...))`` or ``None``.  ``stackup`` is
    ``None`` for a board with no detailed stack, else its layers and their sum.
    ``effective_mm`` is the thickness the engine works with: the stack's sum when
    a stack is present, the general value otherwise (measured, see
    docs/findings.md).  ``consistent`` is ``None`` when there is nothing to
    compare, and ``False`` is a board that says two different things.
    """
    text = _text(source)
    where = _locate(text)
    general_mm = None
    if where['thickness'] is not None:
        leaves = atoms(parse(text[where['thickness'][1]:where['thickness'][2]]))
        try:
            general_mm = float(leaves[0]) if leaves else None
        except ValueError:
            raise BoardThicknessError('(general (thickness ...)) is not a number') from None
    stackup = None
    if where['stackup'] is not None:
        stackup = _stack_report(_stack_layers(text, where['stackup']))
    consistent = None
    if stackup is not None and general_mm is not None:
        consistent = _same(stackup['sum_mm'], general_mm)
    effective = stackup['sum_mm'] if stackup is not None else general_mm
    return {'general_mm': general_mm, 'stackup': stackup, 'effective_mm': effective,
            'consistent': consistent, 'has_general': where['general'] is not None}


def engine_outer_allowance_mm(declared):
    """How much thinner than the declared thickness the exported body is.

    The engine exports the board body as everything between the two outer copper
    layers: every dielectric and every inner copper layer.  The outer copper and
    the solder mask of both faces are stacked around it, not inside it (measured
    on two- and four-layer boards, with a heavier inner copper to tell the two
    readings apart; see docs/findings.md).  With a detailed stack those figures
    are the stack's own; without one the engine builds its default stack around
    the general thickness, and the allowance is that default stack's outer copper
    and mask (``_DEFAULT_OUTER_MM``).  Returns ``None`` when the board declares no
    thickness at all.
    """
    if declared.get('stackup') is not None:
        layers = declared['stackup']['layers']
        copper = [layer for layer in layers if layer['kind'] == 'copper']
        outer = copper[:1] + (copper[-1:] if len(copper) > 1 else [])
        mask = [layer for layer in layers if layer['kind'] == 'solder_mask']
        return round(sum(sum(layer['thickness_mm']) for layer in outer + mask), 6)
    if declared.get('general_mm') is None:
        return None
    return _DEFAULT_OUTER_MM


# The engine's default stack for a board whose file carries none: each copper
# layer and each solder mask it puts around the dielectric.  Measured through an
# export, not assumed (docs/findings.md, "board thickness"); ``review.thickness3d``
# re-measures it on any board, and reports a finding when an export disagrees.
_DEFAULT_COPPER_MM = 0.035
_DEFAULT_MASK_MM = 0.01
_DEFAULT_OUTER_MM = round(2 * _DEFAULT_COPPER_MM + 2 * _DEFAULT_MASK_MM, 6)


# -- what a source document says ----------------------------------------------

_LENGTH = re.compile(r'^\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(mm|mil|mic|inch|in)?\s*$')
_TO_MM = {None: 1.0, 'mm': 1.0, 'mil': 0.0254, 'mic': 0.001, 'inch': 25.4, 'in': 25.4}


def _length_mm(text):
    match = _LENGTH.match(text or '')
    if not match:
        return None
    return float(match.group(1)) * _TO_MM[match.group(2)]


def _legacy_stack(rules):
    """The stack the legacy design-rule parameters describe, summed by layer number.

    ``layerSetup`` is read with the importer's own reader, so a blind-via
    notation is not mistaken for extra layers.  The rule is the legacy tool's:
    entry *n* of ``mtCopper`` is copper layer *n*, entry *n* of ``mtIsolate`` the
    isolation below it.  A native document numbers its layers past the end of
    those lists; then the rule has no entry to read and the answer is
    ``not_resolvable`` -- the same figures read by stack position are given
    beside it, labelled as a reading, and never used as the source's statement.
    """
    setup = rules.get('layerSetup')
    copper_text, isolate_text = rules.get('mtCopper'), rules.get('mtIsolate')
    if setup is None or copper_text is None or isolate_text is None:
        return {'status': 'not_stated',
                'reason': 'the source carries no layerSetup with mtCopper and mtIsolate'}
    report = {'layer_setup': setup,
              'rule': 'copper layer n takes entry n of mtCopper; the isolation below it '
                      'takes entry n of mtIsolate; the last layer has none below it',
              'label': 'sum of the legacy design-rule parameters for the layers in use'}
    try:
        layers = _copper_stack(setup)
    except EagleCompatError as error:
        return dict(report, status='not_resolvable', reason=str(error))
    report['layers_in_use'] = layers
    copper = [_length_mm(part) for part in copper_text.split()]
    isolate = [_length_mm(part) for part in isolate_text.split()]
    if len(layers) < 2:
        return dict(report, status='not_resolvable',
                    reason='layerSetup does not name at least two copper layers')

    def summed(indices):
        rows, total = [], 0.0
        for position, (number, index) in enumerate(zip(layers, indices)):
            last = position == len(layers) - 1
            thickness = copper[index - 1] if 1 <= index <= len(copper) else None
            below = None if last else (isolate[index - 1]
                                       if 1 <= index <= len(isolate) else None)
            if thickness is None or (below is None and not last):
                return None, number
            rows.append({'layer': number, 'copper_mm': thickness,
                         'isolation_below_mm': below})
            total += thickness + (below or 0.0)
        return rows, round(total, 6)

    rows, total = summed(layers)
    if rows is None:
        by_position, position_total = summed(range(1, len(layers) + 1))
        reading = {} if by_position is None else {
            'by_position_sum_mm': position_total,
            'by_position_note': 'a reading, not a statement: the k-th copper layer of '
                                'the stack given entry k of each list'}
        return dict(report, status='not_resolvable', **reading,
                    reason=f'layer {total} of layerSetup has no entry in the '
                           f'{len(copper)} mtCopper / {len(isolate)} mtIsolate values')
    return dict(report, status='computed', rows=rows, sum_mm=total,
                copper_mm=round(sum(row['copper_mm'] for row in rows), 6),
                isolation_mm=round(sum(row['isolation_below_mm'] or 0.0 for row in rows), 6))


_TABLE_KINDS = {'signal': 'copper', 'plane': 'copper', 'mixed': 'copper',
                'prepreg': 'dielectric', 'core': 'dielectric', 'dielectric': 'dielectric',
                'solder mask': 'solder_mask', 'surface finish': 'surface_finish',
                'silk screen': 'silk_screen'}


def _table_stack(element):
    """The per-layer stack table a native source document carries, if any."""
    if element is None:
        return {'status': 'not_stated', 'reason': 'the source carries no layer stack table'}
    rows, sums, unknown, missing = [], {}, [], []
    for layer in element.findall('layerdef'):
        type_text = layer.get('type') or ''
        kind = _TABLE_KINDS.get(type_text.lower())
        material = layer.find('material')
        thickness = _length_mm(material.get('thickness')) if material is not None else None
        rows.append({'name': layer.get('name'), 'type': type_text, 'kind': kind,
                     'thickness_mm': thickness})
        if kind is None:
            unknown.append(type_text)
        elif thickness is None:
            if kind in ('copper', 'dielectric'):
                missing.append(layer.get('name'))
        else:
            sums[kind] = sums.get(kind, 0.0) + thickness
    report = {'name': element.get('name'), 'rows': rows,
              'label': 'sum of the source layer stack table, by layer kind'}
    if unknown or missing or not rows:
        return dict(report, status='not_resolvable',
                    reason='layer type(s) not understood: %s; copper or dielectric '
                           'layer(s) without a thickness: %s'
                           % (sorted(set(unknown)) or 'none', missing or 'none'))
    by_kind = {kind: round(value, 6) for kind, value in sorted(sums.items())}
    structural = by_kind.get('copper', 0.0) + by_kind.get('dielectric', 0.0)
    return dict(report, status='computed', by_kind_mm=by_kind,
                copper_plus_dielectric_mm=round(structural, 6),
                all_layers_mm=round(sum(by_kind.values()), 6),
                sum_mm=round(structural, 6),
                sum_basis='copper + dielectric (surface finish and solder mask listed '
                          'separately in by_kind_mm)')


def source_stack(xml_bytes):
    """What an EAGLE/Fusion board document states about its layer stack.

    Two statements can exist and they are reported separately, because they can
    disagree: the legacy parameters every such document carries, and the layer
    stack table a native document adds.  Each is ``computed`` (with its sum),
    ``not_stated`` or ``not_resolvable`` (with the reason).  Nothing here decides
    which of them, if either, is the design intent -- a tool's template default
    is written in exactly the same place as a designer's decision.
    """
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise BoardThicknessError(f'source is not parseable as XML: {error}') from None
    rules_node = root.find('drawing/board/designrules')
    if rules_node is None:
        missing = {'status': 'not_stated', 'reason': 'the source carries no design rules'}
        return {'legacy_parameters': missing, 'layer_stack_table': dict(missing),
                'statements_agree': None}
    rules = {param.get('name'): param.get('value') for param in rules_node.findall('param')}
    legacy = _legacy_stack(rules)
    table = _table_stack(rules_node.find('layerstackup'))
    agree = None
    if legacy['status'] == 'computed' and table['status'] == 'computed':
        agree = _same(legacy['sum_mm'], table['sum_mm'])
    return {'legacy_parameters': legacy, 'layer_stack_table': table,
            'statements_agree': agree}


def import_statement(written_mm, source):
    """The thickness an importer wrote, beside what the source says.

    ``status`` is one of exactly two readings of the source -- ``not stated by
    source: engine default`` or ``source stack sum X mm`` -- and ``board_carries``
    says what the board file actually holds, which for an importer that does not
    read the stack is the engine default either way.  ``verified`` is always
    false: neither a default nor a sum is a fabricator's confirmation.
    """
    table, legacy = source['layer_stack_table'], source['legacy_parameters']
    chosen = None
    if table['status'] == 'computed':
        chosen = ('layer stack table', table['sum_mm'])
    elif legacy['status'] == 'computed':
        chosen = ('legacy design-rule parameters', legacy['sum_mm'])
    is_default = _same(written_mm, ENGINE_DEFAULT_MM)
    if written_mm is None:
        carries = 'no thickness'
    elif chosen is not None and _same(written_mm, chosen[1]):
        carries = 'the source stack sum'
    elif is_default:
        carries = 'engine default'
    else:
        carries = 'a value that is neither the engine default nor the source stack sum'
    if chosen is None:
        status = 'not stated by source: engine default' if is_default or written_mm is None \
            else 'not stated by source: importer wrote %s mm' % _fmt(written_mm)
    else:
        status = 'source stack sum %s mm' % _fmt(chosen[1])
    return {
        'written_by_importer_mm': written_mm,
        'engine_default_mm': ENGINE_DEFAULT_MM,
        'board_carries': carries,
        'status': status,
        'source_sum_mm': chosen[1] if chosen else None,
        'source_sum_basis': chosen[0] if chosen else None,
        'source_sum_applied_to_board': bool(chosen) and _same(written_mm, chosen[1]),
        'source_statements_agree': source['statements_agree'],
        'source': source,
        'verified': False,
        'note': 'the importer does not read the source layer stack; the board thickness '
                'changes only by a recorded decision (python -m '
                'kicad_fusion.board_thickness set)',
    }


# -- carrying a source stack over ---------------------------------------------

#: Source surface-finish types and the name KiCad's stackup gives the same finish.
_KICAD_FINISH = {'hasl-leadfree': 'HAL lead-free', 'hasl': 'HAL SnPb', 'enig': 'ENIG',
                 'enepig': 'ENEPIG', 'osp': 'OSP', 'immersion silver': 'Immersion silver',
                 'immersion tin': 'Immersion tin', 'immersion gold': 'Immersion gold',
                 'hard gold': 'Hard gold'}


def _number(material, *names):
    for name in names:
        text = material.get(name) if material is not None else None
        if text:
            try:
                return float(text)
            except ValueError:
                continue
    return None


def _electrical(node, material, first, second):
    epsilon = _number(material, *first)
    loss = _number(material, *second)
    if epsilon is not None:
        node.append(Node(['epsilon_r', _fmt(epsilon)]))
    if loss is not None:
        node.append(Node(['loss_tangent', _fmt(loss)]))


def source_stackup(xml_bytes, copper_names, board_layers=()):
    """A KiCad ``(stackup ...)`` built layer for layer from a source's layer stack table.

    ``copper_names`` are the board's copper layers top to bottom (``F.Cu``, ``In1.Cu`` ..,
    ``B.Cu``); the table's signal layers map onto them by position. Its cores and prepregs
    become ``dielectric N`` with thickness, material, permittivity and loss; its masks
    ``F.Mask``/``B.Mask`` (the side is where they sit: before the first or after the last
    copper layer); its silk screens the silk layers; its surface finish the stack's
    ``copper_finish``. ``board_layers`` adds the paste layers the board has, where KiCad
    writes them. Returns ``(Node, report)``. A table that is missing or unreadable, or whose
    copper count differs from the board's, raises -- nothing is filled in.
    """
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise BoardThicknessError(f'source is not parseable as XML: {error}') from None
    element = root.find('drawing/board/designrules/layerstackup')
    table = _table_stack(element)
    if table['status'] != 'computed':
        raise BoardThicknessError('the source layer stack table cannot be carried over: %s'
                                  % table.get('reason', table['status']))
    layers = element.findall('layerdef')
    kinds = [_TABLE_KINDS.get((layer.get('type') or '').lower()) for layer in layers]
    copper_rows = [i for i, kind in enumerate(kinds) if kind == 'copper']
    if len(copper_rows) != len(copper_names):
        raise BoardThicknessError('the source stack has %d copper layers, the board %d'
                                  % (len(copper_rows), len(copper_names)))
    first = copper_rows[0]
    rows, finishes, dielectric, copper_index = [], set(), 0, 0
    paste = {'F.Paste': 'F.Paste' in board_layers, 'B.Paste': 'B.Paste' in board_layers}
    for index, (layer, kind) in enumerate(zip(layers, kinds)):
        material = layer.find('material')
        thickness = _length_mm(material.get('thickness')) if material is not None else None
        name = material.get('name') if material is not None else None
        top = index < first
        face, word = ('F', 'Top') if top else ('B', 'Bottom')
        if kind == 'silk_screen':
            rows.append(Node(['layer', Q(face + '.SilkS'), Node(['type', Q(word + ' Silk Screen')])]))
        elif kind == 'solder_mask':
            if top and paste['F.Paste']:
                rows.append(Node(['layer', Q('F.Paste'), Node(['type', Q('Top Solder Paste')])]))
                paste['F.Paste'] = False
            node = Node(['layer', Q(face + '.Mask'), Node(['type', Q(word + ' Solder Mask')])])
            if thickness is not None:
                node.append(Node(['thickness', _fmt(thickness)]))
            if name:
                node.append(Node(['material', Q(name)]))
            _electrical(node, material, ('dielectric_constant', 'dielectric_constant_1g'),
                        ('dissipation_factor', 'dissipation_factor_1g'))
            rows.append(node)
            if not top and paste['B.Paste']:
                rows.append(Node(['layer', Q('B.Paste'), Node(['type', Q('Bottom Solder Paste')])]))
                paste['B.Paste'] = False
        elif kind == 'surface_finish':
            finishes.add((material.get('type') or '').lower() if material is not None else '')
        elif kind == 'copper':
            rows.append(Node(['layer', Q(copper_names[copper_index]), Node(['type', Q('copper')]),
                              Node(['thickness', _fmt(thickness)])]))
            copper_index += 1
        elif kind == 'dielectric':
            dielectric += 1
            prepreg = (layer.get('type') or '').lower() == 'prepreg'
            node = Node(['layer', Q('dielectric %d' % dielectric), Node(['type', Q('prepreg' if prepreg else 'core')]),
                         Node(['thickness', _fmt(thickness)])])
            if name:
                node.append(Node(['material', Q(name)]))
            _electrical(node, material, ('dielectric_constant_1g', 'dielectric_constant'),
                        ('dissipation_factor_1g', 'dissipation_factor'))
            rows.append(node)
    finishes.discard('')
    if len(finishes) > 1:
        raise BoardThicknessError('the source stack names two surface finishes: %s' % sorted(finishes))
    finish = next(iter(finishes), None)
    kicad_finish = _KICAD_FINISH.get(finish) if finish else 'None'
    if kicad_finish is None:
        raise BoardThicknessError('surface finish %r has no KiCad name here (_KICAD_FINISH)' % finish)
    stack = Node(['stackup', *rows, Node(['copper_finish', Q(kicad_finish)]),
                  Node(['dielectric_constraints', 'no'])])
    report = dict(source_table=table, copper_layers=list(copper_names), dielectric_layers=dielectric,
                  copper_finish=kicad_finish, source_finish=finish,
                  not_carried=['silk screen colour and process', 'surface finish thickness (KiCad has none)'])
    return stack, report


def with_source_stack(board_text, xml_bytes):
    """``(new board text, report)``: the board with the source's layer stack as its detailed
    stackup, and its general thickness set to that stack's sum by the engine's rule (copper +
    dielectric + solder mask), so the two agree. A stackup the board had is replaced."""
    from .ir.sexpr import dumps
    tree = parse(board_text)
    names = [str(row[1]) for row in child(tree, 'layers')[1:] if isinstance(row, list) and len(row) > 1]
    copper = [n for n in names if n.endswith('.Cu')]
    copper = ([n for n in copper if n == 'F.Cu'] + [n for n in copper if n not in ('F.Cu', 'B.Cu')]
              + [n for n in copper if n == 'B.Cu'])
    stack, report = source_stackup(xml_bytes, copper, names)
    setup = child(tree, 'setup')
    if setup is None:
        raise BoardThicknessError('the board has no (setup ...) section to carry a stackup')
    for old in [c for c in setup[1:] if isinstance(c, list) and c and c[0] == 'stackup']:
        setup.remove(old)
    setup.insert(1, stack)
    total = read(dumps(tree))['stackup']['sum_mm']
    general = child(tree, 'general')
    leaf = child(general, 'thickness') if general is not None else None
    if leaf is None:
        raise BoardThicknessError('the board has no (general (thickness ...)) to set')
    leaf[1] = _fmt(total)
    text = dumps(tree) + '\n'
    after = read(text)
    if not after['consistent']:
        raise BoardThicknessError('the board stack and its general thickness disagree after the change')
    report.update(kicad_thickness_mm=after['general_mm'], kicad_stack_by_kind_mm=after['stackup']['by_kind_mm'])
    return text, report


# -- setting it, with a record -------------------------------------------------

def _record_path(board):
    board = Path(board)
    return board.with_name(board.stem + RECORD_SUFFIX)


def _load_plan(plan):
    """A dielectric plan as ``{layer name: [thickness, ...]}``, or raise."""
    if plan is None:
        return None
    if isinstance(plan, (str, Path)):
        try:
            plan = json.loads(Path(plan).read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise BoardThicknessError(f'unreadable dielectric plan: {error}') from None
    if not isinstance(plan, dict) or not plan:
        raise BoardThicknessError('a dielectric plan is a JSON object mapping a '
                                  'dielectric layer name to its thickness in mm')
    loaded = {}
    for name, value in plan.items():
        values = value if isinstance(value, list) else [value]
        if not values:
            raise BoardThicknessError(f'dielectric plan entry {name!r} is empty')
        loaded[str(name)] = [_positive(item, f'dielectric plan entry {name!r}')
                             for item in values]
    return loaded


def _disagreement(layers, total, target):
    """The refusal detail: every counted layer, the sum, and how far off it is."""
    return {
        'stack_sum_mm': round(total, 6), 'requested_mm': target,
        'difference_mm': round(total - target, 6),
        'layers': [{'name': layer['name'], 'kind': layer['kind'],
                    'thickness_mm': layer['thickness_mm']}
                   for layer in layers if layer['kind'] in _COUNTED],
        'dielectric_layers': [layer['name'] for layer in layers
                              if layer['kind'] == 'dielectric'],
        'rule': STACK_RULE,
        'how_to_proceed': 'pass --dielectric-plan with a JSON object naming the new '
                          'thickness of each dielectric layer that changes, so that '
                          'the stack sums to the requested thickness',
    }


def _who_and_when(authorized_by, date, act):
    """The person and the date an act is recorded under, or a refusal."""
    if not _named(authorized_by):
        raise BoardThicknessError(f'{act} needs --authorized-by: it is a human decision')
    if date is None:
        raise BoardThicknessError(f'{act} needs --date YYYY-MM-DD')
    return authorized_by.strip(), iso_date(date, f'the date of {act}')


def set_thickness(board, thickness, output, authorized_by, date, dielectric_plan=None,
                  minimum_mm=None, maximum_mm=None):
    """Write ``output``: ``board`` with the thickness a person decided.

    Returns the record, which is also written beside ``output``.  Raises
    :class:`BoardThicknessError` for a request that cannot be carried out as
    asked and :class:`ThicknessFinding` when the board's own stack contradicts
    the requested thickness.  ``board`` is never written.

    ``thickness`` is a number, or the text of a command-line argument; either way
    it is read by :func:`thickness_mm`, the reader the spec key uses, inside
    ``minimum_mm`` .. ``maximum_mm`` (the module's range when left out).  The date
    is a real calendar date.  A request that fails either is refused before
    anything is read or written, so no record can carry a mistyped value.

    The edit is confined to the thickness tokens: the rest of the file keeps its
    bytes, and that is proved rather than assumed -- the written file is parsed
    again and must equal the input's tree with only those leaves replaced.
    """
    who, when = _who_and_when(authorized_by, date, 'setting a board thickness')
    target = thickness_mm(thickness, 'the board thickness', minimum_mm=minimum_mm,
                          maximum_mm=maximum_mm, typed=True,
                          restate_with='--min-mm / --max-mm')
    accepted = list(accepted_range_mm(minimum_mm, maximum_mm, typed=True))
    board, output = Path(board), Path(output)
    if not board.is_file():
        raise BoardThicknessError(f'no board at {board}')
    if output.exists():
        raise BoardThicknessError(f'{output} exists; the new board must be a new file')
    if output.resolve() == board.resolve():
        raise BoardThicknessError('the new board must not be its own input')
    if output.suffix != '.kicad_pcb':
        raise BoardThicknessError('the new board must be a .kicad_pcb file')
    record_path = _record_path(output)
    if record_path.exists():
        raise BoardThicknessError(f'{record_path} exists; refusing to replace a record')
    plan = _load_plan(dielectric_plan)

    raw = board.read_bytes()
    input_sha = hashlib.sha256(raw).hexdigest()
    bom = raw.startswith(b'\xef\xbb\xbf')
    text = raw[3:].decode('utf-8') if bom else raw.decode('utf-8')
    before = read(text)
    where = _locate(text)
    if where['general'] is None:
        raise BoardThicknessError('the board has no (general ...) section to carry '
                                  'a thickness')

    edits, planned = [], []
    if where['stackup'] is not None:
        layers = _stack_layers(text, where['stackup'])
        if plan:
            by_name = {}
            for layer in layers:
                by_name.setdefault(layer['name'], []).append(layer)
            for name, values in plan.items():
                matches = by_name.get(name)
                if not matches:
                    raise BoardThicknessError(
                        f'dielectric plan names {name!r}, which is not a layer of '
                        f'this stack')
                if len(matches) > 1:
                    raise BoardThicknessError(f'stack layer name {name!r} is ambiguous')
                layer = matches[0]
                if layer['kind'] != 'dielectric':
                    raise BoardThicknessError(
                        f'dielectric plan names {name!r}, a {layer["kind"]} layer; '
                        f'only dielectric layers may be changed here')
                if len(values) != len(layer['thickness_mm']):
                    raise BoardThicknessError(
                        f'dielectric plan gives {len(values)} thickness(es) for '
                        f'{name!r}, which has {len(layer["thickness_mm"])}')
                planned.append({'name': name, 'before_mm': list(layer['thickness_mm']),
                                'after_mm': list(values)})
                for span, value in zip(layer['_spans'], values):
                    edits.append((span, value))
                layer['thickness_mm'] = list(values)
        total = sum(sum(layer['thickness_mm']) for layer in layers
                    if layer['kind'] in _COUNTED)
        if not _same(total, target):
            detail = _disagreement(layers, total, target)
            raise ThicknessFinding(
                'the board stack sums to %s mm, not the requested %s mm; nothing '
                'was written' % (_fmt(total), _fmt(target)),
                dict(detail, verdict='stack_disagrees', plan_given=bool(plan)))
    elif plan:
        raise BoardThicknessError('a dielectric plan was given, but the board has no '
                                  'detailed stack to apply it to')

    replacements = []
    for (start, stop), value in edits:
        segment = text[start:stop]
        changed, count = re.subn(r'^(\(\s*thickness\s+)[^\s()]+', r'\g<1>' + _fmt(value),
                                 segment)
        if count != 1:
            raise BoardThicknessError('a stack thickness token could not be located')
        replacements.append((start, stop, changed))
    if where['thickness'] is not None:
        start, stop = where['thickness'][1], where['thickness'][2]
        changed, count = re.subn(r'^(\(\s*thickness\s+)[^\s()]+', r'\g<1>' + _fmt(target),
                                 text[start:stop])
        if count != 1:
            raise BoardThicknessError('the general thickness token could not be located')
        replacements.append((start, stop, changed))
    else:
        # A (general) that states nothing: the token is added, first, the way the
        # engine itself writes it.
        opening = _TAG.match(text, where['general'][1]).end()
        replacements.append((opening, opening, ' (thickness %s)' % _fmt(target)))
    result = text
    for start, stop, changed in sorted(replacements, reverse=True):
        result = result[:start] + changed + result[stop:]

    after = read(result)
    if not _same(after['general_mm'], target) or after['consistent'] is False:
        raise BoardThicknessError('the rewritten board does not carry the requested '
                                  'thickness; nothing was written')
    _prove_only_thickness_changed(text, result, target, planned)

    data = (b'\xef\xbb\xbf' if bom else b'') + result.encode('utf-8')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    if _sha(board) != input_sha:
        output.unlink()
        raise BoardThicknessError('the input board changed while it was being read')
    record = {
        'schema_version': 1, 'kind': RECORD_KIND,
        'authorized_by': who, 'date': when,
        'input': {'path': str(board), 'sha256': input_sha},
        'output': {'path': output.name, 'sha256': hashlib.sha256(data).hexdigest()},
        'old': {'general_mm': before['general_mm'],
                'stack_sum_mm': before['stackup']['sum_mm'] if before['stackup'] else None,
                'equals_engine_default': _same(before['general_mm'], ENGINE_DEFAULT_MM)},
        'new': {'general_mm': after['general_mm'],
                'stack_sum_mm': after['stackup']['sum_mm'] if after['stackup'] else None},
        'accepted_range_mm': accepted,
        'range_is_default': minimum_mm is None and maximum_mm is None,
        'dielectric_plan': planned or None,
        'stack_rule': STACK_RULE,
        'tokens_changed': len(replacements),
        'fabricator_confirmed': False,
        'note': 'the designer\'s required thickness, recorded as a decision; it is not '
                'a fabricator\'s confirmation of the stack',
    }
    record_path.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


def _prove_only_thickness_changed(before_text, after_text, target, planned):
    """Refuse a rewrite that touched anything but the thickness leaves."""
    try:
        old, new = parse(before_text), parse(after_text)
    except SExprError as error:
        raise BoardThicknessError(f'the board does not parse: {error}') from None
    general = child(old, 'general')
    leaf = child(general, 'thickness')
    if leaf is None:
        general.insert(1, Node(['thickness', _fmt(target)]))
    else:
        leaf[1] = _fmt(target)
    if planned:
        stack = child(child(old, 'setup'), 'stackup')
        by_name = {str(layer[1]): layer for layer in children(stack, 'layer')}
        for entry in planned:
            for node, value in zip(children(by_name[entry['name']], 'thickness'),
                                   entry['after_mm']):
                node[1] = _fmt(value)
    if old != new:
        raise BoardThicknessError('the rewrite changed more than the thickness; '
                                  'nothing was written')


def _load_record(record_path):
    """``(record, recorded_mm)`` of a record file that states a thickness, or raise.

    A file that is not JSON, not an object, or states no thickness as a number
    cannot be judged at all: that is a tooling failure.  What a readable record
    lacks to be a *decision* is :func:`_record_gaps`' subject, and not_verified.
    """
    try:
        record = json.loads(record_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise BoardThicknessError(f'unreadable record {record_path}: {error}') from None
    new = record.get('new') if isinstance(record, dict) else None
    number = new.get('general_mm') if isinstance(new, dict) else None
    if not _is_number(number) or not math.isfinite(number) or number <= 0:
        raise BoardThicknessError(f'unreadable record {record_path}: it states no '
                                  f'thickness (new.general_mm) as a positive number')
    return record, float(number)


def _is_date(value):
    try:
        iso_date(value)
    except BoardThicknessError:
        return False
    return True


def _is_sha(value):
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _record_gaps(record):
    """Everything a readable record lacks to be a decision bound to a board.

    A person, a date, and the bytes it was made about -- for the record itself
    and for every later binding it carries.  One gap is enough for
    ``not_verified``: the number alone is what the engine default also is.
    """
    gaps = []
    if record.get('kind') != RECORD_KIND:
        gaps.append('the record is not a board thickness decision (kind is %r)'
                    % (record.get('kind'),))
    if not _named(record.get('authorized_by')):
        gaps.append('the record names no person (authorized_by)')
    if not _is_date(record.get('date')):
        gaps.append('the record carries no real calendar date (date, YYYY-MM-DD)')
    output = record.get('output')
    if not (isinstance(output, dict) and _is_sha(output.get('sha256'))):
        gaps.append('the record is bound to no board bytes (output.sha256)')
    bindings = record.get('bindings', [])
    if not isinstance(bindings, list):
        gaps.append('the record\'s bindings are not a list')
        bindings = []
    for position, binding in enumerate(bindings, 1):
        if not (isinstance(binding, dict) and _is_sha(binding.get('board_sha256'))
                and _named(binding.get('authorized_by')) and _is_date(binding.get('date'))):
            gaps.append('binding %d of the record lacks a board hash, a person or a '
                        'real calendar date' % position)
    return gaps


def _bound_hashes(record):
    """The board hashes a gap-free record is bound to: its output, then each binding."""
    return [record['output']['sha256']] + [binding['board_sha256']
                                           for binding in record.get('bindings', [])]


def _judge(board):
    """The board against its record: everything ``check`` and ``bind`` both need.

    Returns ``(report, record, problems, gaps, unbound)``.  ``problems`` are
    findings about the thickness itself; ``gaps`` say why there is no decision to
    compare with; ``unbound`` is true when a decision exists and the board is
    not the bytes it is bound to.
    """
    board = Path(board)
    if not board.is_file():
        raise BoardThicknessError(f'no board at {board}')
    # One read: the hash and the declaration are about the same bytes.
    raw = board.read_bytes()
    text = raw.decode('utf-8-sig')
    if not text.lstrip().startswith('('):
        raise BoardThicknessError('not a KiCad board: no expression found')
    declared = read(text)
    report = {'board': str(board), 'board_sha256': hashlib.sha256(raw).hexdigest(),
              'general_mm': declared['general_mm'],
              'stack_sum_mm': declared['stackup']['sum_mm'] if declared['stackup'] else None,
              'stack_consistent': declared['consistent'],
              'equals_engine_default': _same(declared['general_mm'], ENGINE_DEFAULT_MM),
              'fabricator_confirmed': False}
    problems = []
    # A board that says two things is a finding whoever decided what: the engine
    # follows the stack, and no record can make the general value true.
    if declared['consistent'] is False:
        problems.append('the board stack sums to %s mm, its general thickness is %s mm'
                        % (_fmt(declared['stackup']['sum_mm']), _fmt(declared['general_mm'])))
    record_path = _record_path(board)
    report['record'] = str(record_path)
    if not record_path.is_file():
        gaps = ['no thickness decision is recorded for this board'
                + ('; the value it carries equals the engine default'
                   if report['equals_engine_default'] else '')]
        return report, None, problems, gaps, False
    record, recorded = _load_record(record_path)
    report['recorded_mm'] = recorded
    gaps = _record_gaps(record)
    if gaps:
        # Not a decision, so there is nothing to hold the board against: the
        # number is reported and deliberately not compared.
        return report, record, problems, gaps, False
    old = record.get('old')
    bound = _bound_hashes(record)
    report.update(authorized_by=record['authorized_by'].strip(), date=record['date'],
                  replaced_mm=old.get('general_mm') if isinstance(old, dict) else None,
                  bound_sha256=bound,
                  board_changed_since_record=report['board_sha256'] != bound[0])
    if not _same(declared['general_mm'], recorded):
        problems.insert(0, 'the board carries %s mm, the record says %s mm'
                        % ('no thickness' if declared['general_mm'] is None
                           else _fmt(declared['general_mm']), _fmt(recorded)))
    return report, record, problems, gaps, report['board_sha256'] not in bound


def check(board):
    """``(exit_code, report)`` -- the board against its recorded thickness decision.

    0 needs all of: a record that names a person and a real date, a board that is
    exactly the bytes that record is bound to, and the recorded thickness in the
    board with a stack that agrees.  A number that merely equals the board's is
    not enough -- the engine default equals itself.
    """
    report, _record, problems, gaps, unbound = _judge(board)
    if unbound:
        carried = not problems
        report['thickness_unchanged'] = carried
        problems.append(
            'the board is not the bytes its record is bound to: the board is sha256 %s, '
            'the record is bound to %s' % (report['board_sha256'],
                                           ', '.join(report['bound_sha256'])))
        if carried:
            report['how_to_proceed'] = (
                'the board still carries the recorded thickness; when the other '
                'changes are intended, a person binds the record to this board: '
                'python -m kicad_fusion.board_thickness bind <board> --authorized-by '
                'NAME --date YYYY-MM-DD')
    if gaps:
        report['not_verified'] = gaps
    if problems:
        report.update(verdict='mismatch', problems=problems)
        return EXIT_FINDINGS, report
    if gaps:
        report.update(verdict='not_verified', reason='; '.join(gaps))
        return EXIT_NOT_VERIFIED, report
    report.update(verdict='match',
                  scope='the board is the bytes the record is bound to and carries the '
                        'recorded decision; a fabricator\'s confirmation of the stack '
                        'is a separate fact, not checked here')
    return EXIT_OK, report


def bind(board, authorized_by, date):
    """``(exit_code, report)`` -- bind the board's record to the board as it is now.

    A board is worked on after its thickness is decided, and every such change
    moves its hash away from the one the record holds.  ``bind`` appends the
    present hash to the record, with the person and the date, and does nothing
    else: no board is written and the decision is not touched.

    It can only confirm, never repair.  The record must already be a decision
    (else 6), and the board must still carry it with an agreeing stack (else 5,
    and the record keeps its bytes).  A board already bound is left as it is.
    """
    who, when = _who_and_when(authorized_by, date, 'binding a thickness record')
    report, record, problems, gaps, unbound = _judge(board)
    if gaps:
        report['not_verified'] = gaps
    if problems:
        report.update(verdict='mismatch', problems=problems, bound=False,
                      reason='nothing was bound: ' + '; '.join(problems))
        return EXIT_FINDINGS, report
    if gaps:
        report.update(verdict='not_verified', bound=False,
                      reason='; '.join(gaps) + '; there is no decision to bind')
        return EXIT_NOT_VERIFIED, report
    if not unbound:
        report.update(verdict='match', bound=False,
                      note='the record is already bound to these board bytes')
        return EXIT_OK, report
    record.setdefault('bindings', []).append({
        'board_sha256': report['board_sha256'], 'authorized_by': who, 'date': when,
        'general_mm': report['general_mm'], 'stack_sum_mm': report['stack_sum_mm'],
        'note': 'the board changed after the decision and still carries it'})
    record_path = Path(report['record'])
    scratch = record_path.with_name(record_path.name + '.binding')
    scratch.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    if _sha(board) != report['board_sha256']:
        scratch.unlink()
        raise BoardThicknessError('the board changed while its record was being bound')
    os.replace(scratch, record_path)
    report.update(verdict='match', bound=True, bound_sha256=_bound_hashes(record),
                  bound_by=who, bound_on=when)
    return EXIT_OK, report


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m kicad_fusion.board_thickness',
        description='Board thickness: read it, set it as a recorded decision, check it.')
    commands = parser.add_subparsers(dest='command', required=True)
    setter = commands.add_parser('set', help='write a NEW board with a decided thickness')
    setter.add_argument('board', type=Path)
    setter.add_argument('thickness_mm')
    # Not ``required`` here: a missing one is refused below with the reason, and
    # with this module's exit code, rather than by the parser's usage text.
    setter.add_argument('--out', type=Path,
                        help='the new board file; the input is never written')
    setter.add_argument('--authorized-by')
    setter.add_argument('--date', help='YYYY-MM-DD')
    setter.add_argument('--dielectric-plan', type=Path,
                        help='JSON: dielectric layer name -> new thickness in mm')
    setter.add_argument('--min-mm', help='lower bound of the accepted range '
                        '(default %s)' % _fmt(THICKNESS_MIN_MM))
    setter.add_argument('--max-mm', help='upper bound of the accepted range '
                        '(default %s)' % _fmt(THICKNESS_MAX_MM))
    checker = commands.add_parser('check', help='the board against its recorded decision')
    checker.add_argument('board', type=Path)
    binder = commands.add_parser(
        'bind', help='bind the record to the board as it is now, if it still carries '
                     'the recorded thickness')
    binder.add_argument('board', type=Path)
    binder.add_argument('--authorized-by')
    binder.add_argument('--date', help='YYYY-MM-DD')
    shower = commands.add_parser('show', help='what a board file declares')
    shower.add_argument('board', type=Path)
    source = commands.add_parser('source', help='what a source board document states')
    source.add_argument('document', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'set':
            if args.out is None:
                raise BoardThicknessError('setting a board thickness needs --out '
                                          'NEW.kicad_pcb: the input board is never written')
            record = set_thickness(args.board, args.thickness_mm, args.out,
                                   args.authorized_by, args.date, args.dielectric_plan,
                                   minimum_mm=args.min_mm, maximum_mm=args.max_mm)
            print(json.dumps(record, indent=2))
            return EXIT_OK
        if args.command in ('check', 'bind'):
            code, report = check(args.board) if args.command == 'check' else bind(
                args.board, args.authorized_by, args.date)
            print(json.dumps(report, indent=2))
            return code
        if args.command == 'show':
            print(json.dumps(read(args.board), indent=2))
            return EXIT_OK
        print(json.dumps(source_stack(args.document.read_bytes()), indent=2))
        return EXIT_OK
    except ThicknessFinding as finding:
        print(json.dumps(dict(finding.report, error=str(finding)), indent=2))
        return EXIT_FINDINGS
    except (BoardThicknessError, OSError, UnicodeDecodeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING


if __name__ == '__main__':
    sys.exit(main())
