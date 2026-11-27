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

**A copper restrict names its layers in an attribute the importer does not read.**
EAGLE drew a copper restrict on layer 41 for the top and 42 for the bottom.
Fusion draws it on layer 41 -- which its layer table now calls ``RestrictCopper`` --
and says *which* copper layers in ``restrictlayers``, a list in the ``layerSetup``
numbering: ``restrictlayers="1"`` is the top, ``"1,64"`` both faces of a board whose
bottom copper layer is 64.  KiCad's importer looks at the layer number alone, so
every such shape arrived as a top-only keepout: measured, the mounting holes of one
board lost the bottom half of their copper keepout on the first import, and a
board saved by Fusion lost every bottom keepout it had.

So the attribute is resolved here, into the two-layer spelling the importer does
understand: one shape on 41 for the top, one on 42 for the bottom, both when both
are named.  In a package this is the footprint's own frame, so a mirrored part
carries the keepout to the other face exactly as the importer mirrors everything
else.  What those two layers cannot say is refused, never dropped: an inner
copper layer, a layer the stack does not have, the attribute on a shape other
than a copper restrict.  Which number is a face is read from the stack and not
from its position in the text: a blind-via stack writes ``[2:1+2*63+64:63]``,
whose first and last numbers are via depths, not layers (``_copper_stack``).

Which shape forms survive was measured too (KiCad 10.0.6), because a rewritten
layer is no use on a form the importer discards.  A circle or a polygon on a
restrict layer becomes a keepout in a package and on the board.  A
``<polygonshape>`` -- the form Fusion itself saves board-level restricts in --
becomes nothing at all, on any of the three restrict layers, with no warning: a
board saved by Fusion and imported directly arrived with none of its 27 keepouts.
A rectangle is kept in a package and discarded on the board.  A wire is discarded
everywhere.  Hence: every ``<polygonshape>`` on layers 41..43 is rewritten as the
plain polygon with the same vertices; a rectangle that carries the attribute
becomes its four corners; a wire that carries it is refused.  Shapes without the
attribute are otherwise left exactly as they were -- including the plain wire and
board-level rectangle the importer discards, which this module does not repair.

Everything here is deliberately confined to import. Nothing rewrites nets or
placement, the only geometry rewritten is the spelling of a restrict shape, and the
caller keeps the original bytes.
"""

import copy
import math
import re
import xml.etree.ElementTree as ET

__all__ = ['EagleCompatError', 'normalize_for_kicad', 'LAYER_RENAMES',
           'MAX_STANDARD_LAYER', 'EXTENDED_COPPER_MIN',
           'RESTRICT_TOP', 'RESTRICT_BOTTOM', 'RESTRICT_VIAS',
           'copper_stack', 'copper_faces']

# KiCad's EAGLE importer knows the standard stack: 1..16, top to bottom.
MAX_STANDARD_LAYER = 16

# Fusion numbers copper layers beyond the standard stack from 300 upwards.
EXTENDED_COPPER_MIN = 300

# The three restrict layers as KiCad's importer reads them, by number alone: a
# copper keepout on the top face, one on the bottom face, and a via keepout on
# every copper layer.
RESTRICT_TOP = '41'
RESTRICT_BOTTOM = '42'
RESTRICT_VIAS = '43'
_RESTRICT_LAYERS = (RESTRICT_TOP, RESTRICT_BOTTOM, RESTRICT_VIAS)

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


def normalize_for_kicad(xml_bytes, notes=None):
    """Return EAGLE XML with the Fusion differences repaired.

    Takes and returns bytes so a caller can hash the input and the output
    independently and keep both.

    ``notes``, when a dict is passed, receives what the returned tuple has no
    slot for: ``notes['restricts']``, how many restrict shapes were rewritten, by
    what was done to them (see :func:`_resolve_restricts`).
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
    # Before the stack is renumbered: ``restrictlayers`` is written in the
    # numbering ``layerSetup`` still has at this point.
    restricts = _resolve_restricts(drawing)
    if notes is not None:
        notes['restricts'] = restricts
    stack = _normalize_stack(drawing)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), layers, renamed, stack


