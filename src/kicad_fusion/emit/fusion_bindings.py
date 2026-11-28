"""Retain accepted native libraries when regenerating a returned design.

The registry pins each imported KiCad symbol definition. Geometry edits outside
the qualified mapping refuse export rather than silently dropping native managed
identity or restoring stale library geometry. Values, wires and placements remain
current instance data. Physical pad geometry is independently compared by role.
"""
import copy
import hashlib
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from ..ir.sexpr import child,children,value,dumps,parse
from ..review.fusion_schematic_revision import transformed
from .fusion_schematic import sheets
from .fusion_managed import library,device,prune
from .fusion_geometry import number


def symbol_records(root):
    result={}
    for path,tree in sheets(root):
        definitions={str(n[1]):n for n in children(child(tree,'lib_symbols'),'symbol')}
        for s in children(tree,'symbol'):
            ref=next(str(p[2]) for p in children(s,'property') if p[1]=='Reference')
            if ref in result:raise ValueError('Repeated symbol needs an explicit native binding')
            definition=definitions[str(value(s,'lib_id'))]
            result[ref]=dict(definition_sha256=hashlib.sha256(dumps(definition).encode()).hexdigest(),
                             angle=float(child(s,'at')[3]),mirror=str(value(s,'mirror','')))
    return result


def _symbol_values(root):
    """``{reference: Value}`` for every placed symbol."""
    return {next(str(p[2]) for p in children(s,'property') if p[1]=='Reference'):
            next((str(p[2]) for p in children(s,'property') if p[1]=='Value'),'')
            for _,tree in sheets(root) for s in children(tree,'symbol')}


def footprint_records(root):
    """Pin library artwork/apertures too; pad-only checks cannot prove reuse."""
    board=Path(root).with_suffix('.kicad_pcb');result={}
    for fp in children(parse(board.read_text(encoding='utf-8-sig')),'footprint'):
        ref=next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference')
        normalized=copy.deepcopy(fp);normalized[1]='native-library-binding'
        angle=float(child(fp,'at')[3]) if len(child(fp,'at'))>3 else 0
        # Placement, identity and lock state are not artwork: a part may be moved, renamed in
        # its properties or locked without the library binding changing.
        normalized[:]=[n for n in normalized if not (isinstance(n,list) and n[0] in
                       ('at','property','path','sheetname','sheetfile','units','locked')) and n!='locked']
        for pad in children(normalized,'pad'):
            at=child(pad,'at');a=float(at[3]) if len(at)>3 else 0
            at[:]=[at[0],at[1],at[2],str(round((a-angle)%360,6))]
        def clean(n):
            if not isinstance(n,list):
                try:return round(float(n),6)
                except (TypeError,ValueError):return str(n)
            return [clean(x) for x in n if not isinstance(x,list) or x[0] not in
                    ('uuid','net','pinfunction','pintype')]
        result[ref]=hashlib.sha256(json.dumps(clean(normalized),sort_keys=True).encode()).hexdigest()
    return result


def native_name(ref,names):
    """The native part a KiCad reference stands for: the same name, or -- when the owner's
    design dropped Fusion's ``U$`` style prefix (``U$4`` saved back as ``4``) -- the name after
    the ``$``, provided exactly that name exists and the original does not; and the name KiCad's
    importer gave such a part (``UNK4``)."""
    if ref in names:return ref
    # KiCad's EAGLE importer writes a reference with no letter prefix ("4") as "UNK4".
    for bare in ((ref.split('$',1)[1] if '$' in ref else None),(ref[3:] if ref.startswith('UNK') else None)):
        if bare and bare in names:return bare
    return None


