"""Read Fusion Electronics archives.

A Fusion ``.f3z`` is a zip whose members are themselves zips: one ``.fsch``
(schematic), one ``.fbrd`` (board), the 3D document and the project.  The actual
EAGLE-format XML lives inside those, under a ``electron.BlobParts`` member named
``ExtFile.<guid>.sch`` or ``ExtFile.<guid>.brd``.

None of that nesting is documented by Autodesk.  So every lookup here insists on
finding **exactly one** match and raises otherwise.  The tempting shortcut --
"take the first entry ending in .brd" -- silently picks the wrong document the
first time an archive carries a second board, and the failure then looks like
corrupt geometry rather than a bad reader.

**Three shapes hold the same two documents**, and :func:`read_documents` reads
all of them, in memory, without extracting anything:

* the ``.f3z`` archive above (zip in zip);
* a document container on its own -- a ``.fsch`` or ``.fbrd`` saved or exported
  alone, whose members sit under ``... Document Asset[Active]/electron.BlobParts/``
  directly.  :class:`FusionArchive` refuses these (measured: *"expected exactly
  one .fsch member ... found 0"*), which is why a single schematic used to be
  read by hand;
* the bare EAGLE XML, a ``.sch`` or ``.brd``.

The shape is decided by what the bytes are, never by the file's suffix: a
suffix is a name, and a renamed file is still what it is.
"""

import hashlib
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

__all__ = ['FusionError', 'FusionArchive', 'read_documents', 'documents_from_bytes',
           'parse_eagle']

_SCHEMATIC = '.fsch'
_BOARD = '.fbrd'
_PROJECT = '.fprj'
_THREE_D = '.f3d'

# The inner XML's suffix, per document kind.
_INNER = {'schematic': '.sch', 'board': '.brd'}
_OUTER = {'schematic': _SCHEMATIC, 'board': _BOARD}

# No document measured so far is near this; a member that declares more is not a
# design document, and decompressing it on trust is how an archive fills memory.
MAX_DOCUMENT_BYTES = 256 * 1024 * 1024


class FusionError(ValueError):
    """Raised when an archive is not the shape we expect."""


class FusionArchive:
    """A read-only view of a ``.f3z`` archive."""

    def __init__(self, path):
        self.path = Path(path)
        try:
            self._outer = zipfile.ZipFile(self.path)
        except (OSError, zipfile.BadZipFile) as error:
            raise FusionError(f'{self.path} is not a readable zip archive: {error}') from None

    def close(self):
        self._outer.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @property
    def members(self):
        """Outer member names, in archive order."""
        return self._outer.namelist()

    def outer_member(self, suffix):
        """The single outer member with this suffix.

        Public because the writer needs to name the document it replaces, and a
        writer reaching into private state would break the moment this class is
        reorganised -- silently, on the one path that has no test against a real
        archive.
        """
        found = [n for n in self.members if n.endswith(suffix)]
        if len(found) != 1:
            raise FusionError(
                f'expected exactly one {suffix} member in {self.path.name}, found {len(found)}: '
                f'{found[:5]}')
        return found[0]

    # kept so existing callers keep working; same contract, one implementation
    _outer_member = outer_member

    def read(self, name):
        """The bytes of one outer member."""
        return self._outer.read(name)

    def infolist(self):
        """ZipInfo for every outer member, in archive order."""
        return self._outer.infolist()

    def _document(self, suffix, inner_suffix):
        """The EAGLE XML bytes for a document, nested zip or direct.

        Tolerates both shapes: a nested ``.fsch``/``.fbrd`` container, or the XML
        sitting directly in the outer archive.  Archives produced by different
        Fusion versions have differed here, so guessing one shape would work on
        the developer's file and fail on the next one.
        """
        member = self._outer_member(suffix)
        return _document_in_member(member, self._outer.read(member), inner_suffix)[1]

    def schematic_bytes(self):
        """The EAGLE-format schematic XML."""
        return self._document(_SCHEMATIC, '.sch')

    def board_bytes(self):
        """The EAGLE-format board XML."""
        return self._document(_BOARD, '.brd')

    def manifest(self):
        """The outer ``Manifest.json``, if present."""
        if 'Manifest.json' not in self.members:
            return None
        return json.loads(self._outer.read('Manifest.json').decode('utf-8'))

    def design_description(self):
        if 'DesignDescription.json' not in self.members:
            return None
        return json.loads(self._outer.read('DesignDescription.json').decode('utf-8'))

    def describe(self):
        """Names and sizes of the outer members, largest first.

        Useful as evidence: it records which archive a conversion came from
        without needing to keep the archive itself.
        """
        return {
            'path': str(self.path),
            'name': self.path.name,
            'members': sorted(
                ({'name': i.filename, 'bytes': i.file_size} for i in self._outer.infolist()),
                key=lambda m: -m['bytes']),
            'manifest': self.manifest(),
        }

    def extract(self, directory):
        """Write the schematic and board XML into ``directory``.

        Returns ``{'schematic': path, 'board': path}``.  The caller owns the
        directory; nothing is written outside it.
        """
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        stem = _stem(self.path.name)
        written = {}
        for kind, payload in (('schematic', self.schematic_bytes()),
                              ('board', self.board_bytes())):
            suffix = '.sch' if kind == 'schematic' else '.brd'
            target = directory / f'{stem}{suffix}'
            target.write_bytes(payload)
            written[kind] = target
        return written