def _copper_stack(setup):
    """The copper layer numbers of a ``layerSetup`` value, top to bottom.

    The value is the stack as a formula -- ``(1+2*63+64)``: ``*`` a core, ``+`` a
    prepreg, parentheses a via span -- and every number in it is a copper layer,
    written once, in stack order.  With one exception, which is why this is not
    simply "every number": a blind-via span is written in square brackets with
    the layer it reaches *outside* the stack, before and after a colon.
    ``[2:1+2*63+64:63]`` is the same four layers 1, 2, 63, 64 with blind vias
    from 1 to 2 and from 64 to 63; read naively its first number is 2 and its
    last 63, which made an inner-layer restrict a face keepout and refused the
    real faces as inner.  Those depth numbers are removed before the stack is
    read.

    The bracket form is EAGLE's documented syntax; no file with both a blind-via
    stack and ``restrictlayers`` has been measured.  So what is left after the
    documented form is removed has to be exactly a stack, or the value is
    refused: a colon that is not a span's, or a layer written twice, is a setup
    this does not understand, and the faces are not guessed from it.
    """
    stack_text = re.sub(r'\[\s*\d+\s*:', '[', setup)
    stack_text = re.sub(r':\s*\d+\s*\]', ']', stack_text)
    stack = [int(n) for n in re.findall(r'\d+', stack_text)]
    if ':' in stack_text or len(set(stack)) != len(stack):
        raise EagleCompatError(
            f'layerSetup {setup!r} is not a stack this can read top to bottom '
            f'(a via span outside the [n:...:n] form, or a layer written twice)')
    return stack


def through_extent(document):
    """The via extent of a through via on this design: first to last copper layer of its
    ``layerSetup``, in that numbering (measured: ``(1*64)``, ``(1+2*63+64)`` and
    ``(1+2*3+62*63+64)`` all write through vias as ``1-64``). ``None`` when the design has no
    ``layerSetup``; a value this cannot read raises ``EagleCompatError``."""
    setup = next((p.get('value') for p in document.iter('param') if p.get('name') == 'layerSetup'), None)
    if not setup:
        return None
    stack = _copper_stack(setup)
    if len(stack) < 2:
        raise EagleCompatError('layerSetup %r has fewer than two copper layers' % setup)
    return '%d-%d' % (stack[0], stack[-1])


def _copper_faces(drawing):
    """``{layer number: 'top' | 'inner' | 'bottom'}`` in the ``layerSetup`` numbering.

    ``None`` when the document states no stack.  The numbering is the one
    ``restrictlayers`` was measured in: a four-layer board whose setup reads
    ``(1+2*63+64)`` writes its both-faces restrict as ``"1,64"``, while its layer
    *table* calls the same bottom layer 304.  Only the measured numbering is
    accepted; a number from the other one is a layer this lookup does not have,
    and is refused by the caller.  Raises when the setup is there and cannot be
    read as a stack (:func:`_copper_stack`).
    """
    for param in drawing.findall('board/designrules/param'):
        if param.get('name') == 'layerSetup':
            stack = _copper_stack(param.get('value') or '')
            if not stack:
                return None
            faces = {number: 'inner' for number in stack}
            faces[stack[-1]] = 'bottom'
            faces[stack[0]] = 'top'
            return faces
    return None


# Public names for the two stack readers, for read-only tools that list a board
# (``ir/inspect_design.py``, ``verify/keepouts.py``).  One reading of ``layerSetup``:
# a second one would have to rediscover the blind-via bracket case recorded above.
copper_stack = _copper_stack
copper_faces = _copper_faces


