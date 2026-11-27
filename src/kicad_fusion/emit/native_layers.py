"""Bring an analysis board back to the native extended-layer form.

An analysis conversion renumbers the copper by position onto the standard stack (1 the top,
16 the bottom, inner layers 2.. between; ``eagle_compat._normalize_stack``) and drops the
stackup. A native extended-layer design numbers its copper its own way (a measured six-layer
one: 1, 2, 3, 302, 303, 304), declares ``<setting extendedlayers="yes"/>``, and carries a
``layerstackup`` whose ``Signal`` layers name that numbering in order. Handing the analysis
board to Fusion is the trap: the import does not fail, it comes up with copper layers missing.

Nothing here assumes a layer count or layer names (one six-layer template's were fixed
before): the reference's own stack-up is the map, applied by position.

So the transform has two halves and both are required:

* **references** -- every copper ``layer=`` becomes the reference's layer at the same
  position, and through-via extents become the reference's (``eagle_compat.through_extent``);
* **declaration** -- the ``<layers>`` and ``<designrules>`` sections are taken from the
  reference document, restoring the stackup and the extended-layer flag.

Doing only the first leaves a document that still fails; only the second, a declaration
over the wrong geometry.

**Not qualified.** The stack signature is checked against the reference document, which
catches a mis-mapped layer, but no Fusion round trip has been run -- so callers report
this as unverified, per ``docs/plan.md``.
"""

import re
import xml.etree.ElementTree as ET

from ..ir.eagle_compat import EagleCompatError, MAX_STANDARD_LAYER, through_extent

__all__ = ['NativeLayerError', 'copper_stack', 'signature', 'to_native']


class NativeLayerError(ValueError):
    """Raised when the source or the reference document is not the shape expected."""


def _block(text, tag):
    match = re.search(rf'<{tag}\b.*?</{tag}>|<{tag}\b[^>]*/>', text, re.S)
    if match is None:
        raise NativeLayerError(f'no <{tag}> block found')
    return match.group(0)


def _names(text):
    return {int(n): name for n, name in re.findall(r'<layer number="(\d+)" name="([^"]*)"', text)}


def copper_stack(reference_xml):
    """The reference's copper layer numbers, top to bottom: its stack-up's ``Signal`` layers in
    document order (the table numbers ``layerdef layer=`` names)."""
    stack = []
    for tag in re.findall(r'<layerdef\b[^>]*>', reference_xml):
        kind, layer = re.search(r'\btype="([^"]*)"', tag), re.search(r'\blayer="(\d+)"', tag)
        if kind and kind.group(1) == 'Signal' and layer:
            stack.append(int(layer.group(1)))
    if len(stack) < 2 or len(set(stack)) != len(stack):
        raise NativeLayerError('the reference stack-up does not name two or more distinct Signal layers')
    return stack


def signature(text, numbers=None):
    """``((number, name), ...)`` of the given copper numbers as ``text`` declares them (default:
    ``text``'s own stack-up order); a number the document does not declare is refused."""
    names = _names(text)
    out = []
    for number in numbers if numbers is not None else copper_stack(text):
        if number not in names:
            raise NativeLayerError(f'layer {number} is not declared')
        out.append((number, names[number]))
    return tuple(out)


def _analysis_copper(board_xml, count):
    """The analysis board's copper, top to bottom: its declared standard layers (1..16) in
    number order -- the order every standard numbering keeps (``1..5, 16`` from
    ``eagle_compat``, ``1, 2, 3, 14, 15, 16`` from an older conversion)."""
    declared = sorted(n for n in _names(board_xml) if 1 <= n <= MAX_STANDARD_LAYER)
    if len(declared) != count or declared[0] != 1 or declared[-1] != MAX_STANDARD_LAYER:
        raise NativeLayerError('the analysis board declares copper %s; the reference has %d copper layers'
                               % (declared, count))
    return declared


def to_native(board_xml, reference_xml):
    """Rewrite an analysis board onto the reference document's native layer form."""
    if isinstance(board_xml, bytes):
        board_xml = board_xml.decode('utf-8')
    if isinstance(reference_xml, bytes):
        reference_xml = reference_xml.decode('utf-8')

    # the reference has to be native, or it is the wrong thing to copy from
    if '<setting extendedlayers="yes"' not in reference_xml:
        raise NativeLayerError('the reference document is not extended-layer')
    # the stackup is an element inside <designrules>, not a top-level block
    if '<layerstackup' not in reference_xml:
        raise NativeLayerError('the reference document carries no layerstackup')
    if 'V2_ExtendedLayers' not in reference_xml:
        raise NativeLayerError('the reference design rules are not the extended-layer form')
    target = copper_stack(reference_xml)
    wanted = signature(reference_xml, target)
    try:
        extent = through_extent(ET.fromstring(reference_xml))
    except EagleCompatError as error:
        raise NativeLayerError(str(error))
    if extent is None:
        raise NativeLayerError('the reference states no layerSetup; the through-via extent is unknown')

    # by position and in one pass: a sequential replace could rename a layer twice
    mapping = {old: new for old, new in zip(_analysis_copper(board_xml, len(target)), target) if old != new}
    out = re.sub(r'layer="(\d+)"',
                 lambda m: 'layer="%d"' % mapping.get(int(m.group(1)), int(m.group(1))), board_xml)
    out = out.replace('extent="1-%d"' % MAX_STANDARD_LAYER, 'extent="%s"' % extent)

    out = re.sub(r'<layers\b.*?</layers>', lambda _: _block(reference_xml, 'layers'),
                 out, count=1, flags=re.S)
    out = re.sub(r'<designrules\b.*?</designrules>',
                 lambda _: _block(reference_xml, 'designrules'), out, count=1, flags=re.S)

    if '<setting extendedlayers="yes"' not in out:
        setting = '<setting extendedlayers="yes" />'
        anchor = re.search(r'<setting\b[^>]*/>', out)
        if anchor is None:
            raise NativeLayerError('no <setting .../> to anchor the extended-layer flag')
        out = out[:anchor.start()] + setting + '\n' + out[anchor.start():]

    if signature(out, target) != wanted:
        raise NativeLayerError('the rewritten stack does not match the reference')
    if '<layerstackup' not in out:
        raise NativeLayerError('the rewritten document lost its layerstackup')
    return out
