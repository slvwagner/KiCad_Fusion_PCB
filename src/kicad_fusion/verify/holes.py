"""Holes check: every hole-like feature of a board with its kind, read-only.

"Where are the holes?" has four different answers on a board, and only three
of them are in a drill file:

``plated_drill``      a pad with a drill, plated.
``non_plated_drill``  a pad with a drill, not plated.
``via``               a via.
``outline_cutout``    a circle on the board-outline layer, inside a footprint or
                      inside the board.  It is routed with the outline; a drill
                      file, a drill table and a view that lists drills do not
                      contain it.

Measured on a board with four mounting holes: each was a circle on the outline
layer in a footprint with no pad, so the board had "two drilled holes" -- the
two pad drills of two thermal pads -- and four holes nobody listed.

The check lists every feature (kind, diameter, layers, position, owner
footprint) and raises two kinds of finding.  It changes nothing: the board is
opened for reading and the report goes to stdout or to ``--out``.

``cutout_without_drill``
    A footprint that makes its hole only as an outline cut-out and defines no
    drill.  The doctrine asks for one real non-plated hole at the centre of a
    mounting feature (``skills/hardware-release/references/release-gates.md``,
    "Mounting hardware"); a cut-out is fabricated, but it is in no drill file
    and no hole table, and it is not plated or non-plated by declaration.
``hole_footprint_without_hole``
    A footprint whose name says it is a hole and which defines neither a drill
    nor a cut-out.
``diameter_contradicts_name``
    A hole footprint whose own name or value states a diameter that none of
    its holes has.  Both numbers are reported.  Which one is right is not
    guessed: the name may be stale, or the geometry may be wrong.

What counts as a hole footprint is stated, not guessed silently: a footprint
whose library name or value matches ``--hole-name-pattern`` (default: the words
``hole`` or ``mount``), or one that has a cut-out and no pad at all.  A stated
diameter is a number the name carries with a millimetre unit or a leading
``D`` (``D3.2``, ``3.2mm``); a thread size such as ``M3`` is not a diameter and
is not read as one.  Two diameters agree within ``--tolerance-mm``.

Not judged here, and reported as such (``not_verified``): an outline-layer
graphic inside a footprint that is not a circle -- a slot or a rectangle cut --
is listed under ``unclassified`` and makes the result exit 6 when nothing else
is found, because its kind and size were not determined.

Exit codes: 0 no finding; 5 findings; 6 no finding but a feature could not be
classified; 2 tooling failure (unreadable board, ``--out`` naming an input).
The report says the same in the review's check vocabulary (``status`` and a
``finding`` sentence), so it can be registered as a review check
(``review/workbench.py bind --gate-checks``) and count in the review's status.

Usage::

    python -m kicad_fusion.verify.holes <board.kicad_pcb> [--out <report.json>]
        [--hole-name-pattern REGEX] [--tolerance-mm MM]
"""

import argparse
import hashlib
import re
import sys
from pathlib import Path

from .. import readonly
from ..ir import board_features
from ..ir.sexpr import SExprError, children, parse

__all__ = ['HolesError', 'HOLE_NAME_PATTERN', 'TOLERANCE_MM', 'stated_diameters', 'check',
           'REPORT_KIND']

REPORT_KIND = 'holes_check'
# Words by which a footprint says it is a hole.  A convention of names, not a
# manufacturer's number; another library's word is given with the option.
HOLE_NAME_PATTERN = r'hole|mount'
# Names state a diameter to one or two decimals; a hundredth of a millimetre
# separates "the same number" from "another number".
TOLERANCE_MM = 0.01

_STATED = re.compile(r'(?<![0-9A-Za-z.,])(?:D|DIA|%s)?\s*([0-9]+(?:[.,][0-9]+)?)\s*MM(?![A-Za-z])'
                     r'|(?<![0-9A-Za-z.,])(?:D|DIA|%s)\s*([0-9]+(?:[.,][0-9]+)?)(?![0-9.,])'
                     % ('\u2300', '\u2300'), re.IGNORECASE)


class HolesError(ValueError):
    """A board that cannot be read as asked."""


