"""Fiducials for assembly: enough of them on every assembled side, or an owner's exception.

A placement machine finds a board by its fiducials.  A board side that carries
surface-mounted parts to be placed therefore needs them on that side -- or the
production panel carries them instead, which is a decision of the owner and
not of a tool.  This check reads a board and answers, per side: ``pass``, a
``finding`` that says what is missing, ``not_verified``, or ``waived``.  It
changes nothing: the board is opened for reading only.

What a fiducial is here (``recognised_by``):

``fiducial footprint pad``            a surface pad of a footprint whose name,
                                      value or reference says fiducial
                                      (``--fiducial-name-pattern``).
``copper graphic with mask opening``  a filled copper circle with a mask
                                      circle around the same centre, in a
                                      footprint without pads or on the board.
                                      Measured: an imported fiducial is often
                                      exactly this -- no pad, a copper dot, a
                                      mask circle and a courtyard circle.

What is required is an input, each number with its source, and never a number
written in this module: how many per assembled side (``--required``), the
smallest copper diameter (``--min-copper-mm``), the smallest mask opening
(``--min-mask-mm``) and the distance other copper keeps from the fiducial's
copper edge (``--keep-clear-mm``), with ``--source`` saying where they come
from -- or the same in a JSON file (``--rules``).  A clause whose number was
not given is ``not_verified``; it is not a pass and it is not guessed.

Per fiducial: copper diameter, mask opening, the nearest other copper on its
layer (pads, tracks, vias, pour fills, other copper graphics), whether it lies
under a part of the same side (inside the bounding box of that part's
courtyard, else its drawn body, else its pads -- a bounding box, so a finding
names the basis), and whether solder paste is printed on it.  Per side: the
number of fiducials that meet every stated clause against the number
required, and whether three of them are on one line (three points on a line
fix no rotation; ``skills/hardware-release/references/release-gates.md``,
"Fiducials").

A side is *assembled* when a footprint on it has a surface pad and is to be
placed: not marked do-not-populate, not excluded from the position files, not
board-only, and not itself a fiducial.  A side that is not assembled needs no
fiducial and is reported ``not_required``.

**The exception.**  ``--exception <record.json>`` names a record that says the
fiducials are provided on the production panel instead.  It counts only when
it carries a reason, a person (``authorized_by``), a real calendar date and
the sha256 of exactly this board.  Then the sides it covers that would not
pass on their own report ``waived by owner: fiducials on the panel`` -- always
with who and when -- and the check exits 0 if nothing else fails; a covered
side that has its fiducials in place reports ``pass``, not ``waived``.  A record without a person, a date or a
reason does not count: the board is judged as if there were none and the gap
is ``not_verified`` (exit 6, or 5 with the findings that then stand).  A
record made for other board bytes does not count either, and that is a
finding (exit 5): the board moved on after the decision.  The record is
written by ``waive``, which refuses without ``--authorized-by``, ``--date`` and
``--reason``: it is the owner's act, and no tool here writes it on its own.

Exit codes: 0 every assembled side passes or is waived; 5 a finding; 6 no
finding but a clause could not be verified; 2 tooling failure.

The report also says the same in the review's check vocabulary (``status``:
``passed``, ``failed`` or ``not_verified``, and a ``finding`` sentence), so it
can be registered as a review check (``review/workbench.py bind
--gate-checks``) and count in the review's status.  That vocabulary has no
word for an exception: a waived result is ``passed`` there, and its sentence
starts with the waiver, who and when.

Usage::

    python -m kicad_fusion.verify.fiducials check <board.kicad_pcb>
        [--required N] [--min-copper-mm MM] [--min-mask-mm MM] [--keep-clear-mm MM]
        [--source TEXT] [--rules <rules.json>] [--exception <record.json>]
        [--fiducial-name-pattern REGEX] [--out <report.json>]
    python -m kicad_fusion.verify.fiducials waive <board.kicad_pcb> --out <record.json>
        --authorized-by NAME --date YYYY-MM-DD --reason TEXT [--side top|bottom ...]
"""

import argparse
import datetime
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from .. import io, readonly
from ..ir import board_features
from ..ir.sexpr import SExprError, child, children, parse
from . import copper as copper_reader

