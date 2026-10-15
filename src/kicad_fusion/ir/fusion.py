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
"""

import io
import json
import zipfile
from pathlib import Path

__all__ = ['FusionError', 'FusionArchive']

_SCHEMATIC = '.fsch'
_BOARD = '.fbrd'
_PROJECT = '.fprj'
_THREE_D = '.f3d'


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
        payload = self._outer.read(member)
        try:
            container = zipfile.ZipFile(io.BytesIO(payload))
        except zipfile.BadZipFile:
            # Not nested: the member already is the document, if it is XML.
            if _looks_like_xml(payload):
                return payload
            raise FusionError(f'{member} is neither a nested zip nor XML') from None
        candidates = [n for n in container.namelist()
                      if n.endswith(inner_suffix) and 'BlobParts' in n]
        if len(candidates) != 1:
            raise FusionError(
                f'expected exactly one {inner_suffix} inside {member}, found '
                f'{len(candidates)}: {candidates[:5]}')
        return container.read(candidates[0])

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
