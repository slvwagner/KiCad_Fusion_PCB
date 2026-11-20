"""List what a Fusion or EAGLE design file says: parts, nets, notes, elements, pads, rules, restricts.

Read-only, and the only command here that *lists* a native design.  ``kfr
convert`` turns an archive into a KiCad project and the write paths under
``emit/`` each read the two or three things they need; none of them answers
"what is in this file", which is why that question used to be answered by code
typed into a command line and thrown away.

    python -m kicad_fusion.ir.inspect_design <file> [--parts] [--nets] [--text]
        [--sheets] [--elements] [--pads REF ...] [--outline] [--stack] [--rules]
        [--restricts] [--all] [--out REPORT.json]

``<file>`` is any shape :func:`kicad_fusion.ir.fusion.read_documents` reads: a
``.f3z`` archive, a ``.fsch`` or ``.fbrd`` container saved on its own, or bare
``.sch`` / ``.brd`` XML.  Without a section flag the report is a summary -- how
many parts of which value, how many nets, elements, restricts -- and each flag
adds one listing.  Exit 0, or 2 for input this cannot read; there is no exit 5,
because a listing judges nothing.

Everything is reported **as written**: a value is the string in the file, a
design rule keeps its unit, a rotation keeps its ``MR90`` spelling beside the
parsed angle.  Three things are interpreted, each by the one reading this
package already has:

* ``layerSetup`` and ``restrictlayers`` through :mod:`kicad_fusion.ir.eagle_compat`
  (the blind-via bracket form, the two numberings of one copper layer).  A
  restrict whose layers cannot be resolved is listed with the reason under
  ``unresolved``; it is never dropped and never given a face it did not state.
* A part's attributes in the order the native-to-EAGLE projection applies them
  (:func:`kicad_fusion.ir.fusion_native.projection`): device set, device, the
  part's technology, then the part's own.  Attributes with an empty value are
  named separately so a table of fourteen empty fields does not hide the one
  that is set.
* A pad's place on the board: the package position rotated by the element's
  angle and then mirrored in x for a mirrored element.  That is the order
  KiCad's EAGLE importer applies and the one ``emit/fusion_board.py`` inverts
  when it writes ``MR(180 - angle)``; it has not been checked against Fusion's
  own display, so ``board_x``/``board_y`` of a mirrored element are stated with
  that caveat (``mirror_convention`` in the report).  The report carries its own
  test of it: ``wire_ends_on_pad`` counts the routed wire ends of the pad's net
  that land on the computed position, and on a routed board a placement in the
  wrong order shows as a column of zeros on every mirrored element.

Copper layers appear under two numberings in one file -- the layer *table* calls
a bottom layer 304 while ``layerSetup`` calls it 64 -- so ``--stack`` prints both
lists and pairs them by position only when they have the same length.
"""

import argparse
import math
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from .. import readonly
from . import eagle_compat, fusion
from .eagle_compat import EagleCompatError
from .fusion import FusionError

__all__ = ['DesignError', 'load', 'parts', 'nets', 'texts', 'sheets', 'elements',
           'pads', 'pad_nets', 'outline', 'stack', 'rules', 'restricts', 'summary',
           'rotation', 'place', 'layer_names', 'RESTRICT_KINDS', 'OUTLINE_LAYER']

OUTLINE_LAYER = '20'

# Restrict layer -> the kind of keepout it is.  39/40 (component keepout) are not
# here: KiCad's importer makes a courtyard of them, not a rule area.
RESTRICT_KINDS = {eagle_compat.RESTRICT_TOP: 'copper',
                  eagle_compat.RESTRICT_BOTTOM: 'copper',
                  eagle_compat.RESTRICT_VIAS: 'via'}

MIRROR_CONVENTION = ('rotate by the element angle, then mirror in x: the order '
                     "KiCad's EAGLE importer applies; not checked against the "
                     "native tool's display")


class DesignError(ValueError):
    """Raised for a design this cannot list: wrong shape, unknown reference."""


# --- loading ---------------------------------------------------------------

