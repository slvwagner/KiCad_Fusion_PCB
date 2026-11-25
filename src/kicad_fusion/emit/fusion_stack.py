"""Give a design's Fusion template the layer stack of a board with another layer count.

The native export (``review.fusion_sync``) writes the board and schematic into an
existing Fusion archive of the design and refuses when the template's copper stack
does not match the board's (a 2-layer board in a 4-layer template). This writes a new
template whose board document carries a stack that Fusion itself saved for the wanted
layer count, taken from a reference document (any Fusion-saved board with that stack,
e.g. a returned ``.fbrd``), so no stack definition is invented here.

What is replaced in the template's board document, and only this:

- ``designrules/layerstackup`` -- the reference's, element for element;
- the ``layerSetup`` design-rule parameter -- the reference's;
- the core thickness -- set so copper plus core equals the stated board thickness
  (the reference's copper thickness is kept). Masks and finishes are not counted,
  as KiCad's board thickness does not count them.

The schematic document and every other archive member are carried over unchanged
(``emit.fusion.repack``). The result is a template, not a design: the export replaces
the board content. Fusion reopening the result is not verified here.

    python -m kicad_fusion.emit.fusion_stack TEMPLATE.f3z REFERENCE(.fbrd|.f3z|.brd) OUT.f3z --board-thickness-mm 1.0

Exit codes: 0 written, 2 bad input.
"""
import argparse
import copy
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .fusion import repack, FusionArchive


def reference_board(path):
    """The board XML of a Fusion-saved document: .brd, .f3z or a returned .fbrd."""
    path = Path(path)
    if path.suffix.lower() == '.brd':
        return ET.parse(path).getroot()
    if path.suffix.lower() == '.f3z':
        with FusionArchive(path) as archive:
            return ET.fromstring(archive.board_bytes())
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith('.brd')]
        if len(names) != 1:
            raise ValueError(f'expected one board document in {path.name}, found {len(names)}')
        return ET.fromstring(z.read(names[0]))


def _mm(text):
    m = re.fullmatch(r'\s*([0-9.]+)\s*mm\s*', text or '')
    if not m:
        raise ValueError(f'thickness not in mm: {text!r}')
    return float(m.group(1))


def restack(template_board, reference, board_thickness_mm):
    """Return a copy of ``template_board`` with the reference stack; and a report."""
    out = copy.deepcopy(template_board)
    rules = out.find('drawing/board/designrules')
    ref_rules = reference.find('drawing/board/designrules')
    if rules is None or ref_rules is None:
        raise ValueError('a board document has no design rules')
    ref_stack = ref_rules.find('layerstackup')
    if ref_stack is None:
        raise ValueError('the reference has no layer stack')
    stack = copy.deepcopy(ref_stack)
    copper = [d for d in stack.findall('layerdef') if d.get('type') in ('Signal', 'Plane')]
    cores = [d for d in stack.findall('layerdef') if d.get('type') in ('Core', 'Prepreg')]
    if len(cores) != 1:
        raise ValueError('only a reference with one dielectric (two copper layers) is supported')
    copper_mm = sum(_mm(d.find('material').get('thickness')) for d in copper)
    core_mm = round(board_thickness_mm - copper_mm, 4)
    if core_mm <= 0:
        raise ValueError('board thickness does not leave room for a core')
    cores[0].find('material').set('thickness', f'{core_mm}mm')
    old = rules.find('layerstackup')
    if old is not None:
        rules.remove(old)
    rules.insert(0, stack)
    ref_setup = next((p for p in ref_rules.findall('param') if p.get('name') == 'layerSetup'), None)
    setup = next((p for p in rules.findall('param') if p.get('name') == 'layerSetup'), None)
    if ref_setup is None or setup is None:
        raise ValueError('layerSetup parameter missing')
    before = setup.get('value')
    setup.set('value', ref_setup.get('value'))
    return out, dict(copper_layers=[d.get('layer') for d in copper], layer_setup_before=before,
                     layer_setup_after=ref_setup.get('value'), copper_mm=copper_mm, core_mm=core_mm,
                     board_thickness_mm=board_thickness_mm)


def write(template, reference, out, board_thickness_mm):
    with FusionArchive(template) as archive:
        board = ET.fromstring(archive.board_bytes())
    new_board, report = restack(board, reference_board(reference), board_thickness_mm)
    exchange = repack(template, out, board=ET.tostring(new_board, encoding='utf-8', xml_declaration=True))
    report['archive'] = exchange
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('template'); p.add_argument('reference'); p.add_argument('out')
    p.add_argument('--board-thickness-mm', type=float, required=True)
    a = p.parse_args(argv)
    try:
        if Path(a.out).exists():
            raise ValueError('output exists')
        print(json.dumps(write(a.template, a.reference, a.out, a.board_thickness_mm), indent=2, default=str))
        return 0
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