def _blobs(container, inner_suffix):
    """Members of a document container that are the document of this kind."""
    return [n for n in container.namelist()
            if n.endswith(inner_suffix) and 'BlobParts' in n]


def _read_member(container, name):
    """One member's bytes, refused when it declares an implausible size."""
    declared = container.getinfo(name).file_size
    if declared > MAX_DOCUMENT_BYTES:
        raise FusionError(
            f'{name} declares {declared} bytes, more than a design document holds '
            f'({MAX_DOCUMENT_BYTES}); refusing to decompress it')
    return container.read(name)


def _document_in_member(member, payload, inner_suffix):
    """``(inner name, XML bytes)`` for one document member, nested zip or direct.

    The single implementation behind :meth:`FusionArchive._document` and
    :func:`documents_from_bytes`, so both insist on the same exactly-one rule.
    The inner name is ``''`` when the member already is the XML.
    """
    try:
        container = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile:
        # Not nested: the member already is the document, if it is XML.
        if _looks_like_xml(payload):
            return '', payload
        raise FusionError(f'{member} is neither a nested zip nor XML') from None
    with container:
        candidates = _blobs(container, inner_suffix)
        if len(candidates) != 1:
            raise FusionError(
                f'expected exactly one {inner_suffix} inside {member}, found '
                f'{len(candidates)}: {candidates[:5]}')
        return candidates[0], _read_member(container, candidates[0])


def parse_eagle(xml_bytes, label='document'):
    """The ``<eagle>`` root of an EAGLE-format document, for reading only.

    Refuses a document that declares its own entities.  Fusion's files carry a
    bare ``<!DOCTYPE eagle SYSTEM "eagle.dtd">`` and nothing else; an internal
    entity table is not part of the format and is the one construct that turns
    reading a file into expanding it.
    """
    if b'<!ENTITY' in xml_bytes:
        raise FusionError(f'{label} declares XML entities; an EAGLE document has none')
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise FusionError(f'{label} is not parseable as XML: {error}') from None
    if root.tag != 'eagle':
        raise FusionError(f'{label} is not an EAGLE document: root is <{root.tag}>')
    return root