def load(path):
    """Read a design file into its ``<drawing>`` elements.

    Returns ``source`` (path, sha256, bytes, container, members) and
    ``schematic`` / ``board``: the ``<drawing>`` of each document, or ``None``
    when the file does not hold that document.
    """
    try:
        documents = fusion.read_documents(path)
        drawings = {}
        for kind in ('schematic', 'board'):
            payload = documents[kind]
            drawings[kind] = None if payload is None else fusion.parse_eagle(
                payload, f'{Path(path).name} ({kind})').find('drawing')
    except FusionError as error:
        raise DesignError(str(error)) from None
    source = {key: documents[key] for key in ('path', 'sha256', 'bytes', 'container',
                                              'members')}
    return {'source': source, **drawings}


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _library(owner, name, urn):
    """The one ``<library>`` under ``owner`` a part or element names, or ``None``.

    A design may carry two libraries of one name under different urns, so the urn
    decides when the reference gives one -- the rule the managed-library writer
    uses.  More than one match is no match: a guess here would attach the wrong
    package's pads to a part.
    """
    found = [lib for lib in owner.findall('libraries/library')
             if lib.get('name') == name and (urn is None or lib.get('urn') == urn)]
    return found[0] if len(found) == 1 else None


def _named(parent, path, name):
    if parent is None:
        return None
    for node in parent.findall(path):
        if node.get('name', '') == (name or ''):
            return node
    return None


# --- schematic --------------------------------------------------------------

def _schematic(drawing):
    schematic = None if drawing is None else drawing.find('schematic')
    if schematic is None:
        raise DesignError('the file holds no schematic document')
    return schematic


def _device(schematic, part):
    library = _library(schematic, part.get('library'), part.get('library_urn'))
    deviceset = _named(library, 'devicesets/deviceset', part.get('deviceset'))
    device = _named(deviceset, 'devices/device', part.get('device', ''))
    return deviceset, device


def _attributes(deviceset, device, part):
    """A part's effective attributes: ``{name: value}``, later sources winning."""
    merged = {}
    technology = part.get('technology', '')
    sources = []
    for node in (deviceset, device):
        if node is not None:
            sources.extend(node.findall('att_values/att_value'))
    if device is not None:
        chosen = _named(device, 'att_sets/att_set', technology)
        if chosen is not None:
            sources.extend(chosen.findall('att_value'))
        chosen = _named(device, 'technologies/technology', technology)
        if chosen is not None:
            sources.extend(chosen.findall('attribute'))
    sources.extend(part.findall('attribute'))
    for node in sources:
        if node.get('name') is not None:
            merged[node.get('name')] = node.get('value', '')
    return merged


def parts(drawing):
    """Every part of the schematic, in file order."""
    schematic = _schematic(drawing)
    rows = []
    for part in schematic.findall('parts/part'):
        deviceset, device = _device(schematic, part)
        attributes = _attributes(deviceset, device, part)
        rows.append({
            'name': part.get('name'),
            'library': part.get('library'),
            'deviceset': part.get('deviceset'),
            'device': part.get('device', ''),
            'technology': part.get('technology', ''),
            'value': part.get('value'),
            'package': None if device is None else device.get('package'),
            'library_resolved': device is not None,
            'attributes': {k: v for k, v in attributes.items() if v != ''},
            'attributes_empty': sorted(k for k, v in attributes.items() if v == ''),
        })
    return rows


def _sheets(schematic):
    """``(module name or '', sheet number, sheet)`` for every sheet, modules included."""
    for number, sheet in enumerate(schematic.findall('sheets/sheet'), 1):
        yield '', number, sheet
    for module in schematic.findall('modules/module'):
        for number, sheet in enumerate(module.findall('sheets/sheet'), 1):
            yield module.get('name', ''), number, sheet


def _pin_pads(schematic):
    """``{(part, gate, pin): pad}`` from each part's device ``<connect>`` table."""
    table = {}
    for part in schematic.findall('parts/part'):
        _, device = _device(schematic, part)
        if device is None:
            continue
        for connect in device.findall('connects/connect'):
            table[(part.get('name'), connect.get('gate'), connect.get('pin'))] = \
                connect.get('pad')
    return table


def nets(drawing):
    """Every net with its pin references, a net on several sheets merged by name.

    Merged per module: a net named alike in two modules is two nets.  ``pad`` is
    the pin's pad through the device's connect table, ``None`` when the library
    in the file does not resolve it.
    """
    schematic = _schematic(drawing)
    pin_pads = _pin_pads(schematic)
    merged = {}
    for module, number, sheet in _sheets(schematic):
        for net in sheet.findall('nets/net'):
            row = merged.setdefault((module, net.get('name')), {
                'name': net.get('name'), 'module': module, 'class': net.get('class'),
                'sheets': [], 'segments': 0, 'pins': []})
            if number not in row['sheets']:
                row['sheets'].append(number)
            for segment in net.findall('segment'):
                row['segments'] += 1
                for ref in segment.findall('pinref'):
                    identity = (ref.get('part'), ref.get('gate'), ref.get('pin'))
                    row['pins'].append({
                        'part': identity[0], 'gate': identity[1], 'pin': identity[2],
                        'pad': pin_pads.get(identity) if not module else None,
                        'sheet': number})
    return list(merged.values())


