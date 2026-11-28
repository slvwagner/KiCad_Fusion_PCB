"""Compose the native template an export binds against from all of the owner's returned designs.

The exporter writes parts it has no native identity for into its own generated library
(``CurrentDesign``). Once such an export comes back from the owner, that generated identity
looks native -- and the next read-back would keep it: connectors that came from the owner's
managed library, and supply symbols from a Fusion standard library, stay generated, and the
owner cannot even swap them back (Fusion: "Gate G$1 in the old version of device set ... can't
be mapped to any gate in the new version").

So the template is composed: the newest returned design is the base (stack, rules, outline,
copper and every part it binds natively); each part it holds only in a generated library takes
its native identity -- part, library definition (merged by name and URN), board element
library/package/3D link and the element's attributes -- from the newest EARLIER returned design
that binds the same part, by the same device set, to a non-generated library. A generated
identity never replaces a native one. Parts with no native identity anywhere stay as they are.
"""
import copy
import xml.etree.ElementTree as ET

from .fusion_bindings import _attribute_values, native_name
from .fusion_geometry import number

SECTIONS = ('packages', 'packages3d', 'symbols', 'devicesets')


def generated(library_name):
    return not library_name or library_name == 'CurrentDesign' or library_name.endswith('-CurrentDesign')


def _library(body, name, urn):
    found = [l for l in body.findall('libraries/library') if l.get('name') == name and l.get('urn', '') == (urn or '')]
    return found[0] if len(found) == 1 else None


def merge_library(body, source_library):
    """Add the source library to ``body``, or the definitions it lacks to the one of the same identity."""
    target = _library(body, source_library.get('name'), source_library.get('urn'))
    if target is None:
        body.find('libraries').append(copy.deepcopy(source_library))
        return
    for section in SECTIONS:
        src = source_library.find(section)
        if src is None:
            continue
        dst = target.find(section)
        if dst is None:
            dst = ET.SubElement(target, section)
        have = {n.get('name') for n in dst}
        for node in src:
            if node.get('name') not in have:
                dst.append(copy.deepcopy(node))


def _package(body, element):
    library = _library(body, element.get('library'), element.get('library_urn'))
    if library is None:
        return None
    return next((p for p in library.findall('packages/package') if p.get('name') == element.get('package')), None)


def compose(sources):
    """``sources``: documents (``dict(sch=, brd=)``), newest first. Returns (composed, taken,
    skipped). A part takes an earlier native identity only when that identity's package has the
    same pads as the part's current one: matching by reference and device set alone switched a
    part back to a historical variant and package. A part whose pads differ keeps its current
    identity and is listed in ``skipped`` with the reason."""
    from .fusion_models3d import pads, _same
    base = {k: copy.deepcopy(v) for k, v in sources[0].items()}
    bsch = base['sch'].find('drawing/schematic'); bbrd = base['brd'].find('drawing/board')
    elements = {e.get('name'): e for e in bbrd.findall('elements/element')}
    taken, skipped = [], []
    for part in list(bsch.findall('parts/part')):
        if not generated(part.get('library')):
            continue
        name = part.get('name')
        # every earlier return that names a native identity for this part must name the same
        # one; otherwise which one wins would depend on the order the files were found in (LIB-4)
        identities = set()
        for src in sources[1:]:
            sparts = {p.get('name'): p for p in src['sch'].find('drawing/schematic').findall('parts/part')}
            other = native_name(name, sparts) or next((n for n in sparts if native_name(n, {name})), None)
            cand = sparts.get(other) if other else None
            if cand is not None and not generated(cand.get('library')) and cand.get('deviceset') == part.get('deviceset'):
                identities.add(tuple(cand.get(k, '') for k in ('library', 'library_urn', 'deviceset', 'device')))
        if len(identities) > 1:
            skipped.append(dict(part=name, deviceset=part.get('deviceset'),
                                reason='earlier returns name different native identities: '
                                       + '; '.join(':'.join(i[:1] + i[3:]) for i in sorted(identities))))
            continue
        for index, src in enumerate(sources[1:], 1):
            ssch = src['sch'].find('drawing/schematic'); sbrd = src['brd'].find('drawing/board')
            sparts = {p.get('name'): p for p in ssch.findall('parts/part')}
            other = native_name(name, sparts) or next((n for n in sparts if native_name(n, {name})), None)
            cand = sparts.get(other) if other else None
            if cand is None or generated(cand.get('library')) or cand.get('deviceset') != part.get('deviceset'):
                continue
            slib = _library(ssch, cand.get('library'), cand.get('library_urn'))
            if slib is None:
                continue
            if name in elements:
                se = next((e for e in sbrd.findall('elements/element') if e.get('name') == other), None)
                now, then = _package(bbrd, elements[name]), _package(sbrd, se) if se is not None else None
                if now is None or then is None or not _same(pads(now), pads(then)):
                    skipped.append(dict(part=name, library=cand.get('library'), deviceset=cand.get('deviceset'),
                                        source_index=index,
                                        reason='package pads differ from the current part' if now is not None and then is not None
                                        else 'a package to compare is missing'))
                    break
            merge_library(bsch, slib)
            new = copy.deepcopy(cand); new.set('name', name)
            if part.get('value') is not None:
                new.set('value', part.get('value'))
            parts = bsch.find('parts'); at = list(parts).index(part); parts.remove(part); parts.insert(at, new)
            if name in elements:
                se = next((e for e in sbrd.findall('elements/element') if e.get('name') == other), None)
                blib = _library(sbrd, se.get('library'), se.get('library_urn')) if se is not None else None
                if se is None or blib is None:
                    raise ValueError('Native part %s has no board element/library in its source' % name)
                merge_library(bbrd, blib)
                e = elements[name]
                for key in ('library', 'library_urn', 'package', 'package3d_urn', 'override_package3d_urn'):
                    e.attrib.pop(key, None)
                    if se.get(key) is not None:
                        e.set(key, se.get(key))
                dx = float(e.get('x')) - float(se.get('x')); dy = float(e.get('y')) - float(se.get('y'))
                # the earlier return lends placement and the attributes the design does not state;
                # an attribute the current element states keeps its current value (LIB-5)
                current_values = _attribute_values(e)
                for a in list(e.findall('attribute')):
                    e.remove(a)
                for a in se.findall('attribute'):
                    a = copy.deepcopy(a)
                    if a.get('x') is not None:
                        a.set('x', number(float(a.get('x')) + dx)); a.set('y', number(float(a.get('y')) + dy))
                    if a.get('name') in current_values:
                        a.set('value', current_values.pop(a.get('name')))
                    e.append(a)
                for key, val in current_values.items():
                    ET.SubElement(e, 'attribute', name=key, value=val, display='off')
            taken.append(dict(part=name, library=cand.get('library'), deviceset=cand.get('deviceset'), source_index=index))
            break
    return base, taken, skipped
