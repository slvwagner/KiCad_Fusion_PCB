"""Share native symbols, package variants and devices without merging instances.

Library identity follows geometry, electrical pin declarations and pin-to-pad
mapping. Values, reference designators and placement remain instance data.
Dependency pruning and paired-cache requirements follow the source workflow
recorded in vendor/PROVENANCE.md; the equivalence classifier is implemented here.
"""
from collections import defaultdict
import copy
import hashlib
import json
import re
from ..roundtrip.policy import native_canonical


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)


def equivalent(node,ignore_name=False):
    """Unordered primitives; ordered contour edges, including arc curvature.

Only mathematical symmetries are normalized. No clearance, dimension, layer,
pin type, pin name, pad name or model association is removed from the key.
"""
    attrs=dict(node.attrib)
    if ignore_name:attrs.pop('name',None)
    if node.tag=='wire':
        a=(float(attrs['x1']),float(attrs['y1']));b=(float(attrs['x2']),float(attrs['y2']))
        if b<a:
            attrs.update(x1=attrs['x2'],y1=attrs['y2'],x2=attrs['x1'],y2=attrs['y1'])
            if 'curve' in attrs:attrs['curve']=format(-float(attrs['curve']),'.9g')
        if float(attrs.get('curve',0))==0:attrs.pop('curve',None)
    if node.tag in ('smd','pad') and re.fullmatch(r'R[-+0-9.]+',attrs.get('rot','R0')):
        angle=float(attrs.get('rot','R0')[1:])
        if node.tag=='smd':angle%=180
        elif attrs.get('shape','round')=='round':angle=0
        attrs['rot']='R'+format(angle,'.9g')
    rows=[equivalent(c) for c in node]
    if node.tag=='polygon' and rows:
        # Start vertex is arbitrary; edge order and curve direction are not.
        rows=min((rows[i:]+rows[:i] for i in range(len(rows))),key=encode)
    elif node.tag not in ('polygonoutlineobjects','polygonoutlinesegments','polygonholesegments'):
        rows=sorted(rows,key=encode)
    return [node.tag,sorted(attrs.items()),(node.text or '').strip(),rows]


def groups(nodes,hints):
    buckets=defaultdict(list)
    for node in nodes:buckets[encode(equivalent(node,True))].append(node)
    chosen={}
    for key,items in buckets.items():
        hint=min(hints.get(n.get('name'),n.get('name')) for n in items)
        name=re.sub(r'[^A-Za-z0-9_.+()\-]','_',hint) or 'Definition'
        if len(name)>55:name=name[:45]+'_'+hashlib.sha256(name.encode()).hexdigest()[:8]
        chosen[key]=name
    collisions=defaultdict(list)
    for key,name in chosen.items():collisions[name].append(key)
    for name,keys in collisions.items():
        if len(keys)>1:
            for key in keys:chosen[key]=name+'_'+hashlib.sha256(key.encode()).hexdigest()[:8]
    mapping={};definitions=[]
    for key,items in sorted(buckets.items(),key=lambda kv:chosen[kv[0]]):
        representative=copy.deepcopy(min(items,key=lambda n:n.get('name')))
        representative.set('name',chosen[key]);definitions.append(representative)
        for node in items:mapping[node.get('name')]=chosen[key]
    return mapping,definitions


def resolved(schematic,board):
    """Expand dependencies per instance; compare actual data, not just counts."""
    sch=schematic.find('drawing/schematic');pcb=board.find('drawing/board')
    library=sch.find('libraries/library');board_lib=pcb.find('libraries/library')
    symbols={n.get('name'):n for n in library.findall('symbols/symbol')}
    packages={n.get('name'):n for n in library.findall('packages/package')}
    board_packages={n.get('name'):n for n in board_lib.findall('packages/package')}
    devices={n.get('name'):n for n in library.findall('devicesets/deviceset')}
    rows={}
    for part in sch.findall('parts/part'):
        ds=devices[part.get('deviceset')]
        device=next(n for n in ds.findall('devices/device') if n.get('name','')==part.get('device',''))
        gates={g.get('name'):symbols[g.get('symbol')] for g in ds.findall('gates/gate')}
        variant=copy.deepcopy(device);variant.attrib.pop('name',None);variant.attrib.pop('package',None)
        package=packages.get(device.get('package'))
        rows[part.get('name')]=dict(symbols={k:equivalent(v,True) for k,v in gates.items()},
            package=equivalent(package,True) if package is not None else None,device=equivalent(variant))
    for placed in pcb.findall('elements/element'):
        ref=placed.get('name');package=board_packages[placed.get('package')]
        if ref not in rows or equivalent(package,True)!=rows[ref]['package']:
            raise ValueError('Paired library package mismatch: '+str(ref))
    return rows


def skeleton(document):
    result=copy.deepcopy(document)
    for parent in (result.find('drawing/schematic'),result.find('drawing/board')):
        if parent is None:continue
        parent.find('libraries').clear()
        for part in parent.findall('parts/part'):
            for key in ('deviceset','device'):part.attrib.pop(key,None)
        for part in parent.findall('elements/element'):part.attrib.pop('package',None)
    return native_canonical(result)