def stated_diameters(text):
    """Diameters a name states, in millimetres: ``D1.8HOLE`` and ``1.8MM_HOLE`` give 1.8."""
    found = []
    for part in re.split(r'[_\s/:-]+', str(text or '')):
        for match in _STATED.finditer(part):
            number = match.group(1) or match.group(2)
            value = float(number.replace(',', '.'))
            if value > 0 and value not in found:
                found.append(value)
    return found


def _fmt(value):
    return ('%.4f' % value).rstrip('0').rstrip('.')


def _feature_row(index, feature):
    row = {'id': 'H%03d' % index, 'kind': feature['kind'],
           'diameter_mm': round(feature['diameter_mm'], 6),
           'at_mm': [round(feature['at_mm'][0], 6), round(feature['at_mm'][1], 6)],
           'layers': feature['layers'], 'in_drill_file': feature['in_drill_file'],
           'owner': feature['owner'], 'pad': feature['pad']}
    if feature.get('slot_mm'):
        row['slot_mm'] = [round(v, 6) for v in feature['slot_mm']]
    if feature['kind'] == 'via':
        row['via_type'] = feature.get('via_type')
    return row


def check(board, hole_name_pattern=HOLE_NAME_PATTERN, tolerance_mm=TOLERANCE_MM):
    """``(exit_code, report)`` for one board file.  Nothing is written."""
    board = Path(board)
    if not board.is_file():
        raise HolesError(f'no board at {board}')
    raw = board.read_bytes()
    try:
        pattern = re.compile(hole_name_pattern, re.IGNORECASE)
    except re.error as error:
        raise HolesError(f'--hole-name-pattern is not a regular expression: {error}') from None
    if not tolerance_mm >= 0:
        raise HolesError('--tolerance-mm must not be negative')
    try:
        root = parse(raw.decode('utf-8-sig'))
    except (SExprError, UnicodeDecodeError) as error:
        raise HolesError(f'{board} is not a readable board: {error}') from None
    if root.tag != 'kicad_pcb':
        raise HolesError(f'{board} is not a KiCad board file')
    features = [_feature_row(index, feature)
                for index, feature in enumerate(board_features.holes(root), 1)]
    by_reference = {}
    for feature in features:
        if feature['owner'] is not None:
            by_reference.setdefault(feature['owner']['reference'], []).append(feature)
    findings, unclassified = [], []
    for row in board_features.footprints(root):
        own = by_reference.get(row['reference'], [])
        drills = [f for f in own if f['kind'] in ('plated_drill', 'non_plated_drill')]
        cutouts = [f for f in own if f['kind'] == 'outline_cutout']
        pads = len(children(row['node'], 'pad'))
        named = bool(pattern.search(row['footprint']) or pattern.search(row['value']))
        identity = {'reference': row['reference'], 'footprint': row['footprint'],
                    'value': row['value'], 'side': row['side']}
        for graphic in board_features.graphics(row):
            if board_features.OUTLINE_LAYER in graphic['layers'] and graphic['kind'] != 'circle':
                unclassified.append(dict(identity, graphic=graphic['kind'],
                                         reason='an outline-layer graphic in a footprint that '
                                                'is not a circle; its kind and size were not '
                                                'determined'))
        if cutouts and not drills:
            findings.append(dict(
                identity, kind='cutout_without_drill',
                title='%s: the hole is a cut-out in the outline, not a drill' % row['reference'],
                cutout_diameters_mm=[f['diameter_mm'] for f in cutouts],
                features=[f['id'] for f in cutouts],
                statement='%s (%s) defines no drill. Its %d hole(s) of %s mm are circle(s) on '
                          'the outline layer: they are cut with the board outline and appear '
                          'in no drill file or drill table.'
                          % (row['reference'], row['footprint'], len(cutouts),
                             ', '.join(_fmt(f['diameter_mm']) for f in cutouts))))
        elif named and not own:
            findings.append(dict(
                identity, kind='hole_footprint_without_hole',
                title='%s: named as a hole, defines no hole' % row['reference'],
                statement='%s (%s) is named as a hole and defines neither a drill nor a '
                          'cut-out in the outline.' % (row['reference'], row['footprint'])))
        if not own or not (named or (cutouts and pads == 0)):
            continue
        stated = []
        for source, text in (('footprint name', row['footprint']), ('value', row['value'])):
            for value in stated_diameters(text):
                stated.append({'diameter_mm': value, 'stated_in': source, 'text': text})
        values = sorted({item['diameter_mm'] for item in stated})
        measured = sorted({f['diameter_mm'] for f in own})
        if len(values) == 1 and not any(abs(values[0] - m) <= tolerance_mm for m in measured):
            findings.append(dict(
                identity, kind='diameter_contradicts_name',
                title='%s: the name says %s mm, the hole is %s mm'
                      % (row['reference'], _fmt(values[0]),
                         ', '.join(_fmt(m) for m in measured)),
                stated_mm=values[0], stated=stated, measured_mm=measured,
                features=[f['id'] for f in own],
                statement='%s states a diameter of %s mm (%s). Its hole(s) measure %s mm (%s). '
                          'Both numbers are reported; which one is right is not decided here.'
                          % (row['reference'], _fmt(values[0]),
                             '; '.join('%s "%s"' % (item['stated_in'], item['text'])
                                       for item in stated),
                             ', '.join(_fmt(m) for m in measured),
                             ', '.join(sorted({f['kind'] for f in own})))))
    counts = {kind: sum(1 for f in features if f['kind'] == kind)
              for kind in ('plated_drill', 'non_plated_drill', 'via', 'outline_cutout')}
    for number, finding in enumerate(findings, 1):
        finding['id'] = 'HOLE-%02d' % number
    code = readonly.FINDINGS if findings else readonly.NOT_VERIFIED if unclassified \
        else readonly.OK
    summary = ('%d hole-like feature(s): %d plated drill(s), %d non-plated drill(s), '
               '%d via(s), %d cut-out(s) in the outline that are in no drill file; '
               '%d finding(s)'
               % (len(features), counts['plated_drill'], counts['non_plated_drill'],
                  counts['via'], counts['outline_cutout'], len(findings)))
    report = {
        'schema_version': 1, 'kind': REPORT_KIND, 'tool': 'kicad_fusion.verify.holes',
        'title': 'Holes', 'board': board.name,
        'board_sha256': hashlib.sha256(raw).hexdigest(),
        'inputs': {'hole_name_pattern': hole_name_pattern, 'tolerance_mm': tolerance_mm},
        'kinds': {'plated_drill': 'a pad drill, plated: in the drill file',
                  'non_plated_drill': 'a pad drill, not plated: in the drill file',
                  'via': 'a via: in the drill file',
                  'outline_cutout': 'a circle on the outline layer: cut with the outline, '
                                    'in no drill file'},
        'counts': dict(counts, in_drill_file=sum(1 for f in features if f['in_drill_file']),
                       total=len(features)),
        'features': features, 'findings': findings, 'not_verified': unclassified,
        'verdict': 'findings' if findings else 'not_verified' if unclassified else 'pass',
        'summary': summary,
        # the same result in the review's check vocabulary (``readonly.check_status``)
        'status': readonly.check_status(code),
        'finding': summary + ('; %d feature(s) could not be classified' % len(unclassified)
                              if unclassified else ''),
        'board_changed': False, 'exit_code': code}
    return code, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('board', type=Path, help='the .kicad_pcb file (read only)')
    parser.add_argument('--out', type=Path, help='write the JSON report here')
    parser.add_argument('--hole-name-pattern', default=HOLE_NAME_PATTERN,
                        help='regular expression by which a footprint name or value says it '
                             'is a hole (default: %(default)s)')
    parser.add_argument('--tolerance-mm', type=float, default=TOLERANCE_MM,
                        help='two diameters agree within this (default: %(default)s)')
    args = parser.parse_args(argv)
    try:
        if args.out is not None:
            readonly.refuse_input_as_output(args.out, [args.board])
        code, report = check(args.board, args.hole_name_pattern, args.tolerance_mm)
        readonly.emit(report, args.out, [args.board])
    except (HolesError, readonly.ReadOnlyError, OSError) as error:
        print('holes: %s' % error, file=sys.stderr)
        return readonly.TOOLING
    return code


if __name__ == '__main__':
    raise SystemExit(main())
