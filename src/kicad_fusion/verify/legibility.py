"""How much of a finished sheet a person can actually read.

The one property of a drawing that no oracle here can see.  Netlist parity and ERC pass
without complaint on a sheet whose text is a solid smear, because both are about
connectivity and legibility is not a property of connectivity.  Sibling doctrine states
the same rule from the other side: "a clean electrical geometry audit is not a
text/graphic collision check".

So this module is an **estimate, and it says so in its own report**.  Its job is to turn
"that sheet looks crowded" into a number somebody can argue with.  It is not a clause:
nothing here changes an exit code, and a crowded drawing is not a defect in the design
-- it is a drawing nobody can check by eye, which is a different and weaker complaint.

Two things are separated deliberately.

**Where the text is, is read, not estimated.**  The boxes come off the *emitted sheet*
rather than off the model that produced it, so they cannot drift from what KiCad is
handed: move a field in the emitter and this moves with it.  Every anchor, justification
and font size below is geometry that was written down.

**How wide the text is, is estimated.**  Measuring glyphs would mean shipping KiCad's
stroke font, so the width is a fixed advance per character, and the value is not ours:

    hardware/tools/schematic_preview.py          w = len(value) * size * 0.70 + 3.2
    hardware/tools/fill_schematic_title_blocks.py
                                                size = available / (len(value) * 0.72)

Two independent call sites in the sibling projects, 0.70 and 0.72.  The larger is taken
here, because a width that is too small under-reports collisions and the failure this
exists to catch is the silent one.  Real glyphs vary by roughly a fifth either way about
a fixed advance, so a count from this module is good to a few per cent on a crowd of
similar strings -- all the ones here are upper case, digits and underscores -- and a
single box's edges should not be quoted to better than that.
"""

import collections

from ..emit.kicad_sch import FONT_SIZE
from ..ir.sexpr import Node, child, children, parse
from ..synth.quantize import direction_transform

__all__ = ['ADVANCE', 'KINDS', 'extent', 'text_boxes', 'crowding', 'measure', 'summarize']

# Width per character, as a fraction of the font size.  See the module docstring: this
# is the sibling projects' figure, not a measurement of ours.
ADVANCE = 0.72

# What a sheet draws that a reader has to read.  A footprint, a datasheet and a
# description are drawn hidden and are skipped; these are the three that are visible.
KINDS = ('label', 'reference', 'value')


def extent(text, size=FONT_SIZE):
    """How wide ``text`` is on the sheet, in millimetres.  An estimate."""
    return len(str(text)) * float(size) * ADVANCE


def _anchor(width, height, x, y, justify, angle=0):
    """The rectangle a string occupies, from its anchor, justification and rotation.

    KiCad anchors text at a point and grows it in the direction the justification names,
    so the default -- no ``(justify ...)`` node at all -- is centred on both axes.  A
    label is written ``left bottom``: from its point, along its reading direction and
    above it.  Above is +y in the text's own frame regardless of rotation, which is why
    the corners are turned with the same convention the rest of the package uses for a
    rotated symbol rather than with a second one written here.
    """
    words = [str(word) for word in justify]
    left0 = 0.0 if 'left' in words else (-width if 'right' in words else -width / 2.0)
    low0 = 0.0 if 'bottom' in words else (-height if 'top' in words else -height / 2.0)
    corners = []
    for lx in (left0, left0 + width):
        for ly in (low0, low0 + height):
            dx, dy = direction_transform(angle, None, lx, ly)
            corners.append((x + dx, y + dy))
    xs = [point[0] for point in corners]
    ys = [point[1] for point in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def _size(node, default=FONT_SIZE):
    effects = child(node, 'effects')
    font = child(effects, 'font') if effects is not None else None
    size = child(font, 'size') if font is not None else None
    if size is None or len(size) < 2:
        return float(default)
    try:
        return float(size[1])
    except (TypeError, ValueError):
        return float(default)


def _justify(node):
    effects = child(node, 'effects')
    justify = child(effects, 'justify') if effects is not None else None
    return [str(word) for word in justify[1:]] if justify is not None else []


def _hidden(node):
    effects = child(node, 'effects')
    return effects is not None and child(effects, 'hide') is not None


def _angle(at):
    try:
        return float(at[3]) if len(at) > 3 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _string(node, index, default=''):
    return str(node[index]) if len(node) > index and not isinstance(node[index], Node) \
        else default


def text_boxes(text):
    """Every string the sheet draws, as ``(kind, string, (x0, y0, x1, y1))`` in mm.

    Read off the sheet, so this cannot disagree with what was written.  Only the drawn
    instance symbols are walked: the same properties appear inside ``lib_symbols`` as
    definitions, and a definition is not text on the page.
    """
    found = []
    for node in parse(text):
        if not isinstance(node, Node):
            continue
        if node.tag == 'label':
            name = _string(node, 1)
            at = child(node, 'at')
            if at is None:
                continue
            size = _size(node)
            x, y = float(at[1]), float(at[2])
            box = _anchor(extent(name, size), size, x, y, _justify(node), _angle(at))
            found.append(('label', name, box))
        elif node.tag == 'symbol':
            for prop in children(node, 'property'):
                if _hidden(prop):
                    continue
                kind, value = _string(prop, 1).lower(), _string(prop, 2)
                if kind not in KINDS:
                    continue
                at = child(prop, 'at')
                if at is None:
                    continue
                size = _size(prop)
                x, y = float(at[1]), float(at[2])
                box = _anchor(extent(value, size), size, x, y, _justify(prop), _angle(at))
                found.append((kind, value, box))
    return found


def _overlap(a, b):
    """Whether two rectangles share area.  Touching edges do not."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def crowding(boxes):
    """How many strings sit on top of another, and how deep the worst pile is.

    ``overlapping`` counts strings, not collisions: one land's name lying across three
    of its neighbours is one string a reader cannot read, and counting the three
    collisions instead would triple the apparent damage.  ``worst`` is the largest
    number of other strings any one string lies across.
    """
    count = [0] * len(boxes)
    for index, box in enumerate(boxes):
        for other in range(index + 1, len(boxes)):
            if _overlap(box[2], boxes[other][2]):
                count[index] += 1
                count[other] += 1
    depth = collections.Counter(count)
    piled = sorted((index for index, hits in enumerate(count) if hits),
                   key=lambda index: (-count[index], boxes[index][1]))
    return {
        'drawn': len(boxes),
        'overlapping': sum(1 for hits in count if hits),
        'collisions': sum(count) // 2,
        'worst': max(count) if count else 0,
        'by_depth': {str(key): depth[key] for key in sorted(depth)},
        'sample': [{'kind': boxes[index][0], 'text': boxes[index][1],
                    'overlaps': count[index]} for index in piled[:5]],
    }


def measure(text, kinds=KINDS):
    """The legibility report for a rendered sheet, as a plain dict."""
    boxes = [box for box in text_boxes(text) if box[0] in kinds]
    report = crowding(boxes)
    report['kinds'] = list(kinds)
    report['advance'] = ADVANCE
    return report


def summarize(report):
    """One line, for a progress log.  Says what it is: an estimate."""
    if not report['drawn']:
        return 'legible    nothing drawn'
    return (f'legible    {report["overlapping"]} of {report["drawn"]} string(s) overlap '
            f'another (worst {report["worst"]} deep), estimated')