def capture(root,native):
    sch=native['sch'].find('drawing/schematic')
    physical={e.get('name') for e in native['brd'].findall('drawing/board/elements/element')}
    records=symbol_records(root)
    packageless={p.get('name') for p in sch.findall('parts/part')}-physical
    aliases={r:native_name(r,physical) for r in records if not r.startswith('#')}
    aliases={r:n for r,n in aliases.items() if n is not None}
    # Packageless parts (supply symbols) keep their native name when KiCad carries it
    # (SUPPLY1 stays SUPPLY1); otherwise KiCad's #PWR symbols are bound by their net (the
    # symbol's value): within one net the parts are interchangeable and bound in sorted order,
    # across nets a #PWR is never bound to another net's supply part (sorted order over all
    # of them was, whenever the numbering interleaved two nets).
    virtual={r:r for r in records if r in packageless}
    rest=sorted(packageless-set(virtual.values()))
    native_value={p.get('name'):p.get('value') or p.get('deviceset') or '' for p in sch.findall('parts/part')}
    kicad_value=_symbol_values(root)
    pwr=sorted(r for r in records if r.startswith('#PWR') and r not in virtual)
    for net in sorted({native_value[n] for n in rest}|{kicad_value.get(r,'') for r in pwr}):
        names=[n for n in rest if native_value[n]==net];refs=[r for r in pwr if kicad_value.get(r,'')==net]
        if len(names)!=len(refs):
            raise ValueError('Supply symbols on net %s: %d native, %d in KiCad' % (net or '(no value)',len(names),len(refs)))
        virtual.update(zip(refs,names))
    if len(set(aliases.values()))!=len(aliases):raise ValueError('Two references bind the same native part')
    if set(aliases.values())!=physical or set(records)!=set(aliases)|set(virtual) or set(virtual.values())!=packageless:
        raise ValueError('Imported symbol/native reference coverage differs')
    return dict(schema_version=1,footprints=footprint_records(root),
                symbols={r:dict(v,native_reference=virtual.get(r,aliases.get(r,r))) for r,v in records.items()})


def _attribute_values(node):
    """``{name: value}`` of the attributes a part or element states (NAME/VALUE are placement
    fields, not data, and are left to the template)."""
    return {a.get('name'):a.get('value') for a in node.findall('attribute')
            if a.get('value') is not None and a.get('name') not in ('NAME','VALUE')}


def pad_key(p):
    keys=('x','y','dx','dy','drill','diameter','roundness')
    angle=float(p.get('rot','R0').replace('R',''))%180
    # KiCad may normalize square-pad rotation, so compare corners as dimensions.
    if p.tag=='pad':angle=0
    return (p.tag,p.get('layer',''),p.get('shape','round'),*[round(float(p.get(k,'0')),5) for k in keys],round(angle,5))