def _where(shape, parents):
    """Name a shape for a refusal: its form, and the package or the board."""
    node, owner = shape, 'the board'
    while node in parents:
        node = parents[node]
        if node.tag == 'package':
            owner = 'package %r' % node.get('name')
            break
    return '<%s> on layer %s of %s' % (shape.tag, shape.get('layer'), owner)


def _polygon_from_shape(shape, where):
    """The legacy ``<polygon>`` with the vertices of a ``<polygonshape>``."""
    if shape.findall('polygonholelist/*'):
        raise EagleCompatError(
            f'{where} has holes; a restrict with holes has no legacy form')
    points = shape.findall('polygonoutlineobjects/vertex')
    if len(points) < 3:
        raise EagleCompatError(f'{where} has no closed boundary')
    polygon = ET.Element('polygon', {'width': '0', 'layer': shape.get('layer')})
    polygon.extend(copy.deepcopy(points))
    return polygon


def _polygon_from_rectangle(shape, where):
    """The four corners of a ``<rectangle>``, turned about its centre by ``rot``."""
    try:
        x1, y1, x2, y2 = (float(shape.get(name)) for name in ('x1', 'y1', 'x2', 'y2'))
    except (TypeError, ValueError):
        raise EagleCompatError(f'{where} has no usable corners') from None
    rotation = re.fullmatch(r'R(-?\d+(?:\.\d+)?)', shape.get('rot') or 'R0')
    if rotation is None:
        raise EagleCompatError(f'{where} has rotation {shape.get("rot")!r}; '
                               f'only a plain rotation is understood')
    angle = math.radians(float(rotation.group(1)))
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    polygon = ET.Element('polygon', {'width': '0', 'layer': shape.get('layer')})
    for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
        dx, dy = x - cx, y - cy
        ET.SubElement(polygon, 'vertex', {
            'x': _decimal(cx + dx * math.cos(angle) - dy * math.sin(angle)),
            'y': _decimal(cy + dx * math.sin(angle) + dy * math.cos(angle))})
    return polygon


def _decimal(value):
    """A length in plain decimals: an exponent is not a length to this format's readers."""
    text = format(value, '.9f').rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def _swap(parent, old, new):
    """Replace ``old`` under ``parent`` with the elements of ``new``, in place."""
    at = list(parent).index(old)
    parent.remove(old)
    for offset, node in enumerate(new):
        node.tail = old.tail
        parent.insert(at + offset, node)


