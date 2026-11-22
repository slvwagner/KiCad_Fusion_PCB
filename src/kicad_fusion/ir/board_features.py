"""Footprint graphics and hole-like features of a board file, in board millimetres.

Two things a board carries outside its pads, tracks and zones, and which every
reader that only walks pads misses:

- **graphics on copper, mask and outline layers** -- a fiducial drawn as a
  copper circle with a mask circle around it has no pad at all, and a mounting
  hole drawn as a circle on the outline layer has no drill;
- **holes of four different kinds** -- a plated drill, a non-plated drill, a
  via, and a circular cut-out in the board outline.  Only the first three
  appear in a drill file.  The fourth is routed with the outline, and a reader
  that lists drills never sees it.

This module reads both, and nothing else: no judgement, no tolerance.  The 2D
board view (``review/boarddata.py``), the holes check (``verify/holes.py``)
and the fiducial check (``verify/fiducials.py``) all read the same rows, so
what is drawn is what is checked.

Geometry law.  A footprint's graphics are stored in the footprint's own frame;
the board point is the footprint position plus the local point turned by the
footprint angle under the engine's rotation (``x' = x cos + y sin``,
``y' = -x sin + y cos`` on the y-down board -- the law ``review/boarddata.py``
measured against the engine and documents at ``_rot_pt``).  A bottom-side
footprint is stored already mirrored, with its graphics on the bottom layers,
so the same law holds for both sides.

A circle is stored as a centre and a point on its centre line.  With a stroke
of width ``w`` and a centre-line radius ``r`` the drawn disc reaches ``r + w/2``
when filled, and the ring spans ``r - w/2 .. r + w/2`` when not.  On the outline
layer the stroke does not count: the board edge is the centre line.
"""

import math

from .sexpr import child, children

__all__ = ['GRAPHIC_KINDS', 'rotate', 'footprints', 'graphics', 'board_graphics',
           'disc_diameter', 'extent', 'holes', 'side_of', 'OUTLINE_LAYER']

GRAPHIC_KINDS = ('circle', 'line', 'arc', 'rect', 'poly')
OUTLINE_LAYER = 'Edge.Cuts'


def _num(node, index, default=0.0):
    try:
        return float(node[index])
    except (IndexError, TypeError, ValueError):
        return default


def _xy(node):
    return (0.0, 0.0) if node is None else (_num(node, 1), _num(node, 2))


def rotate(point, degrees):
    """The engine's rotation of a file-frame point (see the module docstring)."""
    angle = math.radians(degrees)
    return (point[0] * math.cos(angle) + point[1] * math.sin(angle),
            -point[0] * math.sin(angle) + point[1] * math.cos(angle))


def _place(x, y, rotation, point):
    turned = rotate(point, rotation)
    return (x + turned[0], y + turned[1])


def side_of(layer):
    """``'top'`` / ``'bottom'`` for a front or back layer name, else ``None``."""
    text = str(layer or '')
    return 'top' if text.startswith('F.') else 'bottom' if text.startswith('B.') else None


def _property(node, name):
    for prop in children(node, 'property'):
        if len(prop) > 2 and str(prop[1]).lower() == name.lower():
            return str(prop[2])
    return ''


def footprints(root):
    """One row per footprint: identity, side, position, attributes and the node."""
    rows = []
    for node in children(root, 'footprint'):
        at = child(node, 'at')
        layer = child(node, 'layer')
        attr = child(node, 'attr')
        attributes = [str(item) for item in attr[1:] if isinstance(item, str)] \
            if attr is not None else []
        if attr is not None and child(attr, 'dnp') is not None \
                and str(child(attr, 'dnp')[1]) != 'no' and 'dnp' not in attributes:
            attributes.append('dnp')
        rows.append({'reference': _property(node, 'Reference') or '?',
                     'value': _property(node, 'Value'),
                     'footprint': str(node[1]) if len(node) > 1 else '',
                     'side': side_of(layer[1] if layer is not None else 'F.Cu') or 'top',
                     'x': _num(at, 1), 'y': _num(at, 2), 'rotation': _num(at, 3),
                     'attributes': attributes, 'node': node})
    return rows


def _layers_of(node):
    """Every layer a graphic is on: ``(layer "X")`` or ``(layers "X" "Y")``."""
    single = child(node, 'layer')
    if single is not None:
        return [str(single[1])]
    several = child(node, 'layers')
    return [str(item) for item in several[1:]] if several is not None else []


def _filled(node):
    fill = child(node, 'fill')
    return fill is not None and len(fill) > 1 and str(fill[1]) not in ('no', 'none')


def _width(node):
    stroke = child(node, 'stroke')
    width = child(stroke, 'width') if stroke is not None else child(node, 'width')
    return _num(width, 1) if width is not None else 0.0


def _graphic_rows(node, prefix, x, y, rotation):
    rows = []
    for kind in GRAPHIC_KINDS:
        for item in children(node, prefix + kind):
            row = {'kind': kind, 'layers': _layers_of(item), 'width': _width(item),
                   'fill': _filled(item)}
            if kind == 'circle':
                centre, end = _xy(child(item, 'center')), _xy(child(item, 'end'))
                row['center'] = _place(x, y, rotation, centre)
                row['radius'] = math.hypot(end[0] - centre[0], end[1] - centre[1])
            elif kind == 'line':
                row['points'] = [_place(x, y, rotation, _xy(child(item, name)))
                                 for name in ('start', 'end')]
            elif kind == 'arc':
                row['points'] = [_place(x, y, rotation, _xy(child(item, name)))
                                 for name in ('start', 'mid', 'end')
                                 if child(item, name) is not None]
            elif kind == 'rect':
                (x1, y1), (x2, y2) = _xy(child(item, 'start')), _xy(child(item, 'end'))
                row['points'] = [_place(x, y, rotation, corner)
                                 for corner in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))]
            else:
                row['points'] = [_place(x, y, rotation, _xy(point))
                                 for point in children(child(item, 'pts') or [], 'xy')]
                if len(row['points']) < 3:
                    continue
            rows.append(row)
    return rows