__all__ = ['FiducialsError', 'RULE_KEYS', 'FIDUCIAL_NAME_PATTERN', 'EXCEPTION_KIND',
           'REPORT_KIND', 'rules_from', 'check', 'write_exception']

REPORT_KIND = 'fiducials_check'
EXCEPTION_KIND = 'fiducials_on_panel_exception'
WAIVED = 'waived by owner: fiducials on the panel'
RULE_KEYS = ('required_per_side', 'min_copper_diameter_mm', 'min_mask_opening_mm',
             'keep_clear_mm')
# The word by which a footprint says it is a fiducial: a naming convention, not
# a manufacturer's number.
FIDUCIAL_NAME_PATTERN = r'fid'
# Two circles share a centre, and three points are on a line, within a
# hundredth of a millimetre: below what a board file states to.
CENTRE_TOLERANCE_MM = 0.01
SIDES = ('top', 'bottom')
_COPPER = {'top': 'F.Cu', 'bottom': 'B.Cu'}
_MASK = {'top': 'F.Mask', 'bottom': 'B.Mask'}
_PASTE = {'top': 'F.Paste', 'bottom': 'B.Paste'}
_SHA256 = re.compile(r'[0-9a-f]{64}')
_NOT_PLACED = ('dnp', 'exclude_from_pos_files', 'board_only')


class FiducialsError(ValueError):
    """An input that cannot be used as asked."""


def _fmt(value):
    return ('%.4f' % value).rstrip('0').rstrip('.')


def _is_date(value):
    try:
        return isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is not None \
            and datetime.date.fromisoformat(value) is not None
    except ValueError:
        return False


def _named(value):
    return isinstance(value, str) and bool(value.strip())


