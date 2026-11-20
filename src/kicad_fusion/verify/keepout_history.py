"""Walk a project's board files and list where the keepout census changes.

Read-only.  The question it answers used to be answered by hand: *"this board
has a keepout on one face only -- since when?"*  Every board file under a root is
read, its rule areas (KiCad) or restrict shapes (Fusion / EAGLE) are counted by
kind and layer set through :mod:`kicad_fusion.verify.keepouts`, the files are put
in modification order, and only the files whose census differs from the one
before are listed.

    python -m kicad_fusion.verify.keepout_history <project-root> [--archives]
        [--out REPORT.json]

A board file is a ``.kicad_pcb``, a ``.brd``, a ``.fbrd`` or a ``.f3z``; with
``--archives`` also every member with one of those suffixes inside a ``.zip``.
Archives are read in memory, member by member; nothing is extracted and nothing
is executed.  Exit 0 when the census never changes, 5 when it does, 6 when any
board file could not be read (it is listed under ``not_verified`` with the
reason, never skipped -- and 6 wins over 5, because a history with a hole in it
has not been established), 2 for a root that is not a directory.

Four things keep the list from saying more than was measured:

* **Modification time orders the list and proves nothing.**  A copied file
  carries the time of the copy, an archive member the time its writer recorded.
  Every row carries the sha256 of the bytes it describes; ``order_basis`` in the
  report says this in words.
* **Identical bytes are one board.**  Files with the same sha256 are collapsed
  into one row, placed at the earliest time any copy carries, with the other
  paths under ``same_bytes``.
* **The census is the multiset "kind + layer set", not a total.**  Two boards
  with ten keepouts each differ when one has lost a face.
* **A native board counts every drawn restrict**, a KiCad board every rule area.
  The vocabulary is shared (``copper B.Cu+F.Cu``), the counting is not: an
  importer drops some drawn forms, so a change between a native row and a KiCad
  row may be the format and not an edit.  Each change says which formats it is
  between, and native rows carry ``forms``.

A native archive that holds no board document (a schematic saved alone) is not a
board that failed to read; it is listed under ``no_board`` and does not make the
run exit 6.  A ``.zip`` inside a ``.zip`` is not opened.  Links are not followed.
"""

import argparse
import datetime
import io
import os
import sys
import time
import zipfile
from pathlib import Path

from .. import evidence, readonly
from ..ir import fusion
from ..review.kicad_review import safe_member
from . import keepouts

__all__ = ['BOARD_SUFFIXES', 'census', 'candidates', 'history', 'ORDER_BASIS']

BOARD_SUFFIXES = ('.kicad_pcb', '.brd', '.fbrd', '.f3z')

ORDER_BASIS = ('modification time, then path: an ordering hint, not evidence -- a '
               'copied file carries the time of the copy; rows are bound by sha256')


def census(payload, label='board'):
    """``{'format', 'rule_areas', 'totals', 'forms'}`` for one board's bytes.

    ``None`` for a native input that holds no board document.  Raises
    :class:`ValueError` for anything else that cannot be read completely.
    """
    kicad = payload[:64].lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'(')
    if not kicad and fusion.documents_from_bytes(payload, label)['board'] is None:
        return None
    form, rows = keepouts.read_payload(payload, label)
    summary = keepouts.summary(rows)
    out = {'format': form, 'rule_areas': summary['rule_areas'],
           'totals': summary['totals']}
    if form == 'native':
        out['forms'] = keepouts.forms(rows)
    return out


def _stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc) \
        .strftime('%Y-%m-%dT%H:%M:%SZ')


def _is_link(path):
    return os.path.islink(path) or getattr(os.path, 'isjunction', lambda _: False)(path)


def candidates(root, archives=False):
    """Yield ``(name, mtime seconds, time source, payload or None, problem)``.

    ``name`` is relative to ``root`` with forward slashes; an archive member is
    ``archive.zip!member``.  A file that cannot be read arrives with ``payload``
    ``None`` and the reason, so the caller lists it.
    """
    root = Path(root)
    for folder, folders, files in os.walk(root):
        folders[:] = sorted(name for name in folders
                            if not _is_link(os.path.join(folder, name)))
        for name in sorted(files):
            path = Path(folder) / name
            suffix = path.suffix.lower()
            relative = path.relative_to(root).as_posix()
            if suffix not in BOARD_SUFFIXES and not (archives and suffix == '.zip'):
                continue
            try:
                if _is_link(path):
                    raise OSError('a link, not followed')
                status = path.stat()
                if status.st_size > fusion.MAX_DOCUMENT_BYTES:
                    raise OSError('%d bytes, more than a design document holds'
                                  % status.st_size)
                payload = path.read_bytes()
            except OSError as error:
                yield relative, 0.0, 'none', None, str(error)
                continue
            if suffix in BOARD_SUFFIXES:
                yield relative, status.st_mtime, 'file modification time', payload, None
            else:
                yield from _members(relative, payload)


