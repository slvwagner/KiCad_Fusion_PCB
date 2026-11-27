"""CPL rows: the placement file a supplier reads — the board's own datum.

Adopted laws, faithful (their measured conversion facts; PROVENANCE row):

- Mid X/Mid Y carry the ``mm`` suffix, in BOARD millimetres (the source
  converted an integer-mil MNT and kept the original datum, no bottom-side
  mirroring; here the board file is the datum — nothing to convert);
- Layer is ``Top``/``Bottom`` from the footprint's own face;
- Rotation is the file rotation in integer degrees 0..359 — and NO vendor
  footprint-zero corrections are inferred;
- one row per fitted reference (bare-PCB features, DNP and footprints KiCad
  marks ``exclude_from_pos_files`` or ``board_only`` are excluded — the
  placement verification's law);
- no price, no supplier code: the CPL is geometry.
"""
from pathlib import Path

from ..ir import sexpr


def cpl_rows(board_path):
    tree = sexpr.parse(Path(board_path).read_text(encoding='utf-8'))
    rows = []
    for fp in sexpr.children(tree, 'footprint'):
        at = sexpr.child(fp, 'at')
        if at is None:
            continue
        atoms = sexpr.atoms(at)
        x, y = float(atoms[0]), float(atoms[1])
        rotation = int(round(float(atoms[2]))) if len(atoms) > 2 else 0
        rotation = rotation % 360
        layer = sexpr.child(fp, 'layer')
        face = 'Bottom' if layer is not None and 'B.' in str(
            sexpr.atoms(layer)[0]) else 'Top'
        ref = ''
        for prop in sexpr.children(fp, 'property'):
            if str(prop[1]) == 'Reference' and len(prop) > 2:
                ref = str(prop[2])
        pads = sexpr.children(fp, 'pad')
        copper_pads = 0
        for pad in pads:
            layers = sexpr.child(pad, 'layers')
            tokens = [str(t) for t in (sexpr.atoms(layers) if layers is not None else [])]
            if any(t.endswith('.Cu') or t == '*.Cu' for t in tokens):
                copper_pads += 1
        attr = sexpr.child(fp, 'attr')
        attr_tokens = [str(t).lower() for t in
                       (sexpr.atoms(attr) if attr is not None else [])]
        dnp = 'dnp' in attr_tokens
        excluded = 'exclude_from_pos_files' in attr_tokens or 'board_only' in attr_tokens
        if dnp or excluded or not copper_pads:
            continue
        rows.append({'designator': ref,
                     'mid_x_mm': '%.4fmm' % x,
                     'mid_y_mm': '%.4fmm' % y,
                     'layer': face,
                     'rotation': rotation})
    return sorted(rows, key=lambda r: (r['layer'], r['designator']))


CPL_COLUMNS = ['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation']


def cpl_csv(rows):
    out = [','.join(CPL_COLUMNS)]
    for r in rows:
        out.append('%s,%s,%s,%s,%d' % (r['designator'], r['mid_x_mm'],
                                       r['mid_y_mm'], r['layer'], r['rotation']))
    return '\r\n'.join(out) + '\r\n'