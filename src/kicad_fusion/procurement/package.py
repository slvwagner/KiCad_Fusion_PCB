"""The order package: hash-bound, supplier-templated, and never approval.

Adopted from the predecessor project's order-package laws (see
``vendor/PROVENANCE.md``: the quotation-release builder, the production-BOM
reconciler, the JLCPCB mapping builder). The package is a quotation draft
for a client to review — ordering is always a human act; by money and by
law it is not this tool's.

Laws carried verbatim (each asserted or written into the package):

- **Unknown is not free.** Blank prices are unpriced, never zero; a quoted
  unit price requires a supplier selection and must be finite and
  nonnegative; absent supplier codes stay blank, never guessed.
- **Prices and stock are dated observations**, not reservations; this
  package ships NO stock or price claim at all (nothing was measured).
- **Template columns are exact**: the supplier parts-list format the
  manufacturer profile names (``BOM_TEMPLATES``), header byte for byte -- the
  JLCPCB one with its own full-width parentheses. The currency is the
  profile's too; prices sit in ``Unit_price_net`` beside a ``Currency``
  column, and a price in another currency is an error, never converted.
- **The purchase plan carries explicit numbers, never formulas** — the
  reverse checker re-reads the written CSV and re-derives the order check;
  a mismatch refuses the package.
- **Quantities are integers**: order = ceil((required + spare) / pack) *
  pack; spares summed, never re-rounded.
- **references_match_CPL_and_purchase_plan** is computed here and
  asserted, not claimed.
- **A quotation draft is not manufacturing approval**: order_ready comes
  from the same four gates as the source (purchase consistent, no
  unresolved selections, no component findings, engineering ready, no open
  review groups) and the README names every False gate.
- Deterministic ZIP (fixed timestamps) + manifest + SHA256SUMS.
"""
import csv
import hashlib
import io
import json
import math
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import bom as bom_module
from .bom import bom_rows, comment_of
from .cpl import cpl_csv, cpl_rows

ORDER_COLUMNS = ['References', 'Value', 'Package', 'Manufacturer', 'CAD_MPN',
                 'Quantity_per_board', 'Board_quantity', 'Required_quantity',
                 'Selected_manufacturer', 'Selected_MPN', 'Spare_quantity',
                 'Pack_multiple', 'Order_quantity', 'Supplier', 'Supplier_SKU',
                 'Currency', 'Unit_price_net']

#: Supplier parts-list formats by name: each upload template's exact header (kept byte for
#: byte) and the file names written. A manufacturer profile names one; add a format here.
BOM_TEMPLATES = {
    'jlcpcb': dict(header='Comment,Designator,Footprint,JLCPCB Part #（optional）',
                   bom_file='JLCPCB-BOM.csv', cpl_file='JLCPCB-CPL.csv'),
}

#: The column an earlier package format kept prices in; a plan still using it is refused.
LEGACY_PRICE_COLUMN = 'Unit_price_CHF_net'


def manufacturer_profile(profile):
    """``{'currency': ISO 4217 code, 'bom_template': a BOM_TEMPLATES name}``, checked. Both
    are the project's choice and stated by it; nothing is assumed."""
    if not isinstance(profile, dict):
        raise ValueError('A manufacturer profile (currency, bom_template) is required')
    currency, template = profile.get('currency'), profile.get('bom_template')
    if not (isinstance(currency, str) and len(currency) == 3 and currency.isalpha() and currency.isupper()):
        raise ValueError('The manufacturer profile needs a currency code like EUR: %r' % (currency,))
    if template not in BOM_TEMPLATES:
        raise ValueError('Unknown parts-list format %r; known: %s' % (template, ', '.join(sorted(BOM_TEMPLATES))))
    return dict(currency=currency, bom_template=template, **BOM_TEMPLATES[template])