def _text_row(where, node):
    return {'where': where, 'layer': node.get('layer'), 'x': _number(node.get('x')),
            'y': _number(node.get('y')), 'size': _number(node.get('size')),
            'rot': node.get('rot', 'R0'), 'text': node.text or ''}


def texts(design):
    """Free text: every ``<plain><text>`` of each sheet and of the board."""
    rows = []
    if design.get('schematic') is not None:
        for module, number, sheet in _sheets(_schematic(design['schematic'])):
            where = ('module %s sheet %d' % (module, number)) if module \
                else 'sheet %d' % number
            rows.extend(_text_row(where, node) for node in sheet.findall('plain/text'))
    if design.get('board') is not None:
        rows.extend(_text_row('board', node)
                    for node in _board(design['board']).findall('plain/text'))
    return rows


def sheets(drawing):
    """One row per sheet: what is placed on it."""
    rows = []
    for module, number, sheet in _sheets(_schematic(drawing)):
        instances = sheet.findall('instances/instance')
        description = sheet.find('description')
        rows.append({
            'module': module, 'sheet': number, 'name': sheet.get('name', ''),
            'description': '' if description is None else (description.text or ''),
            'instances': len(instances),
            'parts': len({i.get('part') for i in instances}),
            'nets': len(sheet.findall('nets/net')),
            'texts': len(sheet.findall('plain/text')),
        })
    return rows


# --- board ------------------------------------------------------------------

def _board(drawing):
    board = None if drawing is None else drawing.find('board')
    if board is None:
        raise DesignError('the file holds no board document')
    return board


def rotation(text):
    """``(degrees, mirrored)`` of a ``rot`` attribute such as ``MR90`` or ``SR180``.

    ``None`` for the angle when the value is not one this understands; the caller
    reports the raw string either way.
    """
    text = text or 'R0'
    flags, _, angle = text.partition('R')
    if set(flags) - set('SM') or _number(angle) is None:
        return None, 'M' in flags
    return float(angle), 'M' in flags


def place(element, x, y):
    """A package-frame point in board coordinates, for one ``<element>``.

    Rotate by the element's angle, mirror in x when the element is mirrored,
    then move to the element's origin (see the module docstring for where that
    order comes from).  Raises :class:`DesignError` for a rotation it cannot
    read: a position computed from a guessed angle is worse than none.
    """
    angle, mirrored = rotation(element.get('rot'))
    origin = (_number(element.get('x')), _number(element.get('y')))
    if angle is None or None in origin:
        raise DesignError('element %s has position/rotation %r %r %r this cannot read'
                          % (element.get('name'), element.get('x'), element.get('y'),
                             element.get('rot')))
    radians = math.radians(angle)
    rx = x * math.cos(radians) - y * math.sin(radians)
    ry = x * math.sin(radians) + y * math.cos(radians)
    if mirrored:
        rx = -rx
    return round(origin[0] + rx, 9), round(origin[1] + ry, 9)


def elements(drawing):
    """Every placed element of the board, in file order."""
    rows = []
    for element in _board(drawing).findall('elements/element'):
        angle, mirrored = rotation(element.get('rot'))
        attributes = {a.get('name'): a.get('value') for a in
                      element.findall('attribute') if a.get('value') is not None}
        rows.append({
            'name': element.get('name'), 'library': element.get('library'),
            'package': element.get('package'), 'value': element.get('value'),
            'x': _number(element.get('x')), 'y': _number(element.get('y')),
            'rot': element.get('rot', 'R0'), 'rotation_deg': angle,
            'mirrored': mirrored,
            'populate': element.get('populate', 'yes'),
            'attributes': {k: v for k, v in attributes.items() if v != ''},
            'attributes_empty': sorted(k for k, v in attributes.items() if v == ''),
        })
    return rows


def _package(board, element):
    library = _library(board, element.get('library'), element.get('library_urn'))
    return _named(library, 'packages/package', element.get('package'))