def _xml_kind(payload, label):
    """``'schematic'`` or ``'board'`` for a bare EAGLE document, by content."""
    drawing = parse_eagle(payload, label).find('drawing')
    kinds = [kind for kind in ('schematic', 'board')
             if drawing is not None and drawing.find(kind) is not None]
    if len(kinds) != 1:
        raise FusionError(
            f'{label} is an EAGLE document with neither one <schematic> nor one '
            f'<board> under <drawing> (found: {kinds or "none"}); a library is '
            f'read with ir/fusion_native.read_library')
    return kinds[0]


def documents_from_bytes(payload, label='input'):
    """The schematic and board XML held in ``payload``, whatever its shape.

    Returns ``container`` (``'archive'``: a zip holding ``.fsch``/``.fbrd``
    members; ``'document'``: one document container; ``'xml'``: bare EAGLE XML),
    ``schematic`` and ``board`` (XML bytes, or ``None`` when that document is not
    in the input) and ``members`` (where each was found, ``outer!inner``).

    Exactly-one, as everywhere in this module: two candidates for one kind are
    refused, not ranked.  One of the two kinds may be absent -- a schematic saved
    alone has no board -- but an input holding neither is refused.  Nothing is
    written and nothing is extracted to disk.
    """
    found = {'schematic': None, 'board': None}
    members = {}
    if not zipfile.is_zipfile(io.BytesIO(payload)):
        if not _looks_like_xml(payload):
            raise FusionError(f'{label} is neither a zip container nor XML')
        kind = _xml_kind(payload, label)
        found[kind] = payload
        members[kind] = ''
        return {'container': 'xml', **found, 'members': members}

    try:
        outer = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as error:
        raise FusionError(f'{label} is not a readable zip archive: {error}') from None
    with outer:
        names = outer.namelist()
        nested = {kind: [n for n in names if n.endswith(suffix)]
                  for kind, suffix in _OUTER.items()}
        if any(nested.values()):
            container = 'archive'
            for kind, candidates in nested.items():
                if len(candidates) > 1:
                    raise FusionError(
                        f'expected at most one {_OUTER[kind]} member in {label}, found '
                        f'{len(candidates)}: {candidates[:5]}')
                if candidates:
                    inner, found[kind] = _document_in_member(
                        candidates[0], _read_member(outer, candidates[0]), _INNER[kind])
                    members[kind] = candidates[0] + ('!' + inner if inner else '')
        else:
            container = 'document'
            for kind, suffix in _INNER.items():
                candidates = _blobs(outer, suffix)
                if len(candidates) > 1:
                    raise FusionError(
                        f'expected at most one {suffix} document inside {label}, found '
                        f'{len(candidates)}: {candidates[:5]}')
                if candidates:
                    found[kind] = _read_member(outer, candidates[0])
                    members[kind] = candidates[0]
    if found['schematic'] is None and found['board'] is None:
        raise FusionError(
            f'{label} is a zip with no schematic or board document in it '
            f'(no {_SCHEMATIC}/{_BOARD} member and no .sch/.brd under BlobParts)')
    return {'container': container, **found, 'members': members}


def read_documents(path):
    """:func:`documents_from_bytes` for a file, bound to the bytes it read.

    Adds ``path``, ``sha256`` and ``bytes`` of the file itself.  The file is read
    once, so the hash is of exactly the bytes the documents came from.
    """
    path = Path(path)
    try:
        payload = path.read_bytes()
    except OSError as error:
        raise FusionError(f'{path} cannot be read: {error}') from None
    result = documents_from_bytes(payload, path.name)
    return {'path': str(path), 'sha256': hashlib.sha256(payload).hexdigest(),
            'bytes': len(payload), **result}


def _looks_like_xml(payload):
    head = payload[:200].lstrip(b'\xef\xbb\xbf \t\r\n')
    return head.startswith(b'<')


def _stem(filename):
    """A filesystem-safe stem from an archive name.

    Archive names routinely contain spaces and dots, which is fine for a stem
    but not for anything we later use as an identifier.
    """
    base = filename
    for suffix in ('.f3z', '.zip'):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
    return base.strip() or 'design'
