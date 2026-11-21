"""Synthetic boards for the thickness tests: one part on each face, nothing else.

Not a test module.  The boards are written by hand rather than by the
synthesizer so a test can state exactly what the file says about its thickness
-- a general value, a detailed stack, both, or neither -- and nothing here
describes any real board.
"""

STOCK_MODEL = 'Resistor_SMD.3dshapes/R_0805_2012Metric.step'


def _dielectric(name, kind, values):
    body = ' addsublayer '.join(
        '(thickness %s) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02)' % value
        for value in values)
    return '\t\t\t(layer "%s" (type "%s") %s)\n' % (name, kind, body)


def stack(dielectric_mm, copper_mm=0.035, mask_mm=0.01, sublayers=None, inner=None):
    """A ``(stackup ...)`` whose counted layers sum predictably.

    Two copper layers around one dielectric by default; ``sublayers`` splits that
    dielectric into sublayers.  ``inner`` makes it a four-layer stack: a pair
    ``(prepreg_mm, inner_copper_mm)`` puts a prepreg of that thickness under each
    face and two inner copper layers around the core ``dielectric_mm``.
    """
    def copper(name, value=copper_mm):
        return '\t\t\t(layer "%s" (type "copper") (thickness %s))\n' % (name, value)

    if inner:
        prepreg, inner_copper = inner
        middle = (_dielectric('dielectric 1', 'prepreg', [prepreg])
                  + copper('In1.Cu', inner_copper)
                  + _dielectric('dielectric 2', 'core', [dielectric_mm])
                  + copper('In2.Cu', inner_copper)
                  + _dielectric('dielectric 3', 'prepreg', [prepreg]))
    else:
        middle = _dielectric('dielectric 1', 'core', sublayers or [dielectric_mm])
    return (
        '\t\t(stackup\n'
        '\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))\n'
        '\t\t\t(layer "F.Paste" (type "Top Solder Paste"))\n'
        '\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness %s))\n' % mask_mm
        + copper('F.Cu') + middle + copper('B.Cu') +
        '\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness %s))\n' % mask_mm
        + '\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))\n'
        '\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))\n'
        '\t\t\t(copper_finish "None")\n'
        '\t\t\t(dielectric_constraints no)\n'
        '\t\t)\n')


def _footprint(reference, side, x, model):
    layer = 'F' if side == 'top' else 'B'
    text = (
        '\t(footprint "Synthetic:Part"\n'
        '\t\t(layer "%(l)s.Cu")\n'
        '\t\t(uuid "00000000-0000-4000-8000-0000000000%(n)s")\n'
        '\t\t(at %(x)s 5)\n'
        '\t\t(property "Reference" "%(ref)s" (at 0 -2 0) (layer "%(l)s.SilkS")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(property "Value" "part" (at 0 2 0) (layer "%(l)s.Fab")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(attr smd)\n'
        '\t\t(pad "1" smd rect (at -1 0) (size 1 1.2) (layers "%(l)s.Cu" "%(l)s.Mask"))\n'
        '\t\t(pad "2" smd rect (at 1 0) (size 1 1.2) (layers "%(l)s.Cu" "%(l)s.Mask"))\n'
        % {'l': layer, 'x': x, 'ref': reference, 'n': '1%d' % (1 if side == 'top' else 2)})
    if model:
        text += ('\t\t(model "%s"\n\t\t\t(offset (xyz 0 0 0))\n\t\t\t(scale (xyz 1 1 1))\n'
                 '\t\t\t(rotate (xyz 0 0 0))\n\t\t)\n' % model)
    return text + '\t)\n'


def board(general_mm=None, stackup=None, model=None, general=True, copper_layers=2):
    """Board text.  ``general_mm=None`` states no thickness; ``general=False``
    drops the ``(general ...)`` section altogether; ``copper_layers=4`` declares
    two inner copper layers."""
    head = ''
    if general:
        head = '\t(general\n%s\t\t(legacy_teardrops no)\n\t)\n' % (
            '' if general_mm is None else '\t\t(thickness %s)\n' % general_mm)
    inner = '\t\t(4 "In1.Cu" signal)\n\t\t(6 "In2.Cu" signal)\n' if copper_layers == 4 else ''
    return (
        '(kicad_pcb\n'
        '\t(version 20260206)\n'
        '\t(generator "pcbnew")\n'
        '\t(generator_version "10.0")\n'
        + head +
        '\t(paper "A4")\n'
        '\t(layers\n'
        '\t\t(0 "F.Cu" signal)\n'
        + inner +
        '\t\t(2 "B.Cu" signal)\n'
        '\t\t(13 "F.Paste" user)\n'
        '\t\t(15 "B.Paste" user)\n'
        '\t\t(5 "F.SilkS" user "F.Silkscreen")\n'
        '\t\t(7 "B.SilkS" user "B.Silkscreen")\n'
        '\t\t(1 "F.Mask" user)\n'
        '\t\t(3 "B.Mask" user)\n'
        '\t\t(25 "Edge.Cuts" user)\n'
        '\t\t(35 "F.Fab" user)\n'
        '\t\t(33 "B.Fab" user)\n'
        '\t)\n'
        '\t(setup\n'
        + (stackup or '') +
        '\t\t(pad_to_mask_clearance 0)\n'
        '\t)\n'
        '\t(net 0 "")\n'
        + _footprint('R1', 'top', 5, model)
        + _footprint('R2', 'bottom', 15, model) +
        '\t(gr_rect (start 0 0) (end 20 10) (stroke (width 0.1) (type default)) '
        '(fill no) (layer "Edge.Cuts") (uuid "00000000-0000-4000-8000-000000000001"))\n'
        ')\n')