def pad_nets(drawing):
    """``{(element, pad): signal name}`` from the board's contact references."""
    table = {}
    for signal in _board(drawing).findall('signals/signal'):
        for contact in signal.findall('contactref'):
            table[(contact.get('element'), contact.get('pad'))] = signal.get('name')
    return table


def pads(drawing, references):
    """The pad table of each named element: package frame, board frame, net.

    ``{reference: {'package', 'pads': [...]}}``.  A reference the board does not
    place, or whose package the file's libraries do not hold exactly once, is a
    :class:`DesignError` -- an empty table would read as "no pads".
    """
    board = _board(drawing)
    by_name = {}
    for element in board.findall('elements/element'):
        by_name.setdefault(element.get('name'), []).append(element)
    connected = pad_nets(drawing)
    ends = {}
    for signal in board.findall('signals/signal'):
        for wire in signal.findall('wire'):
            for x, y in (('x1', 'y1'), ('x2', 'y2')):
                point = (_number(wire.get(x)), _number(wire.get(y)))
                if None not in point:
                    ends.setdefault(signal.get('name'), []).append(point)
    out = {}
    for reference in references:
        found = by_name.get(reference, [])
        if len(found) != 1:
            raise DesignError('expected exactly one element %r on the board, found %d'
                              % (reference, len(found)))
        element = found[0]
        package = _package(board, element)
        if package is None:
            raise DesignError('package %r of element %r is not in exactly one library '
                              'of the file' % (element.get('package'), reference))
        _, mirrored = rotation(element.get('rot'))
        rows = []
        for node in package:
            if node.tag not in ('pad', 'smd'):
                continue
            x, y = _number(node.get('x')), _number(node.get('y'))
            board_x, board_y = place(element, x, y) if None not in (x, y) else (None, None)
            row = {'name': node.get('name'), 'kind': node.tag, 'x': x, 'y': y,
                   'board_x': board_x, 'board_y': board_y,
                   'rot': node.get('rot', 'R0'),
                   'net': connected.get((reference, node.get('name')))}
            if node.tag == 'smd':
                row.update(dx=_number(node.get('dx')), dy=_number(node.get('dy')),
                           layer=node.get('layer'),
                           roundness=_number(node.get('roundness')))
            else:
                row.update(drill=_number(node.get('drill')),
                           diameter=_number(node.get('diameter')),
                           shape=node.get('shape', 'round'), layer='all')
            # The instrument's own check of the placement above: a routed net's
            # wires end on its pads.  A pad of a routed net that no wire end of
            # that net comes near is either really unrouted or placed wrongly.
            reach = max(row.get('dx') or 0.0, row.get('dy') or 0.0,
                        row.get('diameter') or 0.0, row.get('drill') or 0.0) / 2
            row['wire_ends_on_pad'] = None if row['net'] is None or board_x is None \
                else sum(1 for px, py in ends.get(row['net'], [])
                         if math.hypot(px - board_x, py - board_y) <= reach)
            rows.append(row)
        out[reference] = {'package': element.get('package'),
                          'library': element.get('library'),
                          'x': _number(element.get('x')), 'y': _number(element.get('y')),
                          'rot': element.get('rot', 'R0'), 'mirrored': mirrored,
                          'pads': rows}
    return out


def _arc_extremes(x1, y1, x2, y2, curve):
    """Points an arc reaches beyond its two ends: where it crosses an axis direction."""
    half = math.radians(curve) / 2
    if abs(math.tan(half)) < 1e-12:
        return []
    dx, dy = x2 - x1, y2 - y1
    cx = (x1 + x2) / 2 - dy / (2 * math.tan(half))
    cy = (y1 + y2) / 2 + dx / (2 * math.tan(half))
    radius = math.hypot(x1 - cx, y1 - cy)
    start = math.degrees(math.atan2(y1 - cy, x1 - cx))
    points = []
    for quarter in range(4):
        angle = quarter * 90.0
        travelled = (angle - start) if curve > 0 else (start - angle)
        travelled %= 360.0
        if 0 < travelled < abs(curve):
            points.append((cx + radius * math.cos(math.radians(angle)),
                           cy + radius * math.sin(math.radians(angle))))
    return points


