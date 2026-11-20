"""Select explicit managed passive variants while retaining circuit instance data.

Library caches and model URNs are supplied as hash-bound data, never guessed.
Symbol pin roles are mapped by package pad number; moved schematic pin landings
get explicit wire extensions on their original nets. Board routing is untouched.
"""
import copy
import math
import xml.etree.ElementTree as ET
from ..review.fusion_schematic_revision import transformed
from .fusion_geometry import element,number


def library(body,part):
    found=[l for l in body.findall('libraries/library') if l.get('name')==part.get('library') and l.get('urn','')==part.get('library_urn','')]
    if len(found)!=1:raise ValueError('Library identity is absent or ambiguous')
    return found[0]


def device(lib,part):
    ds=next(d for d in lib.findall('devicesets/deviceset') if d.get('name')==part.get('deviceset'))
    variants=[d for d in ds.findall('devices/device') if d.get('name','')==part.get('device','')]
    if len(variants)!=1:raise ValueError('Device variant missing or ambiguous')
    return ds,variants[0]


def pins(lib,ds,dev):
    if len(ds.findall('gates/gate'))!=1:raise ValueError('Passive substitution requires one gate')
    gate=ds.find('gates/gate');symbol=next(s for s in lib.findall('symbols/symbol') if s.get('name')==gate.get('symbol'))
    result={}
    for connection in dev.findall('connects/connect'):
        if len(connection.get('pad','').split())!=1:raise ValueError('Passive pin must map to one pad')
        pin=next(p for p in symbol.findall('pin') if p.get('name')==connection.get('pin'))
        result[connection.get('pad')]=dict(gate=gate.get('name'),pin=pin.get('name'),xy=(float(pin.get('x')),float(pin.get('y'))))
    if set(result)!={'1','2'}:raise ValueError('Passive substitution requires explicitly numbered pads 1 and 2')
    return result


def prune(lib,parts):
    used={(p.get('deviceset'),p.get('device','')) for p in parts}
    available={(ds.get('name'),d.get('name','')) for ds in lib.findall('devicesets/deviceset') for d in ds.findall('devices/device')}
    if used-available:raise ValueError('Selected library does not contain every retained variant')
    symbols=set();packages=set();models=set()
    for ds in list(lib.findall('devicesets/deviceset')):
        devs=ds.find('devices')
        devs[:]=[d for d in devs if (ds.get('name'),d.get('name','')) in used]
        if not len(devs):lib.find('devicesets').remove(ds);continue
        symbols.update(g.get('symbol') for g in ds.findall('gates/gate'))
        for d in devs:
            if d.get('package'):packages.add(d.get('package'))
            models.update(m.get('package3d_urn') for m in d.findall('package3dinstances/package3dinstance'))
    for p in parts:models.update(p.get(k) for k in ('package3d_urn','override_package3d_urn') if p.get(k))
    p3=lib.find('packages3d')
    if p3 is not None:
        p3[:]=[n for n in p3 if {n.get('urn'),n.get('wip_urn')}&models]
        packages.update(p.get('name') for n in p3 for p in n.findall('packageinstances/packageinstance'))
    for section,names in [('symbols',symbols),('packages',packages)]:
        parent=lib.find(section)
        if parent is not None:parent[:]=[n for n in parent if n.get('name') in names]