def restore(schematic,board,template,root,registry,pcb_report):
    current=symbol_records(root)
    if footprint_records(root)!=registry.get('footprints'):
        raise ValueError('Native footprint artwork/apertures changed; explicit library reconciliation required')
    if set(current)!=set(registry['symbols']):raise ValueError('Native library binding reference set changed')
    for ref,record in current.items():
        if record['definition_sha256']!=registry['symbols'][ref]['definition_sha256']:
            raise ValueError('Native library symbol changed; explicit reconciliation required: '+ref)
    sch=schematic.find('drawing/schematic');pcb=board.find('drawing/board')
    source=template['sch'].find('drawing/schematic');sourceboard=template['brd'].find('drawing/board')
    parts={p.get('name'):p for p in source.findall('parts/part')}
    source_elements={e.get('name'):e for e in sourceboard.findall('elements/element')}
    generated_elements={e.get('name'):e for e in pcb.findall('elements/element')}
    rows=[];renamed={};pad_maps={}
    natives={k.lstrip('#'):v['native_reference'] for k,v in registry['symbols'].items()}
    for ref,e in generated_elements.items():
        old=source_elements[natives.get(ref,ref)];olib=library(sourceboard,old);glib=library(pcb,e)
        op=next(p for p in olib.findall('packages/package') if p.get('name')==old.get('package'))
        gp=next(p for p in glib.findall('packages/package') if p.get('name')==e.get('package'))
        remaining=list(p for p in op if p.tag in ('smd','pad'));mapping={}
        for p in (p for p in gp if p.tag in ('smd','pad')):
            candidates=[q for q in remaining if pad_key(p)==pad_key(q)]
            same=[q for q in candidates if q.get('name')==p.get('name')]
            if same:candidates=same
            if len(candidates)!=1:raise ValueError('Managed/native pad geometry changed: '+ref+'.'+p.get('name'))
            q=candidates[0];mapping[p.get('name')]=q.get('name');remaining.remove(q)
        if remaining:raise ValueError('Native package pads missing from generated board: '+ref)
        pad_maps[ref]=mapping
        for key in ('library','library_urn','package','package3d_urn','override_package3d_urn'):
            e.attrib.pop(key,None)
            if old.get(key) is not None:e.set(key,old.get(key))
        # The native element's own attributes (a managed part's MPN, VENDOR, VPN, PACKAGE ...)
        # belong to the binding too: Fusion reports every one the board lacks as a consistency
        # error ("Attribute MPN of part 4 not found in board"). Carried over, moved with the part.
        # The values are the current design's, though: an attribute the generated element states
        # (an updated MPN or manufacturer) overrides the template's, which only lends placement
        # and the attributes the design does not state (LIB-5).
        dx=float(e.get('x'))-float(old.get('x'));dy=float(e.get('y'))-float(old.get('y'))
        current_values=_attribute_values(e)
        for a in list(e.findall('attribute')):e.remove(a)
        for a in old.findall('attribute'):
            a=copy.deepcopy(a)
            if a.get('x') is not None:a.set('x',number(float(a.get('x'))+dx));a.set('y',number(float(a.get('y'))+dy))
            if a.get('name') in current_values:a.set('value',current_values.pop(a.get('name')))
            e.append(a)
        for name,value in current_values.items():
            ET.SubElement(e,'attribute',name=name,value=value,display='off')
        for contact in pcb.findall('signals/signal/contactref'):
            if contact.get('element')==ref:contact.set('pad',mapping[contact.get('pad')]);contact.set('element',old.get('name'))
        if old.get('name')!=ref:renamed[ref]=old.get('name');e.set('name',old.get('name'))
        for alias in pcb_report['mechanical_pad_aliases']:
            if alias['reference']==ref:alias['native_pad']=mapping[alias['native_pad']]
    for kref,binding in registry['symbols'].items():
        ref=kref.lstrip('#');native_ref=binding['native_reference'];old=parts[native_ref]
        generated=next(p for p in sch.findall('parts/part') if p.get('name')==ref)
        glib=library(sch,generated);gds,gdev=device(glib,generated)
        olib=library(source,old);ods,odev=device(olib,old)
        if len(ods.findall('gates/gate'))!=1 or len(gds.findall('gates/gate'))!=1:
            raise ValueError('Native binding currently requires single-gate symbols')
        og=ods.find('gates/gate');gg=gds.find('gates/gate')
        osym=next(s for s in olib.findall('symbols/symbol') if s.get('name')==og.get('symbol'))
        gsym=next(s for s in glib.findall('symbols/symbol') if s.get('name')==gg.get('symbol'))
        opins={p.get('name'):p for p in osym.findall('pin')};gpins={p.get('name'):p for p in gsym.findall('pin')}
        pinmap={}
        if ref in pad_maps:
            roles={pad:(c.get('gate'),c.get('pin')) for c in odev.findall('connects/connect') for pad in c.get('pad','').split()}
            for c in gdev.findall('connects/connect'):
                targets={roles[pad_maps[ref][p]] for p in c.get('pad','').split()}
                if len(targets)!=1:raise ValueError('Generated pin joins distinct native roles')
                pinmap[(c.get('gate'),c.get('pin'))]=next(iter(targets))
        else:
            if len(opins)!=1 or len(gpins)!=1:raise ValueError('Packageless binding requires one pin')
            if (current[kref]['angle'],current[kref]['mirror'])!=(binding['angle'],binding['mirror']):
                raise ValueError('Rotated native power symbol needs explicit reconciliation')
            pinmap[(gg.get('name'),next(iter(gpins)))]=(og.get('name'),next(iter(opins)))
        instances=[i for i in sch.findall('sheets/sheet/instances/instance') if i.get('part')==ref]
        originals=[i for i in source.findall('sheets/sheet/instances/instance') if i.get('part')==native_ref]
        if len(instances)!=1 or len(originals)!=1:raise ValueError('Native binding instance coverage differs')
        inst=instances[0];oldinst=originals[0];pairs=[]
        for (_,gpin),(_,opin) in pinmap.items():
            p=gpins[gpin];q=opins[opin]
            dx,dy=transformed(float(p.get('x')),float(p.get('y')),inst.get('rot','R0'))
            pairs.append(((float(q.get('x')),float(q.get('y'))),(float(inst.get('x'))+dx,float(inst.get('y'))+dy)))
        rotations=[oldinst.get('rot','R0')]+[m+'R'+str(a) for m in ('','M') for a in (0,90,180,270)]
        fitted=(inst.get('rot','R0'),(float(inst.get('x')),float(inst.get('y')))) if not pairs else None
        for rot in rotations if pairs else []:
            p,w=pairs[0];d=transformed(*p,rot);origin=(w[0]-d[0],w[1]-d[1])
            if all(math.dist((origin[0]+transformed(*p,rot)[0],origin[1]+transformed(*p,rot)[1]),w)<2e-5 for p,w in pairs):
                fitted=rot,origin;break
        if fitted is None:raise ValueError('Native symbol pin geometry changed: '+ref)
        rot,origin=fitted;inst.set('part',native_ref);inst.set('gate',og.get('name'));inst.set('rot',rot)
        inst.set('x',number(origin[0]));inst.set('y',number(origin[1]))
        for link in sch.findall('sheets/sheet/nets/net/segment/pinref'):
            if link.get('part')==ref:
                gate,pin=pinmap[(link.get('gate'),link.get('pin'))];link.set('part',native_ref);link.set('gate',gate);link.set('pin',pin)
        replacement=copy.deepcopy(old);replacement.set('value',generated.get('value',''))
        part_values=_attribute_values(generated)
        for a in replacement.findall('attribute'):
            if a.get('name') in part_values:a.set('value',part_values.pop(a.get('name')))
        for name,value in part_values.items():ET.SubElement(replacement,'attribute',name=name,value=value)
        index=list(sch.find('parts')).index(generated);sch.find('parts').remove(generated);sch.find('parts').insert(index,replacement)
        rows.append(dict(reference=kref,native_reference=native_ref,library=old.get('library'),package3d_urn=old.get('package3d_urn')))
    # Multi-pad symbol pins expand in KiCad; the native pin is represented once.
    for segment in sch.findall('sheets/sheet/nets/net/segment'):
        seen=set()
        for link in list(segment.findall('pinref')):
            key=tuple(link.get(k) for k in ('part','gate','pin'))
            if key in seen:segment.remove(link)
            seen.add(key)
    for parent,original in ((sch,source),(pcb,sourceboard)):
        libs=parent.find('libraries');libs.clear()
        for lib in original.findall('libraries/library'):libs.append(copy.deepcopy(lib))
    return dict(references=rows,renamed_to_native=renamed,native_library_identities_preserved=True,native_models_preserved=True,
                symbol_definitions_verified=True,physical_pad_geometry_verified=True)


if __name__=='__main__':
    import argparse
    from ..roundtrip.workflow import documents
    ap=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('schematic','native','output'):ap.add_argument('--'+key,type=Path,required=True)
    args=ap.parse_args()
    try:args.output.write_text(json.dumps(capture(args.schematic,documents(args.native)),indent=2)+'\n',encoding='utf-8')
    except (ValueError,OSError,RuntimeError,KeyError,ET.ParseError) as error:
        print(json.dumps(dict(error=str(error))));raise SystemExit(2)
