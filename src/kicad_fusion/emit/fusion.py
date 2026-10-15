"""Write a Fusion Electronics archive back, preserving everything but the documents.

The counterpart to :mod:`kicad_fusion.ir.fusion`. That module reads a ``.f3z``; this
one produces one, so the exchange is not one-way and the upload path does not have to
live in a sibling checkout.

**Only the schematic and the board change.** Every other outer member, and every other
member of the nested document containers, is copied byte-for-byte from the source. That
is not tidiness: a ``.f3z`` carries the physical stackup, the project settings and the
3D document, and a native extended-layer design is only valid while those survive. A
writer that rebuilds the archive from scratch silently drops them, and the result opens
with copper layers missing instead of failing.

**The container shape is preserved, not normalised.** Archives in the wild carry the
EAGLE XML either nested inside a ``.fsch``/``.fbrd`` member or directly in the outer
archive. Whichever the source used, the output uses, because a shape the reader had to
tolerate is not a shape the writer gets to invent.

This path is **not qualified**. It has never been through a real Fusion round trip, so
callers must report it as unverified rather than working -- see ``docs/plan.md``.
"""

import hashlib
import io
import zipfile
from pathlib import Path

from kicad_fusion.ir.fusion import FusionArchive, FusionError

__all__ = ['FusionWriteError', 'repack']

_SCHEMATIC = '.fsch'
_BOARD = '.fbrd'


class FusionWriteError(ValueError):
    """Raised when a replacement would change more than the two documents."""


def repack(source, out, *, schematic=None, board=None):
    """Copy ``source`` to ``out``, replacing only the documents given.

    ``schematic`` and ``board`` are EAGLE-format XML bytes. A document left as
    ``None`` is carried over unchanged.

    Returns a report naming, for every outer member, whether it was replaced or
    preserved and the sha256 of what went in. The report is the evidence that only
    the intended members moved; a caller must be able to check that without
    unzipping the result.
    """
    source = Path(source)
    out = Path(out)
    if schematic is None and board is None:
        raise FusionWriteError('nothing to write: give schematic, board, or both')

    wanted = {}
    if schematic is not None:
        wanted[_SCHEMATIC] = (schematic, '.sch')
    if board is not None:
        wanted[_BOARD] = (board, '.brd')

    with FusionArchive(source) as archive:
        # resolve which outer member each document lives in, before writing anything
        targets = {}
        for suffix, (payload, inner_suffix) in wanted.items():
            member = archive.outer_member(suffix)
            targets[member] = (payload, inner_suffix)

        report = {'source': str(source), 'out': str(out), 'members': {}}
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, 'w') as sink:
            for info in archive.infolist():
                raw = archive.read(info.filename)
                if info.filename in targets:
                    payload, inner_suffix = targets[info.filename]
                    raw = _replace_document(raw, info.filename, inner_suffix, payload)
                    report['members'][info.filename] = {
                        'action': 'replaced', 'bytes': len(raw), 'sha256': _sha(raw)}
                else:
                    report['members'][info.filename] = {
                        'action': 'preserved', 'bytes': len(raw), 'sha256': _sha(raw)}
                sink.writestr(_clone_info(info), raw)
        return report


def _replace_document(raw, member, inner_suffix, payload):
    """Put ``payload`` where the document lives inside this member.

    Nested: rebuild the container, swapping the one ``BlobParts`` document and
    copying its siblings untouched. Direct: the member simply becomes the payload.
    """
    try:
        container = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return payload

    names = container.namelist()
    candidates = [n for n in names if n.endswith(inner_suffix) and 'BlobParts' in n]
    if len(candidates) != 1:
        raise FusionWriteError(
            f'expected exactly one {inner_suffix} inside {member}, found '
            f'{len(candidates)}: {candidates[:5]}')

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as sink:
        for info in container.infolist():
            if info.filename == candidates[0]:
                sink.writestr(_clone_info(info), payload)
            else:
                sink.writestr(_clone_info(info), container.read(info.filename))
    return buffer.getvalue()


def _clone_info(info):
    """A ZipInfo stripped of the fields zipfile recomputes on write.

    Carrying ``CRC`` and the sizes across would hand the writer a stale checksum
    for content that changed, which some readers accept and then fail on later.
    """
    clone = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    clone.compress_type = info.compress_type
    clone.external_attr = info.external_attr
    clone.internal_attr = info.internal_attr
    clone.create_system = info.create_system
    return clone


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()
