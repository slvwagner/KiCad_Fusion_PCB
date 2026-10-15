"""Bring an analysis board back to the native extended-layer form.

An analysis conversion renumbers the copper to a compact set (1, 2, 3, 14, 15, 16) and
drops the stackup. A native extended-layer design uses 302/303/304 for the signal and
bottom layers, declares ``<setting extendedlayers="yes"/>``, and carries a six-layer
``layerstackup``. Handing the analysis board to Fusion is the trap: the import does not
fail, it comes up with copper layers missing.

So the transform has two halves and both are required:

* **references** -- every ``layer="14|15|16"`` becomes 302/303/304, and via extents
  widen from ``1-16`` to ``1-64``;
* **declaration** -- the ``<layers>`` and ``<designrules>`` sections are taken from a
  native document, restoring the stackup and the extended-layer flag.

Doing only the first leaves a document that still fails; only the second, a declaration
over the wrong geometry.

**Not qualified.** The stack signature is checked against the native document, which
catches a mis-mapped layer, but no Fusion round trip has been run -- so callers report
this as unverified, per ``docs/plan.md``.
"""

import re

__all__ = ['NativeLayerError', 'SIGNATURE', 'to_native']

#: The stack a native document must declare, outermost to innermost.
SIGNATURE = ((1, 'Top'), (2, 'GND'), (3, 'Power'),
             (302, 'Signal 1'), (303, 'Signal 2'), (304, 'Bottom'))

_RENAMES = ((14, 302), (15, 303), (16, 304))


class NativeLayerError(ValueError):
    """Raised when the source or the reference document is not the shape expected."""


def _block(text, tag):
    match = re.search(rf'<{tag}\b.*?</{tag}>|<{tag}\b[^>]*/>', text, re.S)
    if match is None:
        raise NativeLayerError(f'no <{tag}> block found')
    return match.group(0)


def signature(text):
    """The declared copper stack, outermost to innermost."""
    names = {int(n): name for n, name in
             re.findall(r'<layer number="(\d+)" name="([^"]*)"', text)}
    out = []
    for number, expected in SIGNATURE:
        if number not in names:
            raise NativeLayerError(f'layer {number} ({expected}) is not declared')
        out.append((number, names[number]))
    return tuple(out)


def to_native(board_xml, reference_xml):
    """Rewrite an analysis board onto the reference document's native layer form."""
    if isinstance(board_xml, bytes):
        board_xml = board_xml.decode('utf-8')
    if isinstance(reference_xml, bytes):
        reference_xml = reference_xml.decode('utf-8')

    # the reference has to be native, or it is the wrong thing to copy from
    if '<setting extendedlayers="yes"' not in reference_xml:
        raise NativeLayerError('the reference document is not extended-layer')
    if signature(reference_xml) != SIGNATURE:
        raise NativeLayerError(f'the reference stack is not {SIGNATURE}')
    # the stackup is an element inside <designrules>, not a top-level block
    if '<layerstackup' not in reference_xml:
        raise NativeLayerError('the reference document carries no layerstackup')
    if 'V2_ExtendedLayers' not in reference_xml:
        raise NativeLayerError('the reference design rules are not the extended-layer form')

    out = board_xml
    for old, new in _RENAMES:
        out = out.replace(f'layer="{old}"', f'layer="{new}"')
    out = out.replace('extent="1-16"', 'extent="1-64"')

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

    if signature(out) != SIGNATURE:
        raise NativeLayerError('the rewritten stack does not match the signature')
    if '<layerstackup' not in out:
        raise NativeLayerError('the rewritten document lost its layerstackup')
    return out