def rules_from(required=None, min_copper_mm=None, min_mask_mm=None, keep_clear_mm=None,
               source=None, rules_file=None):
    """The stated rules: ``{key: value or None}`` plus ``source``.

    A number without a source is refused -- an input says where it comes from.
    Values given on the command line win over the file's.
    """
    rules = dict.fromkeys(RULE_KEYS)
    stated_source = None
    if rules_file is not None:
        try:
            data = json.loads(Path(rules_file).read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise FiducialsError(f'unreadable rules file {rules_file}: {error}') from None
        if not isinstance(data, dict):
            raise FiducialsError(f'rules file {rules_file} is not a JSON object')
        unknown = set(data) - set(RULE_KEYS) - {'source', 'note', 'schema_version'}
        if unknown:
            raise FiducialsError('rules file states unknown keys: ' + ', '.join(sorted(unknown)))
        for key in RULE_KEYS:
            rules[key] = data.get(key)
        stated_source = data.get('source')
    for key, value in zip(RULE_KEYS, (required, min_copper_mm, min_mask_mm, keep_clear_mm)):
        if value is not None:
            rules[key] = value
    if source is not None:
        stated_source = source
    for key, value in rules.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            raise FiducialsError(f'{key} must be a number that is not negative')
    if rules['required_per_side'] is not None and int(rules['required_per_side']) \
            != rules['required_per_side']:
        raise FiducialsError('required_per_side must be a whole number')
    if any(value is not None for value in rules.values()) and not _named(stated_source):
        raise FiducialsError('a stated rule needs its source (--source, or "source" in the '
                             'rules file): where the numbers come from')
    return dict(rules, source=stated_source.strip() if _named(stated_source) else None)


# ---- geometry: distances from a fiducial's centre ---------------------------------

def _to_segment(point, a, b):
    px, py = point
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if not length else max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def _to_box(point, box):
    dx = max(box[0] - point[0], 0.0, point[0] - box[2])
    dy = max(box[1] - point[1], 0.0, point[1] - box[3])
    return math.hypot(dx, dy)


def _inside(point, ring):
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _to_pad(point, pad):
    """Distance to a pad's copper: exact for a round pad, its rectangle otherwise."""
    width, height = pad['w'] or 0.0, pad['h'] or pad['w'] or 0.0
    if pad['pad_shape'] == 'circle':
        return max(0.0, math.hypot(point[0] - pad['x'], point[1] - pad['y']) - width / 2)
    local = board_features.rotate((point[0] - pad['x'], point[1] - pad['y']), -pad['degrees'])
    return _to_box(local, (-width / 2, -height / 2, width / 2, height / 2))


def _on_layer(item, layer):
    layers = item.get('layers') or [item.get('layer')]
    if item.get('kind') == copper_reader.VIA:
        return item.get('layer') == layer
    return layer in layers or '*.Cu' in layers


def _nearest_copper(fiducial, layer, copper, graphics):
    """``{'distance_mm', 'what'}`` of the nearest other copper to the fiducial's copper edge."""
    centre, radius = fiducial['centre'], fiducial['copper_diameter_mm'] / 2
    best = None

    def offer(distance, what):
        nonlocal best
        gap = distance - radius
        if best is None or gap < best['distance_mm']:
            best = {'distance_mm': gap, 'what': what}

    for item in copper:
        if not _on_layer(item, layer):
            continue
        if item['kind'] == copper_reader.PAD:
            if item['reference'] == fiducial['reference'] and fiducial['pad'] == item['name']:
                continue
            offer(_to_pad(centre, item), 'pad %s of %s' % (item['name'], item['reference']))
        elif item['kind'] == copper_reader.WIRE:
            offer(_to_segment(centre, item['start'], item['end']) - item['width'] / 2,
                  'a track of net %s' % (item['net'] or '(no net)'))
        elif item['kind'] == copper_reader.VIA:
            offer(math.hypot(centre[0] - item['x'], centre[1] - item['y'])
                  - (item['size'] or 0.0) / 2, 'a via of net %s' % (item['net'] or '(no net)'))
        elif item['kind'] == copper_reader.FILL:
            rings = [item['points']] + list(item['holes'])
            if _inside(centre, item['points']) and not any(_inside(centre, hole)
                                                           for hole in item['holes']):
                offer(0.0, 'a pour fill of net %s (the fiducial is inside it)'
                      % (item['net'] or '(no net)'))
                continue
            offer(min(_to_segment(centre, a, b) for ring in rings
                      for a, b in zip(ring, ring[1:] + ring[:1])),
                  'a pour fill of net %s' % (item['net'] or '(no net)'))
    for owner, graphic in graphics:
        if graphic is fiducial['graphic'] or layer not in graphic['layers']:
            continue
        name = 'a copper graphic of %s' % owner if owner else 'a copper graphic on the board'
        if graphic['kind'] == 'circle':
            reach = graphic['radius'] + graphic['width'] / 2
            inner = graphic['radius'] - graphic['width'] / 2
            distance = math.hypot(centre[0] - graphic['center'][0],
                                  centre[1] - graphic['center'][1])
            offer(distance - reach if distance >= reach or graphic['fill']
                  else max(0.0, inner - distance), name)
        else:
            offer(_to_box(centre, board_features.extent(graphic)), name + ' (its bounding box)')
    return best


# ---- reading the board ---------------------------------------------------------------

def _pad_rows(row, default_margin):
    """Surface pads of one footprint: side, centre, size, mask margin, paste."""
    pads = []
    footprint_margin = child(row['node'], 'solder_mask_margin')
    for pad in children(row['node'], 'pad'):
        if len(pad) < 4 or str(pad[2]) != 'smd':
            continue
        layers = [str(x) for x in (child(pad, 'layers') or [None])[1:]]
        at, size = child(pad, 'at'), child(pad, 'size')
        local = (float(at[1]), float(at[2])) if at is not None else (0.0, 0.0)
        turned = board_features.rotate(local, row['rotation'])
        width = float(size[1]) if size is not None else 0.0
        height = float(size[2]) if size is not None and len(size) > 2 else width
        margin = child(pad, 'solder_mask_margin')
        margin = float(margin[1]) if margin is not None else \
            float(footprint_margin[1]) if footprint_margin is not None else default_margin
        for side in SIDES:
            if _COPPER[side] in layers:
                pads.append({'side': side, 'name': str(pad[1]),
                             'centre': (row['x'] + turned[0], row['y'] + turned[1]),
                             'diameter': min(width, height),
                             'mask': (min(width, height) + 2 * margin)
                             if _MASK[side] in layers or '*.Mask' in layers else None,
                             'paste': _PASTE[side] in layers or '*.Paste' in layers})
    return pads


def _occupied(row, side):
    """``(box, basis)`` a part occupies on its side: courtyard, else body, else pads."""
    drawn = board_features.graphics(row)
    front = 'F.' if side == 'top' else 'B.'
    for layer, basis in ((front + 'CrtYd', 'courtyard'), (front + 'Fab', 'drawn body')):
        boxes = [board_features.extent(g) for g in drawn if layer in g['layers']]
        if boxes:
            return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes)), basis
    corners = []
    for pad in children(row['node'], 'pad'):
        at, size = child(pad, 'at'), child(pad, 'size')
        if at is None or size is None:
            continue
        turned = board_features.rotate((float(at[1]), float(at[2])), row['rotation'])
        angle = float(at[3]) if len(at) > 3 else 0.0
        width, height = float(size[1]), float(size[2]) if len(size) > 2 else float(size[1])
        for ox, oy in ((-width / 2, -height / 2), (width / 2, -height / 2),
                       (width / 2, height / 2), (-width / 2, height / 2)):
            dx, dy = board_features.rotate((ox, oy), angle)
            corners.append((row['x'] + turned[0] + dx, row['y'] + turned[1] + dy))
    if not corners:
        return None, None
    return (min(c[0] for c in corners), min(c[1] for c in corners),
            max(c[0] for c in corners), max(c[1] for c in corners)), 'pads'


