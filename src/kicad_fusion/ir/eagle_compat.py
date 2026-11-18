"""Normalize a Fusion-written EAGLE document so KiCad's importer will read it.

Fusion writes EAGLE XML that is *almost* EAGLE. Two differences are enough to
stop KiCad's importer, and both are narrow enough to fix without touching
anything electrical:

**A layer is missing its ``color`` attribute.** KiCad's EAGLE parser requires
``color`` on every ``<layer>``. Fusion omits it and writes four themed variants
instead -- ``blackcolor``, ``whitecolor``, ``coloredcolor`` and their highlight
forms. The colour is decoration; it never reaches copper. We supply ``color``
from ``coloredcolor`` with the leading alpha byte dropped, because EAGLE's
``color`` is a bare 24-bit ``0xRRGGBB`` while Fusion's values are ``0xAARRGGBB``.

**EAGLE layer 97 ("Info") has no KiCad equivalent.** KiCad resolves layers by
*number* against a fixed table, and 97 is not in it, so anything drawn on it lands
on a layer called ``UNDEFINED`` and the board refuses to load at all -- *"one or
more items were found on undefined layers"*. The source project's own convention is
that free text and annotations belong on 97, so this is not a rare corner: it is
every board note.

Renaming the layer here does *not* fix that on its own -- the importer ignores a
name it cannot resolve to a number, which is how this was found out. The rename is
kept because it makes the normalised document say what it means, and because the
name is the only handle a reader has; the actual placement is done after import,
in :func:`kicad_fusion.emit.kicad_pcb._place_unmapped_annotations`.

**The copper stack uses Fusion's extended layer IDs.** Fusion numbers the inner
signal layers 62, 63, 64 and so on -- a real six-layer board reads
``layerSetup (1+2*3+62*63+64)`` with a layer table naming ``302 Signal 1`` and
``303 Signal 2``.  KiCad's importer understands only the standard EAGLE stack,
copper layers 1..16, where 1 is the top and 16 the bottom.  It therefore maps what
it recognises and *silently drops the rest*: that board arrived as four copper
layers, losing both inner signal layers.  Nothing is visibly wrong, and on an
unrouted board nothing is lost yet -- but a BGA escape needs those layers, so the
board would be unroutable and the reason would not be obvious.

The stack is remapped by *position* onto 1..16, which is what KiCad expects and
what the physical stack actually is.  Nothing about the geometry changes; the same
six layers come out, under the names KiCad uses.

Everything here is deliberately confined to import. Nothing rewrites geometry,
nets or placement, and the caller keeps the original bytes.
"""

import re
import xml.etree.ElementTree as ET

__all__ = ['EagleCompatError', 'normalize_for_kicad', 'LAYER_RENAMES',
           'MAX_STANDARD_LAYER', 'EXTENDED_COPPER_MIN']

# KiCad's EAGLE importer knows the standard stack: 1..16, top to bottom.
MAX_STANDARD_LAYER = 16

# Fusion numbers copper layers beyond the standard stack from 300 upwards.
EXTENDED_COPPER_MIN = 300

# EAGLE layer name -> the KiCad-known name for the same purpose. Only layers with
# no KiCad counterpart belong here; the importer already handles the rest.
LAYER_RENAMES = {
    '97': 'User.Drawings',      # Info  -> documentation
}

# Preference order for the colour we synthesize.  Fusion writes several themed
# variants and no plain `color`.  Iterating the attributes would make the result
# depend on the order Fusion happened to serialize them in, which is not a
# property worth depending on -- `coloredcolor` is the neutral theme, so take it
# first and fall back explicitly.
_THEMED_COLOR = ('coloredcolor', 'blackcolor', 'whitecolor')


class EagleCompatError(ValueError):
    """Raised when a document is not EAGLE XML we can normalize."""


def normalize_for_kicad(xml_bytes):
    """Return EAGLE XML with the two Fusion differences repaired.

    Takes and returns bytes so a caller can hash the input and the output
    independently and keep both.
    """
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise EagleCompatError(f'not parseable as XML: {error}') from None
    if root.tag != 'eagle':
        raise EagleCompatError(f'not an EAGLE document: root is <{root.tag}>')

    drawing = root.find('drawing')
    if drawing is None:
        raise EagleCompatError('EAGLE document has no <drawing>')

    layers = _add_missing_colors(drawing)
    renamed = _rename_layers(drawing)
    stack = _normalize_stack(drawing)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), layers, renamed, stack