def graphics(footprint):
    """The drawn graphics of one footprint row (:func:`footprints`), board frame."""
    return _graphic_rows(footprint['node'], 'fp_', footprint['x'], footprint['y'],
                         footprint['rotation'])


def board_graphics(root):
    """The graphics drawn on the board itself, outside every footprint."""
    return _graphic_rows(root, 'gr_', 0.0, 0.0, 0.0)


def disc_diameter(graphic):
    """Outer diameter a circle graphic covers: centre line plus half a stroke each way."""
    return 2.0 * graphic['radius'] + graphic['width']


def extent(graphic):
    """``(x0, y0, x1, y1)`` a graphic covers, its stroke included."""
    half = graphic['width'] / 2.0
    if graphic['kind'] == 'circle':
        cx, cy = graphic['center']
        reach = graphic['radius'] + half
        return (cx - reach, cy - reach, cx + reach, cy + reach)
    xs = [p[0] for p in graphic['points']]
    ys = [p[1] for p in graphic['points']]
    return (min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half)


def _owner(footprint):
    return {'reference': footprint['reference'], 'footprint': footprint['footprint'],
            'value': footprint['value'], 'side': footprint['side']}


def _outline_points(root, rows):
    """Every point of the outline layer, board frame, for the enclosure question."""
    points = []
    sources = [(None, graphic) for graphic in board_graphics(root)]
    sources += [(row, graphic) for row in rows for graphic in graphics(row)]
    for _owner_row, graphic in sources:
        if OUTLINE_LAYER not in graphic['layers']:
            continue
        if graphic['kind'] == 'circle':
            cx, cy = graphic['center']
            r = graphic['radius']
            points.append((graphic, [(cx - r, cy), (cx + r, cy), (cx, cy - r), (cx, cy + r)]))
        else:
            points.append((graphic, list(graphic['points'])))
    return points


def holes(root):
    """Every hole-like feature of the board, each with its kind.

    ``plated_drill`` / ``non_plated_drill``: a pad with a drill.  ``via``: a
    via.  ``outline_cutout``: a circle on the outline layer that is not the
    outline itself -- inside a footprint, or on the board with other outline
    geometry reaching outside it.  A round or oval drill carries
    ``diameter_mm`` (and ``slot_mm`` when oval); a cut-out carries the diameter
    of its centre line.  ``in_drill_file`` says what a drill file will hold.
    """
    rows = footprints(root)
    features = []
    for row in rows:
        for pad in children(row['node'], 'pad'):
            drill = child(pad, 'drill')
            if drill is None:
                continue
            at = child(pad, 'at')
            centre = _place(row['x'], row['y'], row['rotation'], (_num(at, 1), _num(at, 2)))
            kind_token = str(pad[2]) if len(pad) > 2 else ''
            plated = kind_token != 'np_thru_hole'
            feature = {'kind': 'plated_drill' if plated else 'non_plated_drill',
                       'at_mm': [centre[0], centre[1]], 'owner': _owner(row),
                       'pad': str(pad[1]) if len(pad) > 1 else '',
                       'layers': [str(x) for x in (child(pad, 'layers') or [None])[1:]],
                       'in_drill_file': True}
            if len(drill) > 1 and str(drill[1]) == 'oval':
                width = _num(drill, 2)
                height = _num(drill, 3) or width
                feature.update(diameter_mm=min(width, height), slot_mm=[width, height])
            else:
                feature['diameter_mm'] = _num(drill, 1)
            if feature['diameter_mm'] > 0:
                features.append(feature)
    for via in children(root, 'via'):
        drill = _num(child(via, 'drill'), 1) if child(via, 'drill') is not None else 0.0
        centre = _xy(child(via, 'at'))
        kinds = [str(item) for item in via[1:] if isinstance(item, str)]
        features.append({'kind': 'via', 'at_mm': [centre[0], centre[1]], 'owner': None,
                         'pad': None, 'diameter_mm': drill,
                         'via_type': kinds[0] if kinds else 'through',
                         'pad_diameter_mm': _num(child(via, 'size'), 1)
                         if child(via, 'size') is not None else None,
                         'layers': [str(x) for x in (child(via, 'layers') or [None])[1:]],
                         'in_drill_file': True})
    outline = _outline_points(root, rows)
    for row in rows:
        for graphic in graphics(row):
            if graphic['kind'] == 'circle' and OUTLINE_LAYER in graphic['layers']:
                features.append(_cutout(graphic, _owner(row)))
    for graphic in board_graphics(root):
        if graphic['kind'] != 'circle' or OUTLINE_LAYER not in graphic['layers']:
            continue
        cx, cy = graphic['center']
        # A circle on the board is a cut-out when other outline geometry reaches
        # outside it; alone, or enclosing everything else, it is the outline.
        outside = any(math.hypot(px - cx, py - cy) > graphic['radius'] + 1e-6
                      for other, points in outline if other is not graphic
                      for px, py in points)
        if outside:
            features.append(_cutout(graphic, None))
    return features


def _cutout(graphic, owner):
    return {'kind': 'outline_cutout', 'at_mm': [graphic['center'][0], graphic['center'][1]],
            'owner': owner, 'pad': None, 'diameter_mm': 2.0 * graphic['radius'],
            'layers': [OUTLINE_LAYER], 'in_drill_file': False}
