"""The second opinion: what KiCad's own electrical rule checker says about our sheet.

Netlist parity proves the connectivity is what the spec asked for.  It cannot prove
the design is *sound*, because a netlist describes what is joined and says nothing
about whether joining it that way is legal.  A pin driven by nothing, two outputs
sharing a net, a part with no footprint -- all three netlist exactly as intended and
all three are wrong.  So ERC is a separate clause with its own verdict, not a
restatement of parity.

The report is read rather than counted.  KiCad exits 5 when it found violations, but
5 also covers "the report could not be written", so the count that matters is the one
parsed out of ``sheets[].violations[]`` -- and a report that is absent is *unverified*,
which is not the same answer as clean and must never be reported as one.  That
distinction is the whole reason :class:`ErcUnverified` exists as a separate outcome
from a non-empty violation list.
"""

import json
import subprocess
from pathlib import Path

from .. import env

__all__ = ['ErcError', 'ErcUnverified', 'run_erc', 'parse_erc_report', 'summarize']

_SEVERITY_ORDER = ('error', 'warning', 'exclusion')


class ErcError(RuntimeError):
    """Raised when ERC could not be run at all."""


class ErcUnverified(RuntimeError):
    """Raised when ERC ran but left no readable report.

    A distinct type on purpose: the caller must be able to map this to exit 6 rather
    than to "no violations found", because "we could not check" and "we checked and
    it is clean" are different claims and only one of them is evidence.
    """


def run_erc(schematic, report, cli=None, units='mm'):
    """Run ``kicad-cli sch erc``, writing the JSON report to ``report``.

    Returns ``(returncode, stdout, stderr)``.  ``--exit-code-violations`` is passed
    so a clean sheet exits 0 and a dirty one exits 5; the caller decides which codes
    it accepts, because that mapping is the CLI's contract and not this module's.
    """
    command = [
        str(cli or env.kicad_cli()),
        'sch', 'erc',
        '--exit-code-violations',
        '--format', 'json',
        '--units', str(units),
        '--output', str(report),
        str(schematic),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except OSError as error:
        raise ErcError(f'{schematic}: {error}') from None
    return result.returncode, result.stdout, result.stderr


def parse_erc_report(source):
    """Read an ERC JSON report into ``{'violations', 'sheets', 'count', ...}``.

    ``source`` may be a path, raw bytes, or the JSON text.  A violation is flattened
    to one record per reported item so that two findings at different coordinates on
    the same net are two entries rather than one -- the position is what a reader
    needs in order to go and look.
    """
    document = _load(source)
    if not isinstance(document, dict):
        raise ErcError('an ERC report must be a JSON object')

    violations = []
    sheets = []
    for sheet in document.get('sheets') or ():
        if not isinstance(sheet, dict):
            continue
        sheet_path = sheet.get('path') or sheet.get('filename') or ''
        found = 0
        for violation in sheet.get('violations') or ():
            if not isinstance(violation, dict):
                continue
            found += 1
            items = violation.get('items') or [{}]
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    item = {}
                violations.append({
                    'sheet': sheet_path,
                    'severity': violation.get('severity'),
                    'type': violation.get('type'),
                    'description': violation.get('description'),
                    'item': item.get('description'),
                    'position': item.get('pos'),
                    # A violation with several items is one finding drawn at several
                    # places; the ordinal keeps them distinguishable without pretending
                    # they are independent problems.
                    'item_ordinal': index,
                })
        sheets.append({'path': sheet_path, 'violations': found})

    counts = {name: 0 for name in _SEVERITY_ORDER}
    for violation in violations:
        counts[violation['severity']] = counts.get(violation['severity'], 0) + 1
    return {
        'kicad_version': document.get('kicad_version'),
        'coordinate_units': document.get('coordinate_units'),
        'source': document.get('source'),
        'sheets': sheets,
        'violations': violations,
        'count': len(violations),
        'by_severity': counts,
        'ok': not violations,
    }


def summarize(report):
    """The one-line verdict, in the same shape the rest of the CLI prints."""
    if report['ok']:
        return 'ERC clean: no violations'
    parts = [f'{count} {name}'
             for name, count in report['by_severity'].items() if count]
    return f'ERC: {report["count"]} violation item(s) ({", ".join(parts)})'


def _load(source):
    if isinstance(source, (bytes, bytearray)):
        text = bytes(source).decode('utf-8')
    elif isinstance(source, Path):
        text = source.read_text(encoding='utf-8')
    elif isinstance(source, str):
        # Any JSON document starts with `{` or `[`, so anything else must be a path.
        # Narrower than "starts with `{`" on purpose: a truncated report still has to
        # reach the parser so its error says what is wrong with the JSON, rather than
        # being reported as a filename that does not exist.
        text = source if source.lstrip('﻿ \t\r\n').startswith(('{', '[')) \
            else Path(source).read_text(encoding='utf-8')
    else:
        raise ErcError(f'cannot read an ERC report from {type(source).__name__}')
    try:
        return json.loads(text)
    except ValueError as error:
        raise ErcError(f'not an ERC report: {error}') from None