def _members(relative, payload):
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as error:
        yield relative, 0.0, 'none', None, 'not a readable zip archive: %s' % error
        return
    with archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.lower().endswith(BOARD_SUFFIXES):
                continue
            name = relative + '!' + info.filename
            try:
                safe_member(info.filename)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('a link, not followed')
                if info.file_size > fusion.MAX_DOCUMENT_BYTES:
                    raise ValueError('declares %d bytes, more than a design document '
                                     'holds' % info.file_size)
                seconds = time.mktime(info.date_time + (0, 0, -1))
                member = archive.read(info)
            except (ValueError, OverflowError, RuntimeError, zipfile.BadZipFile,
                    OSError) as error:
                yield name, 0.0, 'none', None, str(error)
                continue
            yield name, seconds, 'time recorded in the archive', member, None


def history(root, archives=False):
    """The report: every distinct board in order, and where the census changes."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f'{root} is not a directory')
    by_hash, not_verified, no_board = {}, [], []
    for name, seconds, source, payload, problem in candidates(root, archives):
        if payload is None:
            not_verified.append({'path': name, 'sha256': None, 'reason': problem})
            continue
        digest = evidence.digest_bytes(payload)
        if digest in by_hash:
            row = by_hash[digest]
            row['same_bytes'].append(name)
            if seconds < row['_seconds']:
                # the earliest copy names the row; the others stay listed
                row['same_bytes'].remove(name)
                row['same_bytes'].append(row['path'])
                row.update(path=name, _seconds=seconds, mtime=_stamp(seconds),
                           mtime_source=source)
            row['same_bytes'].sort()
            continue
        try:
            counted = census(payload, name)
        except (ValueError, KeyError, UnicodeDecodeError, RecursionError) as error:
            not_verified.append({'path': name, 'sha256': digest,
                                 'reason': str(error) or type(error).__name__})
            continue
        if counted is None:
            no_board.append({'path': name, 'sha256': digest})
            continue
        by_hash[digest] = {'path': name, 'sha256': digest, 'bytes': len(payload),
                           '_seconds': seconds, 'mtime': _stamp(seconds),
                           'mtime_source': source, 'same_bytes': [], **counted}
    rows = sorted(by_hash.values(), key=lambda row: (row['_seconds'], row['path']))
    changes, previous = [], None
    for row in rows:
        del row['_seconds']
        if previous is None:
            row['changed_from_previous'] = None
        else:
            row['changed_from_previous'] = row['totals'] != previous['totals']
            if row['changed_from_previous']:
                labels = sorted(set(row['totals']) | set(previous['totals']))
                changes.append({
                    'path': row['path'], 'sha256': row['sha256'], 'mtime': row['mtime'],
                    'format': row['format'],
                    'previous_path': previous['path'],
                    'previous_sha256': previous['sha256'],
                    'previous_format': previous['format'],
                    'across_formats': row['format'] != previous['format'],
                    'delta': {label: [previous['totals'].get(label, 0),
                                      row['totals'].get(label, 0)]
                              for label in labels
                              if previous['totals'].get(label, 0)
                              != row['totals'].get(label, 0)},
                    'totals': row['totals']})
        previous = row
    return {
        'root': str(root), 'archives': bool(archives), 'order_basis': ORDER_BASIS,
        'boards_read': len(rows),
        'baseline': None if not rows else {
            key: rows[0][key] for key in ('path', 'sha256', 'mtime', 'format', 'totals')},
        'changes': changes,
        'not_verified': not_verified,
        'no_board': no_board,
        'boards': rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='List, in modification order, the board files under a root whose '
                    'keepout census differs from the one before. Read-only. Exit 0 no '
                    'change, 5 changes, 6 a board could not be read, 2 bad root.')
    parser.add_argument('root', type=Path)
    parser.add_argument('--archives', action='store_true',
                        help='also read board members inside .zip files (in memory)')
    parser.add_argument('--changes-only', action='store_true',
                        help='leave the full per-board list out of the report')
    parser.add_argument('--out', type=Path,
                        help='write the report here (UTF-8) and not to stdout')
    args = parser.parse_args(argv)
    try:
        report = history(args.root, args.archives)
        if args.changes_only:
            del report['boards']
        readonly.emit(report, args.out, [args.root])
    except (ValueError, OSError) as error:
        print(f'keepout_history: {error}', file=sys.stderr)
        return readonly.TOOLING
    if report['not_verified']:
        return readonly.NOT_VERIFIED
    return readonly.FINDINGS if report['changes'] else readonly.OK


if __name__ == '__main__':
    raise SystemExit(main())