def _collinear(points):
    """True when every point lies on the line through the two farthest apart."""
    if len(points) < 3:
        return False
    a, b = max(((p, q) for p in points for q in points),
               key=lambda pair: math.hypot(pair[0][0] - pair[1][0], pair[0][1] - pair[1][1]))
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    if not length:
        return True
    return all(abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / length
               <= CENTRE_TOLERANCE_MM for p in points)


def _board(board):
    board = Path(board)
    if not board.is_file():
        raise FiducialsError(f'no board at {board}')
    raw = board.read_bytes()
    try:
        root = parse(raw.decode('utf-8-sig'))
    except (SExprError, UnicodeDecodeError) as error:
        raise FiducialsError(f'{board} is not a readable board: {error}') from None
    if root.tag != 'kicad_pcb':
        raise FiducialsError(f'{board} is not a KiCad board file')
    return board, raw, root


def _survey(root, name_pattern):
    """Fiducials and placed parts per side, and the copper graphics of the board."""
    setup = child(root, 'setup')
    margin = child(setup, 'pad_to_mask_clearance') if setup is not None else None
    default_margin = float(margin[1]) if margin is not None else 0.0
    rows = board_features.footprints(root)
    fiducials = {side: [] for side in SIDES}
    placed = {side: [] for side in SIDES}
    parts = {side: [] for side in SIDES}
    copper_graphics = []
    unrecognised = []
    sources = [(None, [], board_features.board_graphics(root))]
    sources += [(row, _pad_rows(row, default_margin), board_features.graphics(row)) for row in rows]
    for row, pads, drawn in sources:
        owner = row['reference'] if row else None
        named = bool(row and any(name_pattern.search(text) for text in
                                 (row['footprint'], row['value'], row['reference'])))
        has_pads = bool(row and children(row['node'], 'pad'))
        found = []
        if named:
            for pad in pads:
                found.append({'side': pad['side'], 'reference': owner, 'pad': pad['name'],
                              'recognised_by': 'fiducial footprint pad', 'centre': pad['centre'],
                              'copper_diameter_mm': pad['diameter'],
                              'mask_opening_mm': pad['mask'], 'paste': pad['paste'],
                              'graphic': None})
        if not has_pads:
            for graphic in drawn:
                if graphic['kind'] != 'circle' or not graphic['fill']:
                    continue
                for side in SIDES:
                    if _COPPER[side] not in graphic['layers']:
                        continue
                    openings = [board_features.disc_diameter(g) for g in drawn
                                if g['kind'] == 'circle' and _MASK[side] in g['layers']
                                and math.hypot(g['center'][0] - graphic['center'][0],
                                               g['center'][1] - graphic['center'][1])
                                <= CENTRE_TOLERANCE_MM]
                    if not openings:
                        continue
                    found.append({'side': side, 'reference': owner, 'pad': None,
                                  'recognised_by': 'copper graphic with mask opening',
                                  'centre': graphic['center'],
                                  'copper_diameter_mm': board_features.disc_diameter(graphic),
                                  'mask_opening_mm': max(openings),
                                  'paste': any(g['kind'] == 'circle' and _PASTE[side] in g['layers']
                                               for g in drawn),
                                  'graphic': graphic})
        for item in found:
            item['named_fiducial'] = named
            fiducials[item['side']].append(item)
        copper_graphics += [(owner, g) for g in drawn
                            if any(layer.endswith('.Cu') for layer in g['layers'])]
        if row is None:
            continue
        if named and not found:
            unrecognised.append(row['reference'])
        if not found and not named:
            box, basis = _occupied(row, row['side'])
            if box is not None:
                parts[row['side']].append({'reference': row['reference'], 'box': box,
                                           'basis': basis})
            if any(pad['side'] == row['side'] for pad in pads) \
                    and not any(flag in row['attributes'] for flag in _NOT_PLACED):
                placed[row['side']].append(row['reference'])
    return fiducials, placed, parts, copper_graphics, unrecognised