def _extent(shape, rotated_rectangle=None):
    """Points bounding one drawn shape in its own frame, or ``[]`` when unreadable."""
    get = lambda name: _number(shape.get(name))     # noqa: E731 -- local shorthand
    if shape.tag == 'wire':
        ends = [get('x1'), get('y1'), get('x2'), get('y2')]
        if None in ends:
            return []
        points = [(ends[0], ends[1]), (ends[2], ends[3])]
        curve = get('curve')
        if curve:
            points.extend(_arc_extremes(*ends, curve))
        return points
    if shape.tag == 'circle':
        x, y, radius = get('x'), get('y'), get('radius')
        if None in (x, y, radius):
            return []
        reach = radius + (get('width') or 0.0) / 2
        return [(x - reach, y - reach), (x + reach, y + reach)]
    if shape.tag == 'rectangle':
        try:
            polygon = eagle_compat._polygon_from_rectangle(shape, 'rectangle')
        except EagleCompatError:
            return []
        return [(float(v.get('x')), float(v.get('y'))) for v in polygon.findall('vertex')]
    if shape.tag in ('polygon', 'polygonshape'):
        path = 'vertex' if shape.tag == 'polygon' else 'polygonoutlineobjects/vertex'
        nodes = shape.findall(path)
        points = [(_number(v.get('x')), _number(v.get('y'))) for v in nodes]
        if not points or any(None in p for p in points):
            return []
        for index, node in enumerate(nodes):
            curve = _number(node.get('curve'))
            if curve:
                following = points[(index + 1) % len(points)]
                points.extend(_arc_extremes(*points[index], *following, curve))
        return points
    return []


def _box(points):
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return [round(min(xs), 6), round(min(ys), 6), round(max(xs), 6), round(max(ys), 6)]


def outline(drawing):
    """The bounding box of everything drawn on the outline layer at board level.

    Arcs are followed, not cut at their ends.  Holes and slots drawn on the same
    layer are inside the box by construction; ``shapes`` says what was counted so
    a box made of one stray circle is recognisable as such.
    """
    drawn = [node for node in _board(drawing).findall('plain/*')
             if node.get('layer') == OUTLINE_LAYER]
    points = [point for node in drawn for point in _extent(node)]
    box = _box(points)
    return {'layer': OUTLINE_LAYER,
            'shapes': dict(sorted(Counter(node.tag for node in drawn).items())),
            'curved_wires': sum(1 for node in drawn
                                if node.tag == 'wire' and _number(node.get('curve'))),
            'box_mm': box,
            'width_mm': None if box is None else round(box[2] - box[0], 6),
            'height_mm': None if box is None else round(box[3] - box[1], 6)}


def rules(drawing):
    """The design-rule parameters exactly as written: ``{name: value}`` plus the set's name."""
    node = _board(drawing).find('designrules')
    if node is None:
        return {'name': None, 'params': {}}
    return {'name': node.get('name'), 'version': node.get('version'),
            'params': {p.get('name'): p.get('value') for p in node.findall('param')}}


def layer_names(count):
    """Positional copper names for a stack of ``count`` layers: ``F.Cu, In1.Cu, ..., B.Cu``.

    The names the conversion gives the same positions, so a census of a native
    board and one of its KiCad conversion use one vocabulary.
    """
    if count <= 0:
        return []
    if count == 1:
        return ['F.Cu']
    return ['F.Cu'] + ['In%d.Cu' % index for index in range(1, count - 1)] + ['B.Cu']


def _setup_stack(drawing):
    """``(raw layerSetup, [layer numbers top to bottom], problem)``."""
    raw = rules(drawing)['params'].get('layerSetup')
    if raw is None:
        return None, None, 'the board states no layerSetup'
    try:
        numbers = eagle_compat.copper_stack(raw)
    except EagleCompatError as error:
        return raw, None, str(error)
    if not numbers:
        return raw, None, 'layerSetup %r names no copper layer' % raw
    return raw, numbers, None


