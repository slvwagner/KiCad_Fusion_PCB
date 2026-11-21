"""Read the layer stack a board declares, and label it an estimate.

A stackup is a fabrication decision, not a property of a ``.kicad_pcb``.  The file
declares which copper layers exist and how thick the board is, but it says nothing
about what a fabricator will actually build: the dielectric thickness and material,
the prepreg, and the finished copper weight are only fixed once a fabricator
confirms them.  Reading the file tells you what the designer *asked for*, and that
is worth recording -- but it is an estimate, not a verification.

So every report this module returns carries ``verified: false`` and a note saying
what is still open.  The gate treats the stackup as a ``not_verified`` clause until
a human waives it with a fabricator's confirmation, and nothing here ever flips
that flag on its own.
"""

from pathlib import Path

from .. import board_thickness
from ..ir.sexpr import SExprError, atoms, child, parse

__all__ = ['StackupError', 'read_stackup', 'copper_layers', 'board_thickness_mm']

# A copper layer's name ends in ".Cu" in KiCad 10; every other layer (masks,
# silks, Edge.Cuts, courtyards) is a non-copper layer with a different suffix.
_COPPER_SUFFIX = '.Cu'


class StackupError(RuntimeError):
    """Raised when a board's stack cannot be read at all."""


def _board(source):
    """Parse a board (path or text) into its root node, or raise."""
    if isinstance(source, Path):
        text = source.read_text(encoding='utf-8')
    elif isinstance(source, str) and not source.lstrip(' \t\r\n').startswith('('):
        text = Path(source).read_text(encoding='utf-8')
    else:
        text = source
    try:
        root = parse(text)
    except SExprError as error:
        raise StackupError(f'not a KiCad board: {error}') from None
    if root.tag != 'kicad_pcb':
        raise StackupError(f'not a KiCad board: root is <{root.tag}>')
    return root


def copper_layers(source):
    """Every copper layer a board declares, in layer order.

    Returns the names only (``['F.Cu', 'In1.Cu', 'B.Cu']``).  The layer number and
    the ``signal``/``user`` type are not part of the answer because neither is a
    fabrication fact: what matters to a fabricator is the *count and order* of the
    copper layers, and both are read off the declaration here.
    """
    root = _board(source)
    layers = child(root, 'layers')
    if layers is None:
        return []
    found = []
    for layer in layers[1:]:
        leaves = atoms(layer)
        # Each layer is ``(N "name" type)`` -- three leaves after the index.
        if len(leaves) >= 2 and str(leaves[-2]).endswith(_COPPER_SUFFIX):
            found.append(str(leaves[-2]))
    return found


def board_thickness_mm(source):
    """The board thickness a board declares, in millimetres, or ``None``.

    Read from ``(general (thickness ...))``.  The value is what the board file
    says, which is not always what anyone decided: an importer or a writer that
    was told nothing puts the engine's default there, and it reads the same as a
    decision.  Where it came from is ``kicad_fusion.board_thickness``'s subject;
    a board with a detailed ``(stackup ...)`` also states a total there, and
    :func:`read_stackup` reports whether the two agree.
    """
    root = _board(source)
    general = child(root, 'general')
    if general is None:
        return None
    thickness = child(general, 'thickness')
    if thickness is None:
        return None
    leaves = atoms(thickness)
    if not leaves:
        return None
    try:
        return float(leaves[0])
    except (TypeError, ValueError):
        return None


def read_stackup(source):
    """The whole declared stack, labelled as an estimate.

    Returns a plain dict so it serializes into the fabrication manifest unchanged.
    ``verified`` is always ``false``: nothing here confirms a fabricator will build
    this stack, and the note says precisely what is still open rather than leaving
    the reader to infer it.
    """
    copper = copper_layers(source)
    try:
        declared = board_thickness.read(source)
    except board_thickness.BoardThicknessError as error:
        raise StackupError(str(error)) from None
    return {
        'copper_layers': copper,
        'layer_count': len(copper),
        'board_thickness_mm': board_thickness_mm(source),
        # The detailed stack's own total, when the board carries one: the engine
        # works from that, so a general thickness that disagrees with it is a
        # board saying two things (``thickness_consistent`` false).
        'stack_sum_mm': declared['stackup']['sum_mm'] if declared['stackup'] else None,
        'thickness_consistent': declared['consistent'],
        'equals_engine_default': declared['general_mm'] is not None and abs(
            declared['general_mm'] - board_thickness.ENGINE_DEFAULT_MM)
            <= board_thickness.TOLERANCE_MM,
        'verified': False,
        'note': 'dielectric material and thickness, prepreg, and finished copper '
                'weight are not confirmed by a fabricator; this is the designer\'s '
                'declared stack, not a measured one',
        'source': str(source) if isinstance(source, Path) else None,
    }