# ---- the exception record ------------------------------------------------------------

def _exception(record_path, board_sha):
    """``(state, findings, gaps)`` for an exception record; ``state`` is what the report shows."""
    path = Path(record_path)
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise FiducialsError(f'unreadable exception record {path}: {error}') from None
    if not isinstance(record, dict):
        raise FiducialsError(f'exception record {path} is not a JSON object')
    gaps = []
    if record.get('kind') != EXCEPTION_KIND:
        gaps.append('the exception record is not a fiducials-on-panel exception (kind is %r)'
                    % (record.get('kind'),))
    if not _named(record.get('authorized_by')):
        gaps.append('the exception record names no person (authorized_by)')
    if not _is_date(record.get('date')):
        gaps.append('the exception record carries no real calendar date (date, YYYY-MM-DD)')
    if not _named(record.get('reason')):
        gaps.append('the exception record states no reason')
    bound = record.get('board') if isinstance(record.get('board'), dict) else {}
    bound_sha = bound.get('sha256')
    if not (isinstance(bound_sha, str) and _SHA256.fullmatch(bound_sha)):
        gaps.append('the exception record is bound to no board bytes (board.sha256)')
    sides = record.get('sides', list(SIDES))
    if not (isinstance(sides, list) and sides and all(side in SIDES for side in sides)):
        gaps.append('the exception record names no valid side (sides: top, bottom)')
        sides = []
    state = {'record': path.name, 'record_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
             'authorized_by': record.get('authorized_by') if _named(record.get('authorized_by'))
             else None,
             'date': record.get('date') if _is_date(record.get('date')) else None,
             'reason': record.get('reason') if _named(record.get('reason')) else None,
             'bound_board_sha256': bound_sha if isinstance(bound_sha, str) else None,
             'sides': sides, 'counts': False, 'gaps': gaps}
    findings = []
    if not gaps and bound_sha != board_sha:
        findings.append({'kind': 'exception_for_other_board', 'side': None, 'reference': None,
                         'title': 'The fiducial exception was made for another board',
                         'statement': 'the exception record is bound to board sha256 %s; this '
                                      'board is sha256 %s. The board changed after the '
                                      'exception was confirmed, so the exception does not '
                                      'count until the owner confirms it for this board.'
                                      % (bound_sha, board_sha)})
    state['counts'] = not gaps and not findings
    return state, findings, gaps