def consolidate(schematic,board,catalog):
    if len(schematic.findall('drawing/schematic/libraries/library'))!=1 or len(board.findall('drawing/board/libraries/library'))!=1:
        raise ValueError('Consolidation requires one generated local library, not mixed managed libraries')
    if any(d.find('.//libraries/library').get('urn') for d in (schematic,board)):
        raise ValueError('Managed library identities must be preserved, not consolidated as local definitions')
    before=resolved(schematic,board);before_docs=[skeleton(d) for d in (schematic,board)]
    sch=schematic.find('drawing/schematic');pcb=board.find('drawing/board');lib=sch.find('libraries/library')
    refs={r['reference']:r for r in catalog.get('instances',[])}
    symbol_hints={r:row['symbol'].split(':')[-1] for r,row in refs.items()}
    # the full library id (nickname:name) is the family's identity; the bare name is only its
    # display name. Two libraries' same-named parts stay two device sets even when their
    # definitions are equal -- merging them dropped the nickname (an alias needs its own rule)
    source_ids={r:row['symbol'] for r,row in refs.items()}
    package_hints={}
    for ref,row in catalog.get('devices',{}).items():
        hint=row['footprint'].split(':')[-1]
        if re.fullmatch('FP_[0-9a-f]+',hint):hint=symbol_hints.get(ref,'Package')+'_Package'
        package_hints[ref]=hint
    old_counts={s:len(lib.findall(s+'/*')) for s in ('symbols','packages','devicesets')}
    used={(p.get('deviceset'),p.get('device','')) for p in sch.findall('parts/part')}
    active=[];used_symbols=set();used_packages=set()
    for original in lib.findall('devicesets/deviceset'):
        ds=copy.deepcopy(original)
        ds.find('devices')[:]=[v for v in ds.findall('devices/device') if (ds.get('name'),v.get('name','')) in used]
        if not len(ds.find('devices')):continue
        active.append(ds);used_symbols.update(g.get('symbol') for g in ds.findall('gates/gate'))
        used_packages.update(v.get('package') for v in ds.findall('devices/device') if v.get('package'))
    symbol_map,symbols=groups([n for n in lib.findall('symbols/symbol') if n.get('name') in used_symbols],symbol_hints)
    package_map,packages=groups([n for n in lib.findall('packages/package') if n.get('name') in used_packages],package_hints)
    family_groups={};part_map={}
    for original in active:
        ds=copy.deepcopy(original)
        for gate in ds.findall('gates/gate'):gate.set('symbol',symbol_map[gate.get('symbol')])
        family=copy.deepcopy(ds);family.attrib.pop('name',None);family.remove(family.find('devices'))
        base=symbol_hints.get(original.get('name'),ds.find('gates/gate').get('symbol'))
        key=encode(dict(source_family=source_ids.get(original.get('name'),base),definition=equivalent(family)))
        if key not in family_groups:
            family_groups[key]=dict(definition=ds,base=base,variants={})
            ds.find('devices').clear()
        group=family_groups[key]
        for original_device in original.findall('devices/device'):
            device=copy.deepcopy(original_device)
            if device.get('package'):device.set('package',package_map[device.get('package')])
            device.attrib.pop('name',None);variant_key=encode(equivalent(device))
            if variant_key not in group['variants']:group['variants'][variant_key]=device
            part_map[(original.get('name'),original_device.get('name',''))]=(key,variant_key)
    family_names=defaultdict(list)
    for key,group in family_groups.items():family_names[group['base']].append(key)
    devicesets=[];resolved_names={}
    for key,group in sorted(family_groups.items()):
        name=group['base']
        if len(family_names[name])>1:name+='_'+hashlib.sha256(key.encode()).hexdigest()[:8]
        ds=group['definition'];ds.set('name',name)
        variant_names=defaultdict(list)
        for vk,v in group['variants'].items():variant_names[v.get('package','')].append(vk)
        for vk,v in sorted(group['variants'].items()):
            vn=v.get('package','')
            if len(variant_names[vn])>1:vn+='_'+hashlib.sha256(vk.encode()).hexdigest()[:8]
            v.set('name',vn);ds.find('devices').append(v);resolved_names[(key,vk)]=(name,vn)
        devicesets.append(ds)
    reference_map={}
    for part in sch.findall('parts/part'):
        ds,variant=resolved_names[part_map[(part.get('deviceset'),part.get('device',''))]]
        part.set('deviceset',ds);part.set('device',variant)
        reference_map[part.get('name')]=dict(deviceset=ds,device=variant)
    for placed in pcb.findall('elements/element'):
        placed.set('package',package_map[placed.get('package')])
    for section,definitions in [('symbols',symbols),('packages',packages),('devicesets',devicesets)]:
        parent=lib.find(section);parent[:]=definitions
    pcb.find('libraries/library/packages')[:]=[copy.deepcopy(n) for n in packages]
    if before!=resolved(schematic,board) or before_docs!=[skeleton(d) for d in (schematic,board)]:
        raise ValueError('Library sharing changed instance data or resolved component definitions')
    used_devices={(p.get('deviceset'),p.get('device','')) for p in sch.findall('parts/part')}
    defined={(d.get('name'),v.get('name','')) for d in devicesets for v in d.findall('devices/device')}
    if used_devices!=defined:raise ValueError('Unused or unresolved native device variants')
    return dict(before=old_counts,after={s:len(lib.findall(s+'/*')) for s in old_counts},
                device_variants=len(defined),references=reference_map,symbol_aliases=symbol_map,package_aliases=package_map,
                instance_data_preserved=True,resolved_definitions_preserved=True,unused_device_variants=0)