def substitute(docs,selections,managed_libraries):
    docs=copy.deepcopy(docs);sch=docs['sch'].find('drawing/schematic');board=docs['brd'].find('drawing/board');changes=[]
    for spec in selections:
        ref=spec['reference'];part=next(p for p in sch.findall('parts/part') if p.get('name')==ref)
        placed=next(p for p in board.findall('elements/element') if p.get('name')==ref)
        oldlib=library(sch,part);oldset,olddev=device(oldlib,part);oldpins=pins(oldlib,oldset,olddev)
        newlib=managed_libraries[spec['library']]
        if not newlib.get('urn'):raise ValueError('Standard library lacks managed identity')
        selector=dict(deviceset=spec['deviceset'],device=spec['device'])
        newset,newdev=device(newlib,selector);newpins=pins(newlib,newset,newdev)
        models=newdev.findall('package3dinstances/package3dinstance')
        if len(models)!=1 or not models[0].get('package3d_urn'):raise ValueError('Standard passive lacks one verified model association')
        occurrences=[(s,i) for s in sch.findall('sheets/sheet') for i in s.findall('instances/instance') if i.get('part')==ref]
        if len(occurrences)!=1:raise ValueError('Passive has multiple/missing schematic instances')
        sheet,instance=occurrences[0];origin=(float(instance.get('x')),float(instance.get('y')))
        old={p:tuple(origin[k]+transformed(*v['xy'],instance.get('rot','R0'))[k] for k in (0,1)) for p,v in oldpins.items()}
        oa=math.atan2(old['2'][1]-old['1'][1],old['2'][0]-old['1'][0])
        na=math.atan2(newpins['2']['xy'][1]-newpins['1']['xy'][1],newpins['2']['xy'][0]-newpins['1']['xy'][0])
        rotation=(math.degrees(oa-na))%360
        if abs(rotation/90-round(rotation/90))>1e-7:raise ValueError('Unsupported nonorthogonal passive symbol rotation')
        rotation=round(rotation/90)*90%360;rot='R'+str(rotation)
        mid=tuple((old['1'][k]+old['2'][k])/2 for k in (0,1));localmid=tuple((newpins['1']['xy'][k]+newpins['2']['xy'][k])/2 for k in (0,1))
        offset=transformed(*localmid,rot);neworigin=(mid[0]-offset[0],mid[1]-offset[1])
        instance.set('x',number(neworigin[0]));instance.set('y',number(neworigin[1]));instance.set('rot',rot);instance.set('gate',newpins['1']['gate'])
        extensions=[]
        for pad,pin in oldpins.items():
            found=[]
            for net in sheet.findall('nets/net'):
                for segment in net.findall('segment'):
                    for link in segment.findall('pinref'):
                        if (link.get('part'),link.get('gate'),link.get('pin'))==(ref,pin['gate'],pin['pin']):found.append((net,segment,link))
            if len(found)!=1:raise ValueError('Passive terminal is absent or duplicated: '+ref+'.'+pad)
            net,segment,link=found[0];new=newpins[pad];delta=transformed(*new['xy'],rot);at=(neworigin[0]+delta[0],neworigin[1]+delta[1])
            link.set('gate',new['gate']);link.set('pin',new['pin'])
            if math.dist(old[pad],at)>1e-7:
                element(segment,'wire',x1=number(old[pad][0]),y1=number(old[pad][1]),x2=number(at[0]),y2=number(at[1]),width='0.1524',layer='91')
                extensions.append(dict(pad=pad,net=net.get('name'),before=old[pad],after=at))
        changes.append(dict(reference=ref,before=dict(library=part.get('library'),deviceset=part.get('deviceset'),device=part.get('device',''),package=placed.get('package')),
                            after=dict(library=newlib.get('name'),library_urn=newlib.get('urn'),deviceset=spec['deviceset'],device=spec['device'],package=newdev.get('package'),package3d_urn=models[0].get('package3d_urn')),
                            value=part.get('value',''),schematic_extensions=extensions))
        for node in (part,placed):
            node.set('library',newlib.get('name'));node.set('library_urn',newlib.get('urn'));node.set('package3d_urn',models[0].get('package3d_urn'));node.attrib.pop('override_package3d_urn',None)
        part.set('deviceset',spec['deviceset']);part.set('device',spec['device'])
        technologies=[t.get('name','') for t in newdev.findall('att_sets/att_set') or newdev.findall('technologies/technology')]
        selected=spec.get('technology','' if '' in technologies or not technologies else technologies[0] if len(technologies)==1 else None)
        if selected is None or technologies and selected not in technologies:raise ValueError('Standard variant technology requires an explicit valid selection')
        part.set('technology',selected)
        placed.set('package',newdev.get('package'))
    for name,lib in managed_libraries.items():
        users=[p for p in sch.findall('parts/part') if p.get('library')==lib.get('name') and p.get('library_urn')==lib.get('urn')]
        if not users:continue
        trimmed=copy.deepcopy(lib);prune(trimmed,users)
        for parent in (sch,board):
            for existing in list(parent.findall('libraries/library')):
                if (existing.get('name'),existing.get('urn',''))==(trimmed.get('name'),trimmed.get('urn','')):
                    parent.find('libraries').remove(existing)
        sch.find('libraries').append(trimmed)
        pcb=ET.Element('library',dict(trimmed.attrib))
        for tag in ('description','packages','packages3d'):
            child=trimmed.find(tag)
            if child is not None:pcb.append(copy.deepcopy(child))
        board.find('libraries').append(pcb)
    for lib in sch.findall('libraries/library'):
        users=[p for p in sch.findall('parts/part') if p.get('library')==lib.get('name') and p.get('library_urn','')==lib.get('urn','')]
        prune(lib,users)
        for bl in board.findall('libraries/library'):
            if (bl.get('name'),bl.get('urn',''))==(lib.get('name'),lib.get('urn','')):
                for tag in ('packages','packages3d'):
                    if bl.find(tag) is not None:bl.remove(bl.find(tag))
                    if lib.find(tag) is not None:bl.append(copy.deepcopy(lib.find(tag)))
    return docs,changes