def stack(drawing):
    """The copper stack three ways: as ``layerSetup`` states it, as the layer table
    declares it, and as the board's copper uses it.

    ``in_use`` counts routed wires and pours per layer *table* number, vias per
    ``extent`` (written in the ``layerSetup`` numbering) and placed SMD pads per
    face, a mirrored element's pads counted on the other face.
    """
    board = _board(drawing)
    raw, numbers, problem = _setup_stack(drawing)
    table = []
    for layer in drawing.findall('layers/layer'):
        number = eagle_compat._as_int(layer.get('number'))
        if number is None or layer.get('active') != 'yes':
            continue
        if 1 <= number <= eagle_compat.MAX_STANDARD_LAYER \
                or number >= eagle_compat.EXTENDED_COPPER_MIN:
            table.append({'number': number, 'name': layer.get('name')})
    by_position = None
    if numbers and len(numbers) == len(table):
        names = layer_names(len(numbers))
        by_position = [{'position': index + 1, 'setup_number': numbers[index],
                        'table_number': table[index]['number'],
                        'table_name': table[index]['name'], 'copper': names[index]}
                       for index in range(len(numbers))]
    wires, pours, vias = Counter(), Counter(), Counter()
    for signal in board.findall('signals/signal'):
        for node in signal:
            if node.tag == 'wire':
                wires[node.get('layer')] += 1
            elif node.tag in ('polygon', 'polygonshape'):
                pours[node.get('layer')] += 1
            elif node.tag == 'via':
                vias[node.get('extent')] += 1
    faces = Counter()
    for element in board.findall('elements/element'):
        package = _package(board, element)
        if package is None:
            continue
        _, mirrored = rotation(element.get('rot'))
        for smd in package.findall('smd'):
            top = smd.get('layer') == '1'
            faces['top' if top != mirrored else 'bottom'] += 1
    return {
        'layerSetup': raw,
        'setup_stack': numbers,
        'setup_problem': problem,
        'copper_layers': None if not numbers else len(numbers),
        'layer_table_copper': table,
        'by_position': by_position,
        'in_use': {
            'wires_by_table_layer': dict(sorted(wires.items(), key=str)),
            'pours_by_table_layer': dict(sorted(pours.items(), key=str)),
            'vias_by_extent': dict(sorted(vias.items(), key=str)),
            'smd_pads_by_face': dict(sorted(faces.items())),
        },
    }


def _resolve(layer, listed, numbers, problem):
    """Stack positions (0 = top) one restrict binds in its own frame, or the reason not."""
    if numbers is None:
        return None, problem
    if layer == eagle_compat.RESTRICT_VIAS:
        if listed is not None:
            return None, ('restrictlayers="%s" on a via restrict (layer %s) is not '
                          'a spelling this understands' % (listed, layer))
        return list(range(len(numbers))), None
    if listed is None:
        return [0 if layer == eagle_compat.RESTRICT_TOP else len(numbers) - 1], None
    named = [part for part in listed.replace(',', ' ').split() if part]
    if not named or any(eagle_compat._as_int(part) is None for part in named):
        return None, 'restrictlayers="%s" names no copper layer' % listed
    positions = []
    for part in named:
        if int(part) not in numbers:
            return None, ('restrictlayers="%s" names layer %s, which is not in the '
                          'stack %s' % (listed, part, numbers))
        positions.append(numbers.index(int(part)))
    return sorted(set(positions)), None


def restricts(drawing):
    """Every shape on a restrict layer, board level and package level.

    One row per *drawn* shape, in its own frame.  A package's shape is listed
    once with the elements that place that package (``instances``, each with its
    ``mirrored`` flag and the layers the shape binds there); the keepout census
    (:func:`kicad_fusion.verify.keepouts.read_native`) counts it once per
    instance.  ``form`` is the element the shape is drawn as, which decides
    whether an importer keeps it at all (``ir/eagle_compat.py``).
    """
    board = _board(drawing)
    _, numbers, problem = _setup_stack(drawing)
    names = layer_names(len(numbers)) if numbers else []
    placed = {}
    for element in board.findall('elements/element'):
        package = _package(board, element)
        if package is not None:
            placed.setdefault(package, []).append(element)

    def row(shape, owner, package):
        layer = shape.get('layer')
        positions, why = _resolve(layer, shape.get('restrictlayers'), numbers, problem)
        out = {'owner': owner,
               'package': None if package is None else package.get('name'),
               'form': shape.tag, 'layer': layer,
               'restrictlayers': shape.get('restrictlayers'),
               'kind': RESTRICT_KINDS[layer],
               'copper': None if positions is None else [names[p] for p in positions],
               'unresolved': why,
               'box_mm': _box(_extent(shape))}
        if package is not None:
            out['instances'] = []
            for element in placed.get(package, []):
                _, mirrored = rotation(element.get('rot'))
                there = positions
                if positions is not None and mirrored:
                    there = sorted(len(numbers) - 1 - p for p in positions)
                out['instances'].append({
                    'element': element.get('name'), 'mirrored': mirrored,
                    'copper': None if there is None else [names[p] for p in there]})
        return out

    rows = [row(shape, 'board', None) for shape in board.findall('plain/*')
            if shape.get('layer') in RESTRICT_KINDS]
    for library in board.findall('libraries/library'):
        for package in library.findall('packages/package'):
            rows.extend(row(shape, 'package', package) for shape in package
                        if shape.get('layer') in RESTRICT_KINDS)
    return rows


