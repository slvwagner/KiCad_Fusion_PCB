"""Carry Fusion 3D package references from a managed library into a generated design.

A design generated from KiCad (``review.fusion_sync``) has packages but no 3D: Fusion
shows a component body only when the library package names a 3D package
(``packages3d/package3d`` with its ``wip_urn``), the schematic device lists it under
``package3dinstances`` and the board element names it in ``package3d_urn``. The
owner's managed Fusion library (an ``.flbr`` download, or its ``.lbr``) holds exactly
those references.

``apply`` copies them, package by package, and only where the generated package is
the same footprint: same name AND the same pads (name, position, size; tolerance
1 um). A package whose pads differ is reported, never linked, so a body is never
attached to a different footprint. The 3D files themselves stay in the owner's Fusion
cloud; this writes references only, and whether Fusion resolves them is not verified
here.

    python -m kicad_fusion.emit.fusion_models3d DESIGN.f3z MANAGED(.flbr|.lbr) OUT.f3z

Exit codes: 0 written, 5 nothing could be linked, 2 bad input.
"""
import argparse
import copy
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

TOLERANCE_MM = 0.001


def managed_library(path):
    path = Path(path)
    if path.suffix.lower() == '.lbr':
        root = ET.parse(path).getroot()
    else:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith('.lbr')]
            if len(names) != 1:
                raise ValueError(f'expected one library document in {path.name}, found {len(names)}')
            root = ET.fromstring(z.read(names[0]))
    library = root.find('drawing/library')
    if library is None:
        raise ValueError('not a library document')
    return library


def pads(package):
    rows = []
    for p in package:
        if p.tag not in ('smd', 'pad'):
            continue
        keys = ('x', 'y', 'dx', 'dy', 'drill', 'diameter', 'roundness')
        # rotation, mirror, layer and shape are part of the pad too (a rotated or moved-to-bottom
        # pad compared equal before); a pad's outline is point-symmetric, so rotation is mod 180
        rot = p.get('rot', 'R0')
        angle = round(float(rot.lstrip('MSR') or 0) % 180, 3)
        shape = (p.get('layer', ''), p.get('shape', ''), 'M' in rot, angle)
        rows.append((p.tag, p.get('name'), tuple(round(float(p.get(k)), 3) if p.get(k) else None for k in keys), shape))
    return sorted(rows, key=lambda r: (r[0], r[1] or ''))


def _same(a, b):
    if len(a) != len(b):
        return False
    for (ta, na, va, sa), (tb, nb, vb, sb) in zip(a, b):
        if ta != tb or na != nb or sa != sb:
            return False
        for x, y in zip(va, vb):
            if (x is None) != (y is None) or (x is not None and abs(x - y) > TOLERANCE_MM):
                return False
    return True


def references(managed):
    """``{package name: (package3d element, urn)}`` for every managed package with a 3D package."""
    result = {}
    for p3d in managed.findall('packages3d/package3d'):
        urn = p3d.get('urn') or p3d.get('wip_urn')
        if not urn:
            continue
        for inst in p3d.findall('packageinstances/packageinstance'):
            result.setdefault(inst.get('name'), (p3d, urn))
    return result


def _packages3d(library):
    node = library.find('packages3d')
    if node is None:
        node = ET.Element('packages3d')
        children = list(library)
        after = next((i for i, c in enumerate(children) if c.tag == 'packages'), -1)
        library.insert(after + 1, node)
    return node


def apply(schematic, board, managed):
    """Link 3D packages into ``schematic`` and ``board`` (both modified); return the report."""
    managed_packages = {p.get('name'): p for p in managed.findall('packages/package')}
    refs = references(managed)
    # a link holds for one package of one library: the same package name in another library is
    # another package (it may have other pads), so parts and elements are matched by both
    linked, differing, absent = {}, [], []
    linked_in = {id(schematic): set(), id(board): set()}
    for doc, path in ((schematic, 'drawing/schematic/libraries/library'), (board, 'drawing/board/libraries/library')):
        for library in doc.findall(path):
            for package in library.findall('packages/package'):
                name = package.get('name')
                if name not in refs or name not in managed_packages:
                    if name not in absent:
                        absent.append(name)
                    continue
                if not _same(pads(package), pads(managed_packages[name])):
                    if name not in differing:
                        differing.append(name)
                    continue
                p3d, urn = refs[name]
                holder = _packages3d(library)
                if not any((e.get('wip_urn') or e.get('urn')) == urn for e in holder.findall('package3d')):
                    copied = copy.deepcopy(p3d)
                    for inst in list(copied.findall('packageinstances/packageinstance')):
                        if inst.get('name') != name:
                            copied.find('packageinstances').remove(inst)
                    holder.append(copied)
                linked[name] = urn
                linked_in[id(doc)].add((library.get('name'), library.get('urn', ''), name))
                if doc is schematic:
                    for device in library.findall('devicesets/deviceset/devices/device'):
                        if device.get('package') != name:
                            continue
                        old = device.find('package3dinstances')
                        if old is not None:
                            device.remove(old)
                        node = ET.Element('package3dinstances')
                        ET.SubElement(node, 'package3dinstance', {'package3d_urn': urn})
                        connects = device.find('connects')
                        index = list(device).index(connects) + 1 if connects is not None else len(device)
                        device.insert(index, node)
    # Each schematic part names its 3D package too; Fusion's ERC compares it with the
    # board element ("inconsistent 3d packages in schematic and board").
    device_package = {}
    for library in schematic.findall('drawing/schematic/libraries/library'):
        for deviceset in library.findall('devicesets/deviceset'):
            for device in deviceset.findall('devices/device'):
                device_package[(library.get('name'), deviceset.get('name'), device.get('name', ''))] = device.get('package')
    parts = []
    for part in schematic.findall('drawing/schematic/parts/part'):
        package = device_package.get((part.get('library'), part.get('deviceset'), part.get('device', '')))
        key = (part.get('library'), part.get('library_urn', ''), package)
        urn = linked.get(package) if key in linked_in[id(schematic)] else None
        if urn:
            part.set('package3d_urn', urn)
            parts.append(part.get('name'))
    elements = []
    for element in board.findall('drawing/board/elements/element'):
        key = (element.get('library'), element.get('library_urn', ''), element.get('package'))
        urn = linked.get(key[2]) if key in linked_in[id(board)] else None
        if urn:
            element.set('package3d_urn', urn)
            elements.append(element.get('name'))
    return dict(linked_packages=dict(sorted(linked.items())), linked_elements=sorted(elements), linked_parts=sorted(parts),
                packages_with_different_pads=sorted(differing), packages_without_managed_3d=sorted(absent))


def main(argv=None):
    from .fusion import repack, FusionArchive
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('design'); p.add_argument('managed'); p.add_argument('out')
    a = p.parse_args(argv)
    try:
        if Path(a.out).exists():
            raise ValueError('output exists')
        with FusionArchive(a.design) as archive:
            sch = ET.fromstring(archive.schematic_bytes()); brd = ET.fromstring(archive.board_bytes())
        report = apply(sch, brd, managed_library(a.managed))
        if not report['linked_packages']:
            print(json.dumps(report, indent=2)); return 5
        report['archive'] = repack(a.design, a.out, schematic=ET.tostring(sch, encoding='utf-8', xml_declaration=True),
                                   board=ET.tostring(brd, encoding='utf-8', xml_declaration=True))
        print(json.dumps(report, indent=2, default=str))
        return 0
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