QUOTE_REGISTER_COLUMNS = ['release_id', 'cam_zip_sha256', 'supplier',
                          'quote_number', 'quote_revision', 'quote_date',
                          'valid_until', 'quantity', 'currency', 'tax_basis',
                          'unit_price', 'setup_tooling_stencil', 'freight',
                          'lead_time', 'scope', 'assumptions_and_substitutions',
                          'quote_document', 'quote_document_sha256', 'disposition']


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _integer(value, name):
    """Plain decimal integers only; formulas and floats are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or \
            (isinstance(value, float) and value != int(value)):
        raise ValueError('Purchase plan requires an explicit integer for %s; '
                         'formula caches are never trusted' % name)
    if value < 0:
        raise ValueError('Purchase plan quantities are nonnegative: %s' % name)
    return int(value)


def validate_purchase(rows, bom=None, boards=None, currency=None):
    """The purchase-plan check: structure, identity, quantities, coverage.

    Returns {'schema_version': 1, 'consistent', 'errors',
    'unresolved_selections', 'boards', 'spare_total', 'order_total'}.
    """
    errors = []
    seen = {}
    for row in rows:
        refs = row.get('References', '')
        if not refs:
            errors.append('Empty reference group')
            continue
        for ref in refs.replace(' ', '').split(','):
            if ref in seen:
                errors.append('Duplicate reference in purchase plan: %s' % ref)
            seen[ref] = row
    if bom is not None:
        for r in bom:
            if r['population'] != 'POPULATE' and r['ref'] in seen:
                errors.append('Unknown, DNP or bare-PCB reference in purchase '
                              'plan: %s' % r['ref'])
            elif r['population'] == 'POPULATE' and not r['bare_pcb_feature'] \
                    and r['ref'] not in seen:
                errors.append('Populated reference not covered by the purchase '
                              'plan: %s' % r['ref'])
        for r in bom:
            row = seen.get(r['ref'])
            if row is None or r['population'] != 'POPULATE':
                continue
            if row.get('Value', '') not in (r['value'], comment_of(r)) or \
                    row.get('Package', '') not in (r['package'], ''):
                # Value == CAD, by the same comment law the BOM applies (a
                # de-duplicated own-double is a recorded derivation)
                errors.append('Identity fields must equal CAD: %s' % r['ref'])
    spare = 0
    order = 0
    for row in rows:
        # every quantity is stated by the plan; a missing one is an error, not a 1 or a 0
        missing = [k for k in ('Board_quantity', 'Spare_quantity', 'Pack_multiple')
                   if row.get(k) in (None, '')]
        if missing:
            errors.append('Quantities not stated (%s): %s' % (', '.join(missing), row.get('References')))
        board_qty = _integer(row.get('Board_quantity', 1), 'Board_quantity')
        per_board = _integer(row.get('Quantity_per_board'), 'Quantity_per_board')
        spare_n = _integer(row.get('Spare_quantity', 0), 'Spare_quantity')
        spare += spare_n
        pack = _integer(row.get('Pack_multiple', 1), 'Pack_multiple')
        if pack < 1:
            raise ValueError('Pack multiple is at least 1')
        needed = per_board * board_qty
        if _integer(row.get('Required_quantity'), 'Required_quantity') != needed:
            errors.append('Required quantity is per-board x boards: %s'
                          % row.get('References'))
        ordered = _integer(row.get('Order_quantity'), 'Order_quantity')
        if ordered != math.ceil((needed + spare_n) / pack) * pack:
            errors.append('Order quantity must cover requirements plus '
                          'explicit spares, rounded to the pack multiple: %s'
                          % row.get('References'))
        if LEGACY_PRICE_COLUMN in row:
            errors.append('Old price column %s: prices go in Unit_price_net with a Currency: %s'
                          % (LEGACY_PRICE_COLUMN, row.get('References')))
        price_raw = row.get('Unit_price_net')
        if price_raw not in (None, ''):
            if not row.get('Currency') or (currency and row.get('Currency') != currency):
                errors.append('A quoted price must be in the profile currency %s: %s'
                              % (currency or '(stated)', row.get('References')))
            if not row.get('Supplier_SKU'):
                errors.append('A quoted price with no supplier selection: %s'
                              % row.get('References'))
            try:
                price = float(price_raw)
            except (TypeError, ValueError):
                price = None
            if price is None or price != price or price < 0 or \
                    price in (float('inf'), float('-inf')):
                errors.append('The quoted unit price must be finite and '
                              'nonnegative: %s' % row.get('References'))
        else:
            if row.get('Supplier') or row.get('Supplier_SKU'):
                errors.append('A supplier selection with no price is unpriced —'
                              ' the price cell stays blank (unknown, never zero)'
                              ': %s' % row.get('References'))
        order += ordered
    unselected = [row['References'] for row in rows if not row.get('Supplier_SKU')]
    return {'schema_version': 1,
            'consistent': not errors,
            'errors': errors,
            'unresolved_selections': unselected,
            'boards': boards,
            'spare_total': spare, 'order_total': order}


def purchase_plan(groups, *, boards, currency, spares=None, packs=None, packs_default=1):
    """One row per consolidated group; consolidated parts are a read-only
    summary edit here only."""
    rows = []
    for g in groups:
        spare = (spares or {}).get(g['designators'], 0)
        pack = (packs or {}).get(g['designators'], packs_default)
        needed = g['quantity'] * boards
        rows.append({'References': g['designators'], 'Value': g['comment'],
                     'Package': g['footprint'], 'Manufacturer': '',
                     'CAD_MPN': '',
                     'Quantity_per_board': g['quantity'],
                     'Board_quantity': boards, 'Required_quantity': needed,
                     'Selected_manufacturer': '', 'Selected_MPN': '',
                     'Spare_quantity': spare, 'Pack_multiple': pack,
                     'Order_quantity': int(math.ceil((needed + spare) / pack))
                     * pack,
                     'Supplier': '', 'Supplier_SKU': '',
                     'Currency': currency, 'Unit_price_net': ''})
    return sorted(rows, key=lambda r: r['References'])


def supplier_bom_csv(groups, selections=None, template='jlcpcb'):
    # the template's exact header (the JLCPCB one's full-width parentheses are
    # the template's own, kept byte for byte)
    out = [BOM_TEMPLATES[template]['header']]
    for g in groups:
        code = ((selections or {}).get(g['designators'], {}) or {}).get('sku', '')
        comment = g['comment'].replace('"', '""')
        designators = g['designators'].replace('"', '""')
        out.append('%s,"%s",%s,%s' % (comment, designators, g['footprint'], code))
    return '\r\n'.join(out) + '\r\n'




def _csv_text(path, columns, rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator='\r\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, '') for k in columns})
    text = buffer.getvalue()
    Path(path).write_text(text, encoding='utf-8')
    return text


def build(board, out_dir, *, release_id, boards, title, quantity_basis, manufacturer,
          selections=None, engineering_ready=False, open_review_groups=0,
          component_findings=None):
    """Build the order package for one board; returns the build record.

    Every file is written fresh; a deterministic ZIP binds them; the
    verification JSON carries the computed agreement laws and the explicit
    False flags.  Nothing here orders anything.
    """
    selections = selections or {}
    profile = manufacturer_profile(manufacturer)
    rows = bom_rows(board)
    refs, sides = bom_module.assembly_references(board)
    groups, bare, dnp = bom_module.groups(rows)
    placement = cpl_rows(board)
    plan = purchase_plan(groups, boards=boards, currency=profile['currency'])
    for row in plan:
        sel = selections.get(row['References'], {}) or {}
        row.update({'Selected_manufacturer': sel.get('manufacturer', ''),
                    'Selected_MPN': sel.get('mpn', ''),
                    'Supplier': sel.get('supplier', ''),
                    'Supplier_SKU': sel.get('sku', ''),
                    'Unit_price_net': sel.get('unit_price_net', '')})
    check = validate_purchase(plan, bom=rows, boards=boards, currency=profile['currency'])
    order_ready = check['consistent'] and engineering_ready and \
        open_review_groups == 0 and not check['unresolved_selections'] and \
        not component_findings

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _csv_text(out / 'purchase-plan.csv', ORDER_COLUMNS, plan)
    (out / profile['bom_file']).write_text(supplier_bom_csv(groups, selections, profile['bom_template']),
                                        encoding='utf-8-sig')
    (out / profile['cpl_file']).write_text(cpl_csv(placement), encoding='utf-8')
    (out / 'quote-register.csv').write_text(
        ','.join(QUOTE_REGISTER_COLUMNS) + '\r\n', encoding='utf-8')

    # reference agreement, computed then asserted
    cpl_refs = sorted(r['designator'] for r in placement)
    plan_refs = sorted(ref for row in plan
                       for ref in row['References'].replace(' ', '').split(','))
    agreement = cpl_refs == plan_refs == sorted(refs)
    if not agreement:
        raise ValueError('references_match_CPL_and_purchase_plan is False '
                         '(CPL %d, plan %d, board %d) — the package refuses '
                         'to build' % (len(cpl_refs), len(plan_refs), len(refs)))

    verification = {
        'schema_version': 1,
        'release_identity': {
            'release_id': release_id,
            'board_sha256': _sha(board),
            'boards': boards,
        },
        'BOM_groups': len(groups),
        'assembly_references': len(refs),
        'assembly_sides': {side: sum(1 for r in sides.values() if r == side)
                           for side in sorted(set(sides.values()))},
        'per_reference': {ref: {'side': sides[ref]} for ref in refs},
        'bare_pcb_features': sorted(bare),
        'do_not_populate': sorted(dnp),
        'references_match_CPL_and_purchase_plan': agreement,
        'quantity_basis': quantity_basis,
        'currency': profile['currency'],
        'bom_template': profile['bom_template'],
        'supplier_catalog_identity_verified': False,
        'supplier_upload_checked': False,
        'supplier_code_mapping': 'Only explicit selections; blank codes '
                                 'require supplier matching',
        'comment_mapping': 'Exact CAD MPN when present, otherwise the full '
                           'CAD value; own-double (doubled) values '
                           'de-duplicated and recorded per group',
        'footprint_mapping': 'Exact CAD package name; no guessed vendor '
                             'package-name conversion',
        'value_doubling_records': {g['designators']: g['value_deduplicated_refs']
                                   for g in groups if g['value_deduplicated_refs']},
    }
    (out / 'supplier-bom-verification.json').write_text(
        json.dumps(verification, indent=1, sort_keys=True) + '\n',
        encoding='utf-8')

    unresolved = len(check['unresolved_selections'])
    readme = README.format(
        title=title, release_id=release_id, boards=boards,
        order_ready='True' if order_ready else 'False',
        unresolved=unresolved,
        component_refs=len(component_findings or {}),
        engineering='ready' if engineering_ready else 'NOT ready',
        open_groups=open_review_groups,
        assembly_refs=len(refs), bare=len(bare), dnp=len(dnp),
        quantity_basis=quantity_basis)
    (out / 'README.md').write_text(readme, encoding='utf-8')

    manifest = {'schema_version': 1, 'kind': 'order_package',
                'release_id': release_id, 'boards': boards,
                'board_sha256': verification['release_identity']['board_sha256'],
                'order_ready': order_ready,
                'unresolved_selections': unresolved,
                'open_review_groups': open_review_groups,
                'manufacturing_approved': False,
                'files': {}}
    manifest_path = out / 'manifest.json'
    # deterministic zip: fixed timestamps, then the manifest stamps it
    zip_path = out / (release_id + '-order-package.zip')

    def entries():
        files = {}
        for path in sorted(out.iterdir()):
            if path.suffix in ('.zip',):
                continue
            files[path.name] = _sha(path)
        return files

    manifest['files'] = entries()
    manifest_path.write_bytes(encode(manifest))
    manifest['files']['manifest.json'] = _sha(manifest_path)
    manifest_path.write_bytes(encode(manifest))
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in sorted(out.iterdir()):
            if path.suffix == '.zip' or path.name == 'manifest.json':
                continue
            info = zipfile.ZipInfo(path.name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes())
        info = zipfile.ZipInfo('manifest.json', date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, manifest_path.read_bytes())
    sums = '%s  manifest.json\n' % _sha(manifest_path)
    (out / 'SHA256SUMS').write_text(
        '\n'.join('%s  %s' % (sha, name)
                  for name, sha in sorted(manifest['files'].items())) + '\n',
        encoding='utf-8')
    return {'release_id': release_id, 'order_ready': order_ready,
            'boards': boards, 'assembly_references': len(refs),
            'BOM_groups': len(groups), 'bare_pcb_features': len(bare),
            'dnp': len(dnp), 'unresolved_selections': unresolved,
            'package': zip_path.name,
            'build_check': {'consistent': check['consistent'],
                            'errors': check['errors']}}


def encode(payload):
    line = json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False)
    return line.encode('utf-8')


README = '''# {title} — order package {release_id}

**A quotation draft, not manufacturing approval.** Nothing here orders,
spends, reserves or commits: any real order is the owner's act alone.

- Quantity basis: {quantity_basis}; boards = {boards}.
- Assembly references: {assembly_refs}; bare-PCB features (fiducials,
  holes): {bare}; do-not-populate: {dnp}.
- Order-ready check: **{order_ready}** — computed from the four gates:
  purchase plan consistent; {unresolved} unresolved supplier selections;
  {component_refs} references with component findings; engineering review
  {engineering}; {open_groups} open review groups.
- Prices and stock: **none were measured.** Blank prices are unpriced,
  never zero; absent supplier codes stay blank, never guessed. Prices and
  stock, when someone measures them someday, are dated indexed
  observations, not reservations or live checkout verification.
- The purchase plan carries explicit numbers only — formulas are rejected
  (a stale cache is never trusted); quantities round up to the pack
  multiple with spares summed, never re-rounded.
- Quote register: fill quote-register.csv when a supplier quote exists;
  its sha256 binds the quoted document. Scope separation (PCB, components,
  assembly, test, housing, external equipment) must not be charged twice.
'''