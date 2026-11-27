"""Schematic/board consistency of a Fusion design, as Fusion's own check reports it.

Fusion compares the schematic and the board of a design when it opens them and lists every
difference as a *consistency error* ("Part S1 has different values in schematic and board",
"Attribute MPN of part 4 not found in board"). A design written by this repository must not
reach the owner with one: every Fusion export runs this check on what it wrote and refuses on a
finding.

Checked, per part that has a package (a physical part):

- a board element of the same name exists, and every board element has a schematic part;
- the same ``value`` on both sides;
- the same library identity (``library`` and ``library_urn``) and the same ``package`` as the
  part's device variant names;
- every attribute the part's device technology defines is on the board element; and, given the
  owner's design as ``reference``, every attribute a managed-library part (one with a
  ``library_urn``) carries there.

Packageless parts (supply symbols, frames) have no board element and are not compared.

    python -m kicad_fusion.verify.fusion_consistency DESIGN.f3z | BOARD.brd SCHEMATIC.sch [--reference OWNER.f3z]

Exit codes: 0 consistent, 5 findings, 6 no finding but a managed-library part whose
attributes were not checked (missing or unmatched ``--reference``), 2 unreadable input.
"""
import argparse
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def _device(sch, part):
    libs = [l for l in sch.findall('libraries/library')
            if l.get('name') == part.get('library') and l.get('urn', '') == part.get('library_urn', '')]
    if len(libs) != 1:
        return None, None
    ds = next((d for d in libs[0].findall('devicesets/deviceset') if d.get('name') == part.get('deviceset')), None)
    dev = next((v for v in ds.findall('devices/device') if v.get('name', '') == part.get('device', '')), None) if ds is not None else None
    return ds, dev


def check(schematic, board, reference=None):
    """Findings (a list of dicts) for two parsed EAGLE documents.

    ``reference`` (an owner's board document, e.g. the native template) supplies the attributes a
    managed-library part must carry: Fusion takes them from the managed library in the cloud, so
    the written document alone does not define them."""
    sch = schematic.find('drawing/schematic'); brd = board.find('drawing/board')
    parts = {p.get('name'): p for p in sch.findall('parts/part')}
    elements = {e.get('name'): e for e in brd.findall('elements/element')}
    findings = []
    add = lambda part, kind, text: findings.append(dict(part=part, kind=kind, message=text))
    physical = {}
    for name, part in parts.items():
        ds, dev = _device(sch, part)
        if ds is None:
            add(name, 'library', 'Part %s: library or device set not found in the schematic' % name)
            continue
        if dev is None:
            add(name, 'device', 'Part %s: device variant %r not found' % (name, part.get('device', '')))
            continue
        if dev.get('package'):
            physical[name] = (part, dev)
    for name, (part, dev) in sorted(physical.items()):
        e = elements.get(name)
        if e is None:
            add(name, 'missing_on_board', 'Part %s is in the schematic but not on the board' % name)
            continue
        if (part.get('value') or '') != (e.get('value') or ''):
            add(name, 'value', 'Part %s has different values in schematic (%r) and board (%r)' % (name, part.get('value'), e.get('value')))
        if (part.get('library'), part.get('library_urn', '')) != (e.get('library'), e.get('library_urn', '')):
            add(name, 'library', 'Part %s has library %s in the schematic and %s on the board' % (name, part.get('library'), e.get('library')))
        if dev.get('package') != e.get('package'):
            add(name, 'package', 'Part %s: device package %s, board package %s' % (name, dev.get('package'), e.get('package')))
        defined = {a.get('name') for t in dev.findall('technologies/technology') for a in t.findall('attribute')}
        present = {a.get('name') for a in e.findall('attribute')}
        for attr in sorted(defined - present - {'NAME', 'VALUE'}):
            add(name, 'attribute', 'Attribute %s of part %s not found in board' % (attr, name))
    if reference is not None:
        ref_elements = {e.get('name'): e for e in reference.findall('drawing/board/elements/element')}
        for name, e in sorted(elements.items()):
            r = ref_elements.get(name)
            if r is None or not e.get('library_urn') or r.get('library_urn') != e.get('library_urn'):
                continue
            present = {a.get('name') for a in e.findall('attribute')}
            # NAME and VALUE are the part's own fields, not library attributes (Fusion does not count them)
            for attr in sorted({a.get('name') for a in r.findall('attribute')} - present - {'NAME', 'VALUE'}):
                add(name, 'attribute', 'Attribute %s of part %s not found in board' % (attr, name))
    for name in sorted(set(elements) - set(parts)):
        add(name, 'missing_in_schematic', 'Element %s is on the board but not in the schematic' % name)
    return findings


def _documents(path):
    from ..emit.fusion import FusionArchive
    with FusionArchive(path) as archive:
        return ET.fromstring(archive.schematic_bytes()), ET.fromstring(archive.board_bytes())


def check_files(*paths, reference=None):
    ref = _documents(reference)[1] if reference else None
    if len(paths) == 1:
        sch, brd = _documents(paths[0])
        return check(sch, brd, ref)
    board, schematic = paths
    return check(ET.parse(schematic).getroot(), ET.parse(board).getroot(), ref)


def require(schematic, board, what='the design', reference=None):
    """Raise with every finding when the documents are not consistent."""
    findings = check(schematic, board, reference)
    if findings:
        raise ValueError('Fusion consistency errors in %s: ' % what + '; '.join(f['message'] for f in findings))
    return dict(consistent=True, parts_checked=len(board.findall('drawing/board/elements/element')))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('paths', nargs='+', help='DESIGN.f3z, or BOARD.brd SCHEMATIC.sch')
    ap.add_argument('--reference', help="the owner's design (.f3z) whose managed parts define the attributes")
    a = ap.parse_args(argv)
    try:
        if len(a.paths) == 1:
            schematic, board = _documents(a.paths[0])
        elif len(a.paths) == 2:
            board, schematic = (ET.parse(path).getroot() for path in a.paths)
        else:
            raise ValueError('Expected one archive or board and schematic paths')
        reference = _documents(a.reference)[1] if a.reference else None
        findings = check(schematic, board, reference)
        unchecked = []
        refs = {e.get('name'): e for e in reference.iter('element')} if reference is not None else {}
        for element in board.iter('element'):
            if not element.get('library_urn'):
                continue
            ref = refs.get(element.get('name'))
            if ref is None or any(ref.get(k) != element.get(k) for k in ('library_urn', 'package')):
                unchecked.append('managed-library attributes for %s: no matching reference part' % element.get('name'))
    except (ValueError, OSError, ET.ParseError) as error:
        print(json.dumps({'error': str(error)})); return 2
    print(json.dumps(dict(consistent=not findings and not unchecked, findings=findings, not_verified=unchecked), indent=2))
    return 5 if findings else (6 if unchecked else 0)


if __name__ == '__main__':
    sys.exit(main())
