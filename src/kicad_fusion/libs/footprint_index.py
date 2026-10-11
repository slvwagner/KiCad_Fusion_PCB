"""Index KiCad's footprint libraries and report the pads a footprint has.

This exists for one assertion, and it is the assertion that catches the mistake
which otherwise survives all the way to fabrication: **every pin a symbol declares
must land on a pad the footprint provides.**  A regulator whose symbol has an
exposed pad, placed in a footprint with three pads and no fourth, is a part that
cannot be soldered -- and nothing downstream says so.  The extra pin does not show
up as unconnected copper, because it never had a land to fail to reach.  A DRC run
is clean and the board is unbuildable.

Libraries are ``<Name>.pretty`` directories of ``.kicad_mod`` files, so the
nickname in ``Lib:Name`` is the directory name with the ``.pretty`` suffix
dropped.  Reading is lazy and per-library for the same reason as the symbol index:
155 directories, and a spec names a few footprints.
"""

import collections
from pathlib import Path

from .. import env
from ..ir.sexpr import Node, children, parse

__all__ = ['FootprintIndexError', 'FootprintIndex', 'FootprintDef', 'iter_footprint_dirs']

FootprintDef = collections.namedtuple('FootprintDef', 'library name lib_id pads')


class FootprintIndexError(RuntimeError):
    """Raised when a footprint library cannot be read or a footprint resolved."""


def iter_footprint_dirs():
    """Every installed footprint library directory, sorted."""
    return env.footprint_libraries()


class FootprintIndex:
    """A lazy view of the installed footprint libraries."""

    def __init__(self, directories=None):
        self._paths = list(directories) if directories is not None else env.footprint_libraries()
        self._by_name = {}
        for path in sorted(self._paths):
            self._by_name.setdefault(Path(path).stem, Path(path))

    @property
    def library_count(self):
        return len(self._by_name)

    def libraries(self):
        return sorted(self._by_name.values())

    def library_names(self):
        """``{footprint library nickname: path}``."""
        return dict(self._by_name)

    def has(self, lib_id):
        nick, _, name = str(lib_id).partition(':')
        if not nick or not name or nick not in self._by_name:
            return False
        return self._path(nick, name).is_file()

    def get(self, lib_id):
        """Resolve ``Lib:Name`` to a :class:`FootprintDef`, or ``None``."""
        nick, _, name = str(lib_id).partition(':')
        if not nick or not name or nick not in self._by_name:
            return None
        path = self._path(nick, name)
        if not path.is_file():
            return None
        return FootprintDef(library=nick, name=name, lib_id=f'{nick}:{name}',
                             pads=self._pads(path))

    def pads(self, lib_id):
        """The pad numbers a footprint provides, sorted, without duplicates."""
        definition = self.get(lib_id)
        return definition.pads if definition else ()

    def names(self, nick):
        """Every footprint name in a library, sorted."""
        if nick not in self._by_name:
            return []
        return sorted(path.stem for path in self._by_name[nick].glob('*.kicad_mod'))

    def _path(self, nick, name):
        return self._by_name[nick] / f'{name}.kicad_mod'

    @staticmethod
    def _pads(path):
        try:
            tree = parse(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise FootprintIndexError(f'{path}: {error}') from None
        if tree.tag != 'footprint':
            raise FootprintIndexError(f'{path}: root is {tree.tag!r}, not footprint')
        found = set()
        for pad in children(tree, 'pad'):
            if len(pad) < 2 or isinstance(pad[1], Node):
                continue
            # An empty pad number is a paste or solder-mask aperture, not a
            # terminal.  Stacked pads legitimately repeat a number, so the result
            # is a set: the question is which terminals exist, not how many lands.
            name = str(pad[1]).strip()
            if name:
                found.add(name)
        return tuple(sorted(found))
