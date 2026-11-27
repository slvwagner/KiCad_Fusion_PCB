"""Production BOM from a KiCad board: the reference-owned rows a package needs.

Adopted from the predecessor project's procurement core (reconcile
production BOM + the JLCPCB mapping/reporting laws; see
``vendor/PROVENANCE.md``), re-based onto the KiCad grammar through
:mod:`kicad_fusion.verify.copper` — the board in hand is the BOM's truth.

The rows law: every footprint yields one row —
Reference, Value, Package, Manufacturer (empty — KiCad boards do not carry
the Fusion attribute vocabulary; supplier selection is sourcing review,
never inferred), MPN (empty unless the board declares it), Population
(DNP from the footprint's own (attr dnp) token), Side, plus the bare-PCB
class: fiducials and holes carry no copper pads and are BARE_PCB_FEATURE,
excluded from assembly like the sibling's production export; so is a footprint
KiCad itself marks ``board_only`` or ``exclude_from_bom`` (the reason is kept in
``excluded_by``).

Consolidation (`groups`): rows with the same Comment + Footprint (+ Side)
merge, designators joined comma-first — the supplier template's fit;
grouping is derived, never assumed identical.

The comment law: the Comment is the exact CAD MPN when present, otherwise
the full CAD value; a value string that is its own double (``a + a``,
measured on the import: "B10B-PH-SM4-TBB10B-PH-SM4-TB") is de-duplicated
for the comment and the doubling is RECORDED — a silent rename is the
failure the import-name-suffix law forbids in the other direction.
"""
import hashlib
import json
from pathlib import Path

from ..ir import sexpr
from ..verify.copper import PAD

BOM_GROUPS_KEYS = ('comment', 'footprint', 'side')


def _doubled(value):
    if value and len(value) % 2 == 0 and value[:len(value) // 2] == value[len(value) // 2:]:
        return value[:len(value) // 2]
    return None


def bom_rows(board_path):
    """One row per footprint from the board's own properties."""
    tree = sexpr.parse(Path(board_path).read_text(encoding='utf-8'))
    rows = []
    for fp in sexpr.children(tree, 'footprint'):
        package = str(fp[1]) if len(fp) > 1 else ''
        package = package.split(':', 1)[1] if ':' in package else package
        layer = sexpr.child(fp, 'layer')
        side = 'bottom' if layer is not None and 'B.' in str(
            sexpr.atoms(layer)[0]) else 'top'
        at = sexpr.child(fp, 'at')
        x = float(sexpr.atoms(at)[0]) if at is not None else 0.0
        props = {}
        ref = ''
        for prop in sexpr.children(fp, 'property'):
            # the value is the SECOND atom: '(property "Name" "value" (at
            # ...) (effects ...))' — the trailing children are presentation,
            # measured live: taking a later atom pulled the effects node in
            atoms = [a for a in prop[1:] if isinstance(a, str)]
            if len(atoms) >= 2:
                props[prop[1]] = atoms[1]
                if prop[1] == 'Reference':
                    ref = atoms[1]
        value = props.get('Value', '')
        value = props.get('Value', '')
        mpn = (props.get('MPN') or props.get('Manufacturer Part Number') or
               props.get('mpn') or '')
        manufacturer = (props.get('Manufacturer')
                        or props.get('manufacturer') or '')
        attr = sexpr.child(fp, 'attr')
        dnp = False
        attr_tokens = []
        if attr is not None:
            attr_tokens = [str(t).lower() for t in sexpr.atoms(attr)]
            dnp = 'dnp' in attr_tokens or sexpr.child(attr, 'dnp') is not None
        excluded_by = [t for t in ('board_only', 'exclude_from_bom') if t in attr_tokens]
        pads = sexpr.children(fp, 'pad')
        copper_pads = 0
        for pad in pads:
            layers = sexpr.child(pad, 'layers')
            tokens = [str(t) for t in (sexpr.atoms(layers) if layers is not None else [])]
            if any(t.endswith('.Cu') or t == '*.Cu' for t in tokens):
                copper_pads += 1
        rows.append(dict(
            ref=ref, value=value, package=package, side=side,
            x=x, population='DNP' if dnp else 'POPULATE',
            mpn=mpn, manufacturer=manufacturer,
            bare_pcb_feature=not copper_pads or bool(excluded_by),
            excluded_by=excluded_by or (['no copper pad'] if not copper_pads else []),
            doubling=_doubled(value)))
    return rows


def comment_of(row):
    """Comment = exact CAD MPN when present, otherwise the full CAD value
    (the doubled-value law: de-duplicated for the comment, recorded)."""
    if row['mpn']:
        return row['mpn']
    return row['doubling'] if row['doubling'] else row['value']


def groups(rows):
    """Consolidate rows by comment + footprint + side; designators joined
    comma-first.  Bare-PCB features are carried as their own excluded
    block, DNP rows as their own excluded block."""
    fitted = [r for r in rows if r['population'] == 'POPULATE'
              and not r['bare_pcb_feature']]
    excluded_bare = [r for r in rows if r['bare_pcb_feature']]
    excluded_dnp = [r for r in rows if r['population'] == 'DNP']
    merged = {}
    for r in fitted:
        key = (comment_of(r), r['package'], r['side'])
        entry = merged.setdefault(key, {'comment': comment_of(r),
                                        'footprint': r['package'],
                                        'side': r['side'],
                                        'refs': [], 'doubled': set()})
        entry['refs'].append(r['ref'])
        if r['doubling']:
            entry['doubled'].add(r['ref'])
    out = []
    for key in sorted(merged):
        entry = merged[key]
        out.append(dict(comment=entry['comment'], footprint=entry['footprint'],
                        side=entry['side'],
                        designators=','.join(sorted(entry['refs'])),
                        quantity=len(entry['refs']),
                        value_deduplicated_refs=sorted(entry['doubled'])))
    return out, [r['ref'] for r in excluded_bare], [r['ref'] for r in excluded_dnp]


def assembly_references(board_path):
    """(refs, sides): the fitted references and their sides, the verification
    JSON's own binding."""
    rows = bom_rows(board_path)
    fitted = [r for r in rows if r['population'] == 'POPULATE'
              and not r['bare_pcb_feature']]
    return [r['ref'] for r in fitted], {r['ref']: r['side'] for r in fitted}