"""Invented boards for the hole, fiducial and board-graphics tests.

Every board is a 40 x 20 mm rectangle with whatever footprints a test asks
for.  Nothing here comes from a real design: names, positions and sizes are
made up so that each test states its own numbers.
"""

LAYERS = ('(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user) (7 "B.SilkS" user) '
          '(1 "F.Mask" user) (3 "B.Mask" user) (13 "F.Paste" user) (15 "B.Paste" user) '
          '(25 "Edge.Cuts" user) (31 "F.CrtYd" user) (29 "B.CrtYd" user) '
          '(35 "F.Fab" user) (33 "B.Fab" user))')

OUTLINE = ''.join('(gr_line (start %s %s) (end %s %s) (stroke (width 0.05) (type solid)) '
                  '(layer "Edge.Cuts"))' % (x1, y1, x2, y2)
                  for x1, y1, x2, y2 in ((0, 0, 40, 0), (40, 0, 40, 20), (40, 20, 0, 20),
                                         (0, 20, 0, 0)))


def _front(side):
    return 'F' if side == 'top' else 'B'


def _circle(layer, diameter, fill=True):
    """A circle drawn the way an imported dot is: a stroke as wide as its centre line."""
    if fill:
        return ('(fp_circle (center 0 0) (end %g 0) (stroke (width %g) (type solid)) (fill yes) '
                '(layer "%s"))' % (diameter / 4, diameter / 2, layer))
    return ('(fp_circle (center 0 0) (end %g 0) (stroke (width 0.01) (type solid)) (fill no) '
            '(layer "%s"))' % (diameter / 2, layer))


def _footprint(name, reference, value, x, y, side, body, rotation=0, attr=''):
    return ('(footprint "%s" (layer "%s.Cu") (at %g %g %g) %s'
            '(property "Reference" "%s" (at 0 0 0) (layer "%s.SilkS")) '
            '(property "Value" "%s" (at 0 0 0) (layer "%s.Fab")) %s)'
            % (name, _front(side), x, y, rotation, attr, reference, _front(side), value,
               _front(side), body))


def fiducial_graphic(reference, x, y, side='top', copper=1.0, mask=2.0, name='MARK_DOT',
                     value='MARK', paste=False):
    """A fiducial without a pad: a filled copper circle inside a mask circle."""
    front = _front(side)
    body = _circle(front + '.Cu', copper)
    if mask:
        body += _circle(front + '.Mask', mask)
    if paste:
        body += _circle(front + '.Paste', copper)
    return _footprint(name, reference, value, x, y, side, body)


def fiducial_pad(reference, x, y, side='top', copper=1.0, margin=0.5, name='Fiducial_1mm',
                 paste=False):
    """A fiducial as a single round surface pad of a footprint named as one."""
    front = _front(side)
    layers = '"%s.Cu" "%s.Mask"' % (front, front) + (' "%s.Paste"' % front if paste else '')
    body = ('(pad "1" smd circle (at 0 0) (size %g %g) (layers %s) (solder_mask_margin %g))'
            % (copper, copper, layers, margin))
    return _footprint(name, reference, 'Fiducial', x, y, side, body)


def part(reference, x, y, side='top', name='CHIP_2PAD', attr='', courtyard=True, rotation=0):
    """A two-pad surface part, 2.4 x 1.2 mm with a 3 x 1.8 mm courtyard."""
    front = _front(side)
    body = ''.join('(pad "%d" smd rect (at %g 0 %g) (size 0.8 1.2) (layers "%s.Cu" "%s.Paste" '
                   '"%s.Mask"))' % (n, dx, rotation, front, front, front)
                   for n, dx in ((1, -0.8), (2, 0.8)))
    if courtyard:
        body += ('(fp_rect (start -1.5 -0.9) (end 1.5 0.9) (stroke (width 0.05) (type solid)) '
                 '(fill no) (layer "%s.CrtYd"))' % front)
    return _footprint(name, reference, 'X', x, y, side, body, rotation=rotation,
                      attr='(attr %s) ' % attr if attr else '')


def through_part(reference, x, y, drill=0.9, name='PIN_HEADER'):
    """A through-hole part: two plated drills, no surface pad."""
    body = ''.join('(pad "%d" thru_hole circle (at %g 0) (size 1.7 1.7) (drill %g) '
                   '(layers "*.Cu" "*.Mask"))' % (n, dx, drill) for n, dx in ((1, -1.27), (2, 1.27)))
    return _footprint(name, reference, 'X', x, y, 'top', body)


def cutout_hole(reference, x, y, diameter, name='HOLE', value='HOLE', mask=0.0):
    """A hole made only as a circle on the outline layer: no pad, no drill."""
    body = _circle('Edge.Cuts', diameter, fill=False)
    if mask:
        body += _circle('F.Mask', mask) + _circle('B.Mask', mask)
    return _footprint(name, reference, value, x, y, 'top', body)


def drilled_hole(reference, x, y, diameter, name='HOLE', value='HOLE', plated=False):
    """A hole made as a pad with a drill."""
    kind = 'thru_hole' if plated else 'np_thru_hole'
    body = ('(pad "" %s circle (at 0 0) (size %g %g) (drill %g) (layers "*.Cu" "*.Mask"))'
            % (kind, diameter, diameter, diameter))
    return _footprint(name, reference, value, x, y, 'top', body)


def named_without_hole(reference, x, y, name='MOUNT_HOLE_3MM'):
    """A footprint named as a hole that draws only silkscreen."""
    return _footprint(name, reference, 'HOLE', x, y, 'top', _circle('F.SilkS', 3.0, fill=False))


def via(x, y, size=0.6, drill=0.3):
    return '(via (at %g %g) (size %g) (drill %g) (layers "F.Cu" "B.Cu") (net 0))' % (x, y, size, drill)


def track(x1, y1, x2, y2, layer='F.Cu', width=0.2):
    return ('(segment (start %g %g) (end %g %g) (width %g) (layer "%s") (net 0))'
            % (x1, y1, x2, y2, width, layer))


def board_circle(x, y, diameter):
    """A circle on the outline layer of the board itself."""
    return ('(gr_circle (center %g %g) (end %g %g) (stroke (width 0.05) (type solid)) (fill no) '
            '(layer "Edge.Cuts"))' % (x, y, x + diameter / 2, y))


def board(*items, outline=OUTLINE):
    return ('(kicad_pcb (version 20260206) (generator "test") (general (thickness 1.6)) '
            '(paper "A4") %s (setup (pad_to_mask_clearance 0)) (net 0 "") %s %s)\n'
            % (LAYERS, outline, ' '.join(items)))