def _resolve_restricts(drawing):
    """Rewrite Fusion's restrict shapes into the legacy forms the importer reads.

    Returns ``{what was done: how many shapes}``; empty when nothing needed doing.

    * ``restrictlayers`` on a layer-41/42 shape is resolved against the stack: the
      shape goes to 41 for the top, 42 for the bottom, and is written twice when
      both are named.  The attribute is removed, so the normalized document says
      what it means in the one vocabulary the importer has.
    * A ``<polygonshape>`` on 41, 42 or 43 becomes a ``<polygon>``, with or without
      the attribute -- the importer discards the native form entirely.

    Refused, with the shape named, because the result would be a keepout that is
    silently missing or silently somewhere else: an inner copper layer, a layer
    number the stack does not have, an empty or unreadable list, a ``layerSetup``
    that is absent or cannot be read as a stack, the attribute on a shape that is
    not a copper restrict, and the attribute on a form the importer does not turn
    into a keepout (measured: ``<wire>``).
    """
    parents = {node: parent for parent in drawing.iter() for node in parent}
    stack = []          # read once, and only when a shape needs it
    done = {}

    def count(what):
        done[what] = done.get(what, 0) + 1

    for shape in list(parents):
        listed = shape.get('restrictlayers')
        layer = shape.get('layer')
        if listed is None:
            if shape.tag == 'polygonshape' and layer in _RESTRICT_LAYERS:
                _swap(parents[shape], shape,
                      [_polygon_from_shape(shape, _where(shape, parents))])
                count('polygonshape_to_polygon')
            continue

        where = _where(shape, parents)
        if layer not in (RESTRICT_TOP, RESTRICT_BOTTOM):
            raise EagleCompatError(
                f'{where} carries restrictlayers="{listed}", which is only understood '
                f'on a copper restrict (layer {RESTRICT_TOP} or {RESTRICT_BOTTOM})')
        if not stack:
            # Only now: a setup this cannot read stops a document that depends
            # on it, and no other.
            stack.append(_copper_faces(drawing))
        faces = stack[0]
        if faces is None:
            raise EagleCompatError(
                f'{where} carries restrictlayers="{listed}" but the document has no '
                f'layerSetup to say which copper layers those are')
        numbers = [part for part in re.split(r'[,\s]+', listed.strip()) if part]
        if not numbers or any(_as_int(part) is None for part in numbers):
            raise EagleCompatError(
                f'{where} carries restrictlayers="{listed}", which names no copper layer')
        named = set()
        for number in map(int, numbers):
            face = faces.get(number)
            if face is None:
                raise EagleCompatError(
                    f'{where} restricts copper layer {number}, which is not in the '
                    f'stack {sorted(faces)}')
            if face == 'inner':
                raise EagleCompatError(
                    f'{where} restricts inner copper layer {number} '
                    f'(restrictlayers="{listed}"); the KiCad EAGLE import path can '
                    f'carry a copper restrict on the two faces only')
            named.add(face)

        if shape.tag in ('circle', 'polygon'):
            base = shape
        elif shape.tag == 'polygonshape':
            base = _polygon_from_shape(shape, where)
            count('polygonshape_to_polygon')
        elif shape.tag == 'rectangle':
            base = _polygon_from_rectangle(shape, where)
            count('rectangle_to_polygon')
        else:
            raise EagleCompatError(
                f'{where} carries restrictlayers="{listed}", but the importer makes '
                f'no keepout from a <{shape.tag}>')
        written = []
        for face, legacy in (('top', RESTRICT_TOP), ('bottom', RESTRICT_BOTTOM)):
            if face in named:
                twin = copy.deepcopy(base)
                twin.set('layer', legacy)
                twin.attrib.pop('restrictlayers', None)
                written.append(twin)
        _swap(parents[shape], shape, written)
        count('restrictlayers_' + '_and_'.join(
            face for face in ('top', 'bottom') if face in named))
    return done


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

    # read with the blind-via-aware reader: a plain digit scan counts the [n:...:n] depth
    # numbers as layers and miscounts every blind-via stack. A setup this cannot read is not
    # refused here: only the stages that depend on the reading refuse it (restricts).
    try:
        stack = _copper_stack(setup.get('value') or '')
    except EagleCompatError:
        return {}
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
        # The layer table can mark more copper layers active than the stack has (a
        # 2-layer stack ``(1*64)`` whose table still lists two inner signal layers as
        # active). The board's own ``layerstackup`` then names the physical copper, in
        # order, as ``Signal`` layerdefs with their table numbers -- that list decides
        # when its length matches the stack. Without it, every via (``extent="1-64"``)
        # was dropped by the importer on such a board.
        signal = [_as_int(d.get('layer')) for d in board.iter('layerdef') if d.get('type') == 'Signal']
        if len(signal) == len(stack) and None not in signal and all(n in declared for n in signal):
            declared = signal
    if declared and len(declared) != len(stack):
        # The two lists do not agree, so there is no positional mapping to trust. Importing
        # anyway would let KiCad's importer drop the unmapped layers with their tracks and
        # vias without a word, so the board is refused instead.
        raise EagleCompatError(
            'layerSetup %r names %d copper layers but the layer table marks %d active (%s) and no '
            'layer stack-up resolves them; the copper layers cannot be mapped without losing copper'
            % (setup.get('value'), len(stack), len(declared), ', '.join(map(str, declared))))
    if not declared:
        # a layer table that names no copper at all describes nothing to remap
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