def write_exception(board, out, authorized_by, date, reason, sides=None):
    """Write the owner's exception record for exactly this board.  Returns the record.

    Refuses without a person, a real date and a reason: the exception is the
    owner's decision, and this function only writes down who made it and when.
    """
    if not _named(authorized_by):
        raise FiducialsError('the exception needs --authorized-by: it is the owner\'s decision')
    if not _is_date(date):
        raise FiducialsError('the exception needs --date as a real calendar date, YYYY-MM-DD')
    if not _named(reason):
        raise FiducialsError('the exception needs --reason')
    sides = list(sides or SIDES)
    if not all(side in SIDES for side in sides):
        raise FiducialsError('--side is top or bottom')
    board, raw, _root = _board(board)
    out = readonly.refuse_input_as_output(out, [board])
    if out.exists():
        raise FiducialsError(f'{out} exists; an exception record is never overwritten')
    if not out.parent.is_dir():
        raise FiducialsError(f'the directory {out.parent} does not exist')
    record = {'schema_version': 1, 'kind': EXCEPTION_KIND,
              'statement': 'Fiducials are provided on the production panel instead of on '
                           'the board.',
              'reason': reason.strip(), 'authorized_by': authorized_by.strip(), 'date': date,
              'sides': [side for side in SIDES if side in sides],
              'board': {'file': board.name, 'sha256': hashlib.sha256(raw).hexdigest()}}
    io.write_bytes(out, (json.dumps(record, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
    return record


# ---- the check -----------------------------------------------------------------------

def check(board, rules=None, exception=None, fiducial_name_pattern=FIDUCIAL_NAME_PATTERN):
    """``(exit_code, report)`` for one board.  Nothing is written."""
    rules = rules or rules_from()
    try:
        name_pattern = re.compile(fiducial_name_pattern, re.IGNORECASE)
    except re.error as error:
        raise FiducialsError('--fiducial-name-pattern is not a regular expression: %s'
                             % error) from None
    board, raw, root = _board(board)
    board_sha = hashlib.sha256(raw).hexdigest()
    fiducials, placed, parts, copper_graphics, unrecognised = _survey(root, name_pattern)
    copper_note = None
    try:
        copper = copper_reader.copper(root)
    except (ValueError, SExprError) as error:
        copper, copper_note = None, str(error)
    findings = []
    # A footprint that says it is a fiducial and shows neither form of one is
    # not counted and not passed over: what it is was not determined.
    not_verified = [{'side': None, 'clause': 'recognition', 'reference': reference,
                     'reason': '%s is named as a fiducial and carries neither a surface pad '
                               'nor a filled copper circle with a mask opening' % reference}
                    for reference in unrecognised]
    state = None
    if exception is not None:
        state, exception_findings, gaps = _exception(exception, board_sha)
        findings += exception_findings
        not_verified += [{'side': None, 'clause': 'exception', 'reason': gap} for gap in gaps]
    waived_sides = state['sides'] if state and state['counts'] else []
    required = rules['required_per_side']
    sides = {}
    for side in SIDES:
        side_findings, side_open, rows = [], [], []
        for number, item in enumerate(sorted(fiducials[side], key=lambda f: (f['centre'], str(f['reference']))), 1):
            checks = {}
            row = {'id': '%s-F%d' % (side, number), 'reference': item['reference'],
                   'pad': item['pad'], 'recognised_by': item['recognised_by'],
                   'named_fiducial': item['named_fiducial'],
                   'at_mm': [round(item['centre'][0], 6), round(item['centre'][1], 6)],
                   'copper_diameter_mm': round(item['copper_diameter_mm'], 6),
                   'mask_opening_mm': None if item['mask_opening_mm'] is None
                   else round(item['mask_opening_mm'], 6)}
            label = '%s fiducial %s' % (side, item['reference'] or 'on the board')

            def judge(clause, limit, value, text):
                if limit is None:
                    checks[clause] = 'not_verified'
                    return
                if value is None or value < limit - 1e-9:
                    checks[clause] = 'finding'
                    side_findings.append({'kind': clause, 'side': side,
                                          'reference': item['reference'],
                                          'title': '%s: %s' % (label, text),
                                          'statement': '%s: %s; required is at least %s mm (%s)'
                                                       % (label, text, _fmt(limit),
                                                          rules['source'])})
                else:
                    checks[clause] = 'pass'

            judge('copper_diameter', rules['min_copper_diameter_mm'], item['copper_diameter_mm'],
                  'copper diameter %s mm' % _fmt(item['copper_diameter_mm']))
            judge('mask_opening', rules['min_mask_opening_mm'], item['mask_opening_mm'],
                  'no mask opening' if item['mask_opening_mm'] is None
                  else 'mask opening %s mm' % _fmt(item['mask_opening_mm']))
            if copper is None:
                checks['keep_clear'] = 'not_verified'
                row['nearest_copper'] = None
            else:
                nearest = _nearest_copper(item, _COPPER[side], copper, copper_graphics)
                row['nearest_copper'] = None if nearest is None else \
                    {'distance_mm': round(nearest['distance_mm'], 6), 'what': nearest['what']}
                if nearest is None and rules['keep_clear_mm'] is not None:
                    checks['keep_clear'] = 'pass'
                else:
                    judge('keep_clear', rules['keep_clear_mm'],
                          nearest['distance_mm'] if nearest else None,
                          'other copper %s mm from its copper edge (%s)'
                          % (_fmt(nearest['distance_mm']), nearest['what']) if nearest else '')
            under = [part for part in parts[side] if part['reference'] != item['reference']
                     and _to_box(item['centre'], part['box']) < item['copper_diameter_mm'] / 2]
            row['under'] = [{'reference': part['reference'], 'basis': part['basis']}
                            for part in under]
            checks['not_under_part'] = 'finding' if under else 'pass'
            for part in under:
                side_findings.append({'kind': 'under_part', 'side': side,
                                      'reference': item['reference'],
                                      'title': '%s lies under %s' % (label, part['reference']),
                                      'statement': '%s lies inside the bounding box of the %s '
                                                   'of %s on the same side'
                                                   % (label, part['basis'], part['reference'])})
            checks['no_paste'] = 'finding' if item['paste'] else 'pass'
            if item['paste']:
                side_findings.append({'kind': 'paste', 'side': side,
                                      'reference': item['reference'],
                                      'title': '%s has solder paste printed on it' % label,
                                      'statement': '%s is on the paste layer of its side; a '
                                                   'fiducial carries no paste' % label})
            row['checks'] = checks
            row['meets_stated_clauses'] = 'finding' not in checks.values()
            rows.append(row)
        assembled = bool(placed[side])
        good = [row for row in rows if row['meets_stated_clauses']]
        entry = {'assembled': assembled, 'placed_parts': len(placed[side]),
                 'fiducials_found': len(rows), 'fiducials_meeting_stated_clauses': len(good),
                 'required': required, 'fiducials': rows}
        if assembled:
            if required is None:
                side_open.append({'side': side, 'clause': 'required_per_side',
                                  'reason': 'the number of fiducials required per assembled '
                                            'side was not given'})
            elif len(good) < required:
                missing = int(required) - len(good)
                entry['missing'] = missing
                side_findings.append({
                    'kind': 'too_few', 'side': side, 'reference': None,
                    'title': '%s side: %d fiducial(s) missing' % (side.capitalize(), missing),
                    'statement': 'the %s side carries %d part(s) to be placed and needs %d '
                                 'fiducial(s) (%s); it has %d, of which %d meet every stated '
                                 'clause: %d missing'
                                 % (side, len(placed[side]), int(required), rules['source'],
                                    len(rows), len(good), missing)})
            if required is not None and required >= 3 and len(good) >= 3 \
                    and _collinear([tuple(row['at_mm']) for row in good]):
                side_findings.append({
                    'kind': 'collinear', 'side': side, 'reference': None,
                    'title': '%s side: the fiducials are on one line' % side.capitalize(),
                    'statement': 'the %d fiducials of the %s side lie on one line; three '
                                 'points on a line do not fix the board\'s rotation and scale '
                                 'in both directions' % (len(good), side)})
            for clause, key, what in (
                    ('copper_diameter', 'min_copper_diameter_mm', 'the smallest copper diameter'),
                    ('mask_opening', 'min_mask_opening_mm', 'the smallest mask opening'),
                    ('keep_clear', 'keep_clear_mm',
                     'the distance other copper keeps from a fiducial')):
                if rules[key] is None:
                    side_open.append({'side': side, 'clause': clause,
                                      'reason': '%s (%s) was not given, so it was not checked'
                                                % (what, key)})
            if copper is None and rules['keep_clear_mm'] is not None:
                side_open.append({'side': side, 'clause': 'keep_clear',
                                  'reason': 'the board copper could not be read: %s'
                                            % copper_note})
        if not assembled:
            entry['status'] = 'not_required'
            entry['statement'] = 'no surface-mounted part is placed on this side'
            side_findings, side_open = [], []
        elif side in waived_sides and (side_findings or side_open):
            # Only a side that would not pass on its own is waived: a side with
            # its fiducials in place passes, exception or not.
            entry['status'] = 'waived'
            entry['statement'] = '%s (%s, %s): %s' % (WAIVED, state['authorized_by'],
                                                       state['date'], state['reason'])
            entry['observations_not_counted'] = side_findings + side_open
            side_findings, side_open = [], []
        elif side_findings:
            entry['status'] = 'finding'
        elif side_open:
            entry['status'] = 'not_verified'
        else:
            entry['status'] = 'pass'
        entry['findings'] = side_findings
        entry['not_verified'] = side_open
        findings += side_findings
        not_verified += side_open
        sides[side] = entry
    for number, finding in enumerate(findings, 1):
        finding['id'] = 'FID-%02d' % number
    code = readonly.FINDINGS if findings else readonly.NOT_VERIFIED if not_verified \
        else readonly.OK
    waived = [side for side in SIDES if sides[side]['status'] == 'waived']
    verdict = 'findings' if findings else 'not_verified' if not_verified \
        else 'waived' if waived else 'pass'
    summary = '; '.join('%s: %s%s' % (side, sides[side]['status'].replace('_', ' '),
                                      ' (%d of %s fiducials)' % (
                                          sides[side]['fiducials_meeting_stated_clauses'],
                                          '?' if required is None else int(required))
                                      if sides[side]['assembled'] else '')
                        for side in SIDES)
    if waived:
        summary += '; %s (%s, %s)' % (WAIVED, state['authorized_by'], state['date'])
    # The same result in the review's check vocabulary (``readonly.check_status``).
    # That vocabulary has no word for an exception, so a waived result reads
    # ``passed`` there and its sentence starts with the waiver, who and when.
    finding = summary
    if waived:
        finding = '%s (%s, %s) for the %s side; %s' % (
            WAIVED.capitalize(), state['authorized_by'], state['date'],
            ' and '.join(waived), summary)
    elif not findings and not_verified:
        finding += '. Not verified: ' + '; '.join(dict.fromkeys(
            row['reason'] for row in not_verified))
    report = {'schema_version': 1, 'kind': REPORT_KIND,
              'tool': 'kicad_fusion.verify.fiducials', 'title': 'Fiducials for assembly',
              'board': board.name, 'board_sha256': board_sha,
              'inputs': {'rules': rules, 'fiducial_name_pattern': fiducial_name_pattern,
                         'centre_tolerance_mm': CENTRE_TOLERANCE_MM},
              'exception': state, 'sides': sides, 'findings': findings,
              'not_verified': not_verified, 'verdict': verdict, 'summary': summary,
              'status': readonly.check_status(code), 'finding': finding,
              'board_changed': False, 'exit_code': code}
    return code, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    checking = commands.add_parser('check', help='judge the board; writes only the report')
    checking.add_argument('board', type=Path)
    checking.add_argument('--required', type=int, help='fiducials required per assembled side')
    checking.add_argument('--min-copper-mm', type=float, help='smallest copper diameter')
    checking.add_argument('--min-mask-mm', type=float, help='smallest mask opening diameter')
    checking.add_argument('--keep-clear-mm', type=float,
                          help='smallest distance of other copper from the fiducial copper edge')
    checking.add_argument('--source', help='where the stated numbers come from')
    checking.add_argument('--rules', type=Path, help='the same rules as a JSON file')
    checking.add_argument('--exception', type=Path,
                          help='the owner\'s fiducials-on-panel exception record')
    checking.add_argument('--fiducial-name-pattern', default=FIDUCIAL_NAME_PATTERN)
    checking.add_argument('--out', type=Path, help='write the JSON report here')
    waiving = commands.add_parser('waive', help='write the owner\'s exception record; refuses '
                                                'without --authorized-by, --date and --reason')
    waiving.add_argument('board', type=Path)
    waiving.add_argument('--out', type=Path, required=True)
    waiving.add_argument('--authorized-by')
    waiving.add_argument('--date')
    waiving.add_argument('--reason')
    waiving.add_argument('--side', action='append', choices=SIDES)
    args = parser.parse_args(argv)
    try:
        if args.command == 'waive':
            record = write_exception(args.board, args.out, args.authorized_by, args.date,
                                     args.reason, args.side)
            print(json.dumps({'written': str(args.out), 'record': record}, indent=2,
                             ensure_ascii=True))
            return readonly.OK
        inputs = [path for path in (args.board, args.rules, args.exception) if path is not None]
        if args.out is not None:
            readonly.refuse_input_as_output(args.out, inputs)
        rules = rules_from(args.required, args.min_copper_mm, args.min_mask_mm,
                           args.keep_clear_mm, args.source, args.rules)
        code, report = check(args.board, rules, args.exception, args.fiducial_name_pattern)
        readonly.emit(report, args.out, inputs)
    except (FiducialsError, readonly.ReadOnlyError, OSError) as error:
        print('fiducials: %s' % error, file=sys.stderr)
        return readonly.TOOLING
    return code


if __name__ == '__main__':
    raise SystemExit(main())
