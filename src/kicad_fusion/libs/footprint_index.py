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
from ..ir.sexpr import Node, atoms, child, children, parse

__all__ = ['FootprintIndexError', 'FootprintIndex', 'FootprintDef', 'PadDef',
           'iter_footprint_dirs', 'pad_geometry']

FootprintDef = collections.namedtuple('FootprintDef', 'library name lib_id pads')

# A pad as the board half needs it: where it is, how big, what shape, which copper
# layers it reaches, and whether it is drilled.  ``number`` is an opaque string
# (``1``, ``EP``, ``A``); ``layers`` spells which copper faces carry it (``F.Cu``,
# ``*.Cu``).  ``drill`` is None for an SMD pad.
PadDef = collections.namedtuple(
    'PadDef', 'number type shape x y angle width height drill layers')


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

    def source_path(self, lib_id):
        """The ``.kicad_mod`` file a footprint lives in, or ``None``."""
        nick, _, name = str(lib_id).partition(':')
        if not nick or not name or nick not in self._by_name:
            return None
        path = self._path(nick, name)
        return path if path.is_file() else None

    def geometry(self, lib_id):
        """Every pad of a footprint with its geometry, as a :class:`PadDef` tuple.

        Where :meth:`pads` answers "which terminals exist" -- enough to catch a pin
        with no land -- this answers "where is each land and how big", which is what
        placement and routing need.  A pad's position is relative to the footprint
        origin, so a caller adds the placement to reach board coordinates.
        """
        path = self.source_path(lib_id)
        if path is None:
            return ()
        try:
            return tuple(pad_geometry(path))
        except (OSError, ValueError) as error:
            raise FootprintIndexError(f'{path}: {error}') from None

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


def _number(raw, default=0.0):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def pad_geometry(path):
    """Parse a ``.kicad_mod`` file into its pads, as :class:`PadDef` tuples.

    Reads position, size, shape, drill and layer set for each pad.  Geometry is a
    hint for placement and routing, never evidence of connectivity -- a malformed
    coordinate falls back to 0.0 rather than failing, because correctness is
    asserted by KiCad's own DRC, not by these numbers.
    """
    tree = parse(Path(path).read_text(encoding='utf-8'))
    if tree.tag != 'footprint':
        raise FootprintIndexError(f'{path}: root is {tree.tag!r}, not footprint')

    found = []
    for pad in children(tree, 'pad'):
        if len(pad) < 2 or isinstance(pad[1], Node):
            continue
        number = str(pad[1]).strip()
        if not number:
            continue
        pad_type = str(pad[2]) if len(pad) > 2 else 'smd'
        shape = str(pad[3]) if len(pad) > 3 else 'circle'
        at = child(pad, 'at')
        size = child(pad, 'size')
        drill = child(pad, 'drill')
        layers = child(pad, 'layers')

        at_leaf = atoms(at) if at is not None else []
        x = _number(at_leaf[0]) if at_leaf else 0.0
        y = _number(at_leaf[1]) if len(at_leaf) > 1 else 0.0
        angle = _number(at_leaf[2]) if len(at_leaf) > 2 else 0.0

        size_leaf = atoms(size) if size is not None else []
        width = _number(size_leaf[0], 1.0) if size_leaf else 1.0
        height = _number(size_leaf[1], 1.0) if len(size_leaf) > 1 else width

        drill_leaf = atoms(drill) if drill is not None else []
        hole = _number(drill_leaf[0]) if drill_leaf else None

        layer_names = [str(a) for a in atoms(layers)] if layers is not None else ['F.Cu']
        found.append(PadDef(number, pad_type, shape, x, y, angle, width, height,
                            hole, tuple(layer_names)))
    return found