# --- summary and command ----------------------------------------------------

def summary(design):
    """Counts of everything, the default report."""
    out = {}
    if design.get('schematic') is not None:
        listed = parts(design['schematic'])
        values = Counter((row['deviceset'], row['value']) for row in listed)
        out['schematic'] = {
            'sheets': len(sheets(design['schematic'])),
            'parts': len(listed),
            'parts_by_deviceset_and_value': [
                {'deviceset': key[0], 'value': key[1], 'count': count}
                for key, count in sorted(values.items(), key=lambda item: str(item[0]))],
            'nets': len(nets(design['schematic'])),
            'net_names': [row['name'] for row in nets(design['schematic'])],
        }
    if design.get('board') is not None:
        board = design['board']
        placed = elements(board)
        listed = restricts(board)
        out['board'] = {
            'elements': len(placed),
            'elements_mirrored': sum(1 for row in placed if row['mirrored']),
            'elements_by_package': dict(sorted(Counter(
                str(row['package']) for row in placed).items())),
            'signals': len(_board(board).findall('signals/signal')),
            'outline_box_mm': outline(board)['box_mm'],
            'layerSetup': stack(board)['layerSetup'],
            'copper_layers': stack(board)['copper_layers'],
            'restrict_shapes': len(listed),
            'restrict_shapes_unresolved': sum(1 for row in listed if row['unresolved']),
        }
    out['texts'] = len(texts(design))
    return out


SECTIONS = ('parts', 'nets', 'text', 'sheets', 'elements', 'outline', 'stack', 'rules',
            'restricts')


def report(design, sections=(), pad_references=()):
    """The JSON report for the chosen sections; raises :class:`DesignError`."""
    out = {'source': design['source'], 'summary': summary(design)}
    schematic, board = design.get('schematic'), design.get('board')
    if 'parts' in sections:
        out['parts'] = parts(schematic)
    if 'nets' in sections:
        out['nets'] = nets(schematic)
    if 'sheets' in sections:
        out['sheets'] = sheets(schematic)
    if 'text' in sections:
        out['text'] = texts(design)
    if 'elements' in sections:
        out['elements'] = elements(board)
    if pad_references:
        out['mirror_convention'] = MIRROR_CONVENTION
        out['pads'] = pads(board, pad_references)
    if 'outline' in sections:
        out['outline'] = outline(board)
    if 'stack' in sections:
        out['stack'] = stack(board)
    if 'rules' in sections:
        out['rules'] = rules(board)
    if 'restricts' in sections:
        out['restricts'] = restricts(board)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='List what a Fusion/EAGLE design file says. Read-only. Without a '
                    'section flag: a summary. Exit 0, or 2 for input this cannot read.')
    parser.add_argument('design', type=Path,
                        help='.f3z archive, .fsch/.fbrd container, or bare .sch/.brd XML')
    for name in SECTIONS:
        parser.add_argument('--' + name, action='store_true')
    parser.add_argument('--pads', nargs='+', metavar='REF', default=[],
                        help='print the pad table of these board elements')
    parser.add_argument('--all', action='store_true',
                        help='every section the file has a document for')
    parser.add_argument('--out', type=Path,
                        help='write the report here (UTF-8) and not to stdout')
    args = parser.parse_args(argv)
    try:
        design = load(args.design)
        chosen = [name for name in SECTIONS if getattr(args, name)]
        if args.all:
            chosen = [name for name in SECTIONS if name == 'text' or design.get(
                'schematic' if name in ('parts', 'nets', 'sheets') else 'board')
                is not None]
        readonly.emit(report(design, chosen, args.pads), args.out, [args.design])
    except (DesignError, FusionError, EagleCompatError, readonly.ReadOnlyError,
            OSError, ET.ParseError) as error:
        print(f'inspect_design: {error}', file=sys.stderr)
        return readonly.TOOLING
    return readonly.OK


if __name__ == '__main__':
    raise SystemExit(main())