def _normalize_stack(drawing):
    """Remap an extended copper stack onto the standard ``1..16`` numbering.

    Returns ``{old: new}``, empty when the stack is already standard or the board
    is not shaped the way this expects.

    Fusion names the extended copper layers inconsistently: the layer *table*
    calls them 302, 303, 304 while ``layerSetup`` calls the same layers 62, 63, 64.
    Both orderings agree, so the stack is read from whichever list has the right
    length and remapped by position: first copper layer to 1 (KiCad's top), last to
    16 (its bottom), the rest to the positions between.

    The layers being remapped onto -- EAGLE's standard ``Route4``..``Route15`` --
    already exist in the table as inactive placeholders, which is convenient: the
    slots are there and unused.  They are repurposed rather than collided with.
    """
    board = drawing.find('board')
    table = drawing.find('layers')
    if board is None or table is None:
        return {}
    setup = None
    for param in board.findall('designrules/param'):
        if param.get('name') == 'layerSetup':
            setup = param
            break
    if setup is None:
        return {}

    stack = [int(n) for n in re.findall(r'\d+', setup.get('value') or '')]
    if len(stack) > MAX_STANDARD_LAYER:
        # KiCad's EAGLE importer takes copper only from EAGLE layers 1..16
        # (pcb_io_eagle.cpp, loadLayerDefs), so a deeper stack cannot pass this
        # import path.  The positional remap below would put layers 17.. onto
        # the same slots and move copper between layers without a word --
        # refuse instead (KiCad itself carries up to 32 copper layers).
        raise EagleCompatError(
            '%d copper layers in layerSetup; the KiCad EAGLE import path carries at '
            'most %d (KiCad itself allows 32)' % (len(stack), MAX_STANDARD_LAYER))
    if len(stack) < 2 or all(1 <= n <= MAX_STANDARD_LAYER for n in stack):
        return {}

    declared = []
    for layer in table.findall('layer'):
        number = _as_int(layer.get('number'))
        if number is None or layer.get('active') != 'yes':
            continue
        if 1 <= number <= MAX_STANDARD_LAYER or number >= EXTENDED_COPPER_MIN:
            declared.append(number)
    if len(declared) != len(stack):
        # The two lists do not agree, so there is no positional mapping to trust.
        # Better to import a board with the wrong layer count than to guess at the
        # stack and silently move copper.
        return {}

    table_mapping = {}
    for position, old in enumerate(declared):
        if position == 0:
            new = 1
        elif position == len(declared) - 1:
            new = MAX_STANDARD_LAYER
        else:
            new = position + 1
        if old != new:
            table_mapping[old] = new
    if not table_mapping:
        return {}

    # Free the target slots first, or the renumbering collides with the inactive
    # placeholders already sitting on them.
    targets = set(table_mapping.values())
    for layer in list(table.findall('layer')):
        number = _as_int(layer.get('number'))
        if number in targets and layer.get('active') != 'yes':
            table.remove(layer)

    for layer in table.findall('layer'):
        number = _as_int(layer.get('number'))
        if number in table_mapping:
            layer.set('number', str(table_mapping[number]))
    for element in drawing.iter():
        layer = _as_int(element.get('layer'))
        if layer in table_mapping:
            element.set('layer', str(table_mapping[layer]))

    # layerSetup names the same layers by their other numbering, so it needs both.
    setup_mapping = dict(zip(stack, (table_mapping.get(old, old) for old in declared)))
    setup.set('value', _replace_numbers(setup.get('value'), setup_mapping))

    # A **via's ``extent`` is written in the layerSetup numbering too**, and it is the one
    # place the remap used to miss. A through via on the extended stack reads
    # ``extent="1-64"`` where 64 is the bottom copper layer; after the table above moves
    # that layer to 16, the extent still points at 64 -- a layer the board no longer has.
    # KiCad's importer then drops the via **silently**: no error, no report entry, and a
    # board that looks imported. Measured on a real archive: 823 of 823 through vias lost,
    # which took the unconnected count from 1146 to 1707 without anything else changing.
    extent_mapping = {**table_mapping, **setup_mapping}
    for element in drawing.iter():
        extent = element.get('extent')
        if not extent or extent_mapping is None:
            continue
        ends = [_as_int(part) for part in extent.split('-')]
        if len(ends) != 2 or None in ends:
            continue
        element.set('extent', '-'.join(str(extent_mapping.get(end, end)) for end in ends))

    changed = {**table_mapping, **setup_mapping}
    # Report only what actually moved; identity pairs are not a change.
    return {old: new for old, new in changed.items() if old != new}


def _replace_numbers(text, mapping):
    """Rewrite every integer in ``text`` that appears as a key of ``mapping``."""
    return re.sub(r'\d+', lambda m: str(mapping.get(int(m.group(0)), m.group(0))), text)


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _add_missing_colors(drawing):
    """Give every ``<layer>`` a ``color`` attribute. Returns how many were added."""
    added = 0
    for layer in drawing.findall('layers/layer'):
        if layer.get('color'):
            continue
        themed = None
        for name in _THEMED_COLOR:
            value = layer.get(name)
            if value and value.startswith('0x'):
                themed = value
                break
        if themed is None:
            continue
        rgb = themed[2:][-6:].rjust(6, '0')
        layer.set('color', '0x' + rgb.upper())
        added += 1
    return added


def _rename_layers(drawing):
    """Remap layers that KiCad does not know. Returns ``{old: (new, count)}``."""
    renamed = {}
    for element in drawing.iter():
        layer = element.get('layer')
        if layer in LAYER_RENAMES:
            element.set('layer', LAYER_RENAMES[layer])
            entry = renamed.setdefault(layer, [LAYER_RENAMES[layer], 0])
            entry[1] += 1
    return renamed
