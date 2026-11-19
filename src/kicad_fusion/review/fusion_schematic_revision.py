"""Export a checked schematic revision into a retained Fusion archive.

Existing native devices and placements are retained. Added, unrotated single-unit
symbols use supported KiCad primitives and explicit package pads. Sheet wiring
is reconstructed from the checked KiCad drawing, with native pin landings as an
independent connectivity check. Unsupported geometry refuses export. The board
and all other archive documents remain unchanged; native Fusion reopening and
PCB implementation are not verified by this exporter.
"""
import argparse
from collections import Counter
import copy
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from ..emit.fusion import repack
from ..ir.fusion import FusionArchive
from ..ir.sexpr import parse, children, child, value
from ..verify.parity import parse_netlist
from .schematic_revision import sha, save, props, point, pin_map


def number(v):
    return format(float(v), '.9g')


def element(parent, tag, **attributes):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attributes.items()})


def transformed(x, y, rotation):
    """EAGLE reflects local X before rotation; sheet coordinates remain Y-up."""
    if rotation.startswith('M'): x = -x
    angle = math.radians(float(rotation.replace('M', '').replace('R', '') or 0))
    return x*math.cos(angle)-y*math.sin(angle), x*math.sin(angle)+y*math.cos(angle)


def native_devices(schematic, offset):
    result = {}
    for part in schematic.findall('parts/part'):
        lib = next(l for l in schematic.findall('libraries/library')
                   if l.get('name') == part.get('library') and l.get('urn', '') == part.get('library_urn', ''))
        ds = lib.find("devicesets/deviceset[@name='%s']" % part.get('deviceset'))
        dev = ds.find("devices/device[@name='%s']" % part.get('device', ''))
        if not dev.get('package'): continue
        for inst in schematic.findall('sheets/sheet/instances/instance'):
            if inst.get('part') != part.get('name'): continue
            gate = ds.find("gates/gate[@name='%s']" % inst.get('gate'))
            symbol = lib.find("symbols/symbol[@name='%s']" % gate.get('symbol'))
            for pin in symbol.findall('pin'):
                links = [c for c in dev.findall('connects/connect') if c.get('gate') == inst.get('gate') and c.get('pin') == pin.get('name')]
                pads = [p for c in links for p in c.get('pad').split()]
                dx, dy = transformed(float(pin.get('x')), float(pin.get('y')), inst.get('rot', 'R0'))
                landing = point((float(inst.get('x'))+dx, offset-float(inst.get('y'))-dy))
                result[(part.get('name'), inst.get('gate'), pin.get('name'))] = (landing, pads)
    return result


def add_device(schematic, lib, part, project, tree, offset):
    """Supported additions: unrotated single-unit symbols, rectangular SMD/round vias."""
    ref = part['ref']
    placed = next(s for s in children(tree, 'symbol') if props(s).get('Reference') == ref)
    if float(child(placed, 'at')[3]) != 0 or child(placed, 'mirror') is not None:
        raise ValueError('Added native symbols must be unrotated and unmirrored')
    definition = next(s for s in children(child(tree, 'lib_symbols'), 'symbol') if s[1] == value(placed, 'lib_id'))
    symbol = element(lib.find('symbols'), 'symbol', name=ref)
    pins = {}
    for body in children(definition, 'symbol'):
        for item in body[1:]:
            if not isinstance(item, list): continue
            kind = item[0]
            if kind == 'pin':
                at = child(item, 'at'); pin = str(value(item, 'number'))
                # Point pins retain the precise electrical anchor. Draw their
                # bodies explicitly because EAGLE pin lengths are enumerated.
                x,y,a = map(float, at[1:]); length = float(value(item, 'length'))
                ex,ey=x+length*math.cos(math.radians(a)),y+length*math.sin(math.radians(a))
                directions={'input':'in','output':'out','bidirectional':'io','tri_state':'hiz',
                            'passive':'pas','power_in':'pwr','power_out':'out',
                            'open_collector':'oc','open_emitter':'oe','no_connect':'nc'}
                if item[1] not in directions: raise ValueError('Unsupported pin electrical type: '+str(item[1]))
                element(symbol,'pin',name=pin,x=number(x),y=number(y),length='point',direction=directions[item[1]],visible='off',rot='R'+number(a))
                element(symbol,'wire',x1=number(x),y1=number(y),x2=number(ex),y2=number(ey),width='0.1524',layer='94')
                text=element(symbol,'text',x=number(ex),y=number(ey),size='1.27',layer='94')
                text.text=str(value(item,'name')) if str(value(item,'name')) not in ('~','') else pin
                pins[pin]=(x,y)
            elif kind in ('polyline','rectangle'):
                if kind=='polyline': points=[tuple(map(float,p[1:])) for p in children(child(item,'pts'),'xy')]
                else:
                    x1,y1=map(float,child(item,'start')[1:]); x2,y2=map(float,child(item,'end')[1:])
                    points=[(x1,y1),(x2,y1),(x2,y2),(x1,y2),(x1,y1)]
                for a,b in zip(points,points[1:]):
                    element(symbol,'wire',x1=number(a[0]),y1=number(a[1]),x2=number(b[0]),y2=number(b[1]),width='0.1524',layer='94')
            else: raise ValueError('Unsupported added symbol primitive: '+kind)
    for text, y, layer in (('>NAME',12.7,'95'),('>VALUE',10.16,'96')):
        element(symbol,'text',x='0',y=number(y),size='1.27',layer=layer).text=text
    package=element(lib.find('packages'),'package',name=ref)
    nick,name=part['footprint'].split(':',1)
    fp=parse((project/'RevisionFootprints.pretty'/(nick+'_'+name+'.kicad_mod')).read_text())
    pads={}; used=set()
    for pad in children(fp,'pad'):
        if pad[2]=='np_thru_hole': raise ValueError('NPTH package export not implemented')
        num=str(pad[1]); name=num; suffix=1
        while name in used: suffix+=1; name=num+'_'+str(suffix)
        used.add(name); pads.setdefault(num,[]).append(name)
        at=child(pad,'at'); size=child(pad,'size'); x,y=map(float,at[1:3]); w,h=map(float,size[1:3])
        attrs=dict(name=name,x=number(x),y=number(-y),rot='R'+number(-float(at[3]) if len(at)>3 else 0))
        if pad[2]=='smd' and pad[3] in ('rect','roundrect'):
            roundness=200*float(value(pad,'roundrect_rratio',0)) if pad[3]=='roundrect' else 0
            element(package,'smd',**attrs,dx=number(w),dy=number(h),layer='1',roundness=number(roundness))
        elif pad[2]=='thru_hole' and pad[3]=='circle' and abs(w-h)<1e-7:
            drill=child(pad,'drill')
            if len(drill)!=2: raise ValueError('Only round concentric drills supported')
            element(package,'pad',**attrs,drill=drill[1],diameter=number(w),shape='round')
        else: raise ValueError('Unsupported package pad: '+ref+'.'+num)
    ds=element(lib.find('devicesets'),'deviceset',name=ref,prefix=ref.rstrip('0123456789'),uservalue='yes')
    element(element(ds,'gates'),'gate',name='G$1',symbol=ref,x='0',y='0')
    dev=element(element(ds,'devices'),'device',name='',package=ref); connects=element(dev,'connects')
    for pin in pins:
        if pin not in pads: raise ValueError('Added symbol pin lacks package pad: '+ref+'.'+pin)
        element(connects,'connect',gate='G$1',pin=pin,pad=' '.join(pads[pin]))
    element(element(dev,'technologies'),'technology',name='')
    element(schematic.find('parts'),'part',name=ref,library=lib.get('name'),deviceset=ref,device='',value=part['value'])
    x,y=map(float,child(placed,'at')[1:3])
    inst=element(schematic.find('sheets/sheet/instances'),'instance',part=ref,gate='G$1',x=number(x),y=number(offset-y),smashed='yes')
    for name,layer in (('Reference','95'),('Value','96')):
        field=next(p for p in children(placed,'property') if p[1]==name)
        fx,fy=map(float,child(field,'at')[1:3])
        element(inst,'attribute',name='NAME' if name=='Reference' else 'VALUE',x=number(fx),y=number(offset-fy),size='1.27',layer=layer,align='center')
    return {(ref,'G$1',pin):(point((x+px,y-py)),[pin]) for pin,(px,py) in pins.items()}


def connected_groups(tree, terminals, power_labels=()):
    segments=[tuple(point(p[1:]) for p in children(child(w,'pts'),'xy')) for w in children(tree,'wire')]
    labels=[(point(child(l,'at')[1:]),str(l[1])) for l in children(tree,'label')]+list(power_labels)
    positions=set(p for seg in segments for p in seg)|{v[0] for v in terminals.values()}|{p for p,n in labels}
    parent={p:p for p in positions}
    def find(p):
        while parent[p]!=p: parent[p]=parent[parent[p]];p=parent[p]
        return p
    def join(a,b): parent[find(a)]=find(b)
    for a,b in segments:
        for p in positions:
            if abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]))<1e-6 and all(min(a[i],b[i])-1e-6<=p[i]<=max(a[i],b[i])+1e-6 for i in (0,1)):
                join(a,p)
    return segments,labels,find


def build(root, revision, source, output, offset):
    import json
    root=Path(root).resolve(); revision=root/revision; source=root/source; output=root/output
    for path in (revision,source,output): path.resolve().relative_to(root)
    if output.exists(): raise ValueError('Output must be new')
    output.mkdir(parents=True)
    plan=json.loads((revision/'revision-plan.json').read_bytes()); project=revision/'project'
    input_paths=[source,revision/'revision-plan.json',revision/'after.xml',project/plan['sheet']]
    input_paths.extend((project/'RevisionFootprints.pretty').glob('*.kicad_mod'))
    input_hashes={str(p):sha(p) for p in input_paths}
    revision_report=json.loads((revision/'revision-report.json').read_bytes())
    for name,digest in revision_report['outputs'].items():
        if sha(revision/name)!=digest: raise ValueError('Checked revision changed: '+name)
    tree=parse((project/plan['sheet']).read_text(encoding='utf-8-sig'))
    with FusionArchive(source) as archive:
        source_xml=archive.schematic_bytes(); board=archive.board_bytes()
    native=ET.fromstring(source_xml); sch=native.find('drawing/schematic')
    if len(sch.findall('sheets/sheet'))!=1: raise ValueError('Only single-sheet revisions supported')
    sheet=sch.find('sheets/sheet'); terminals=native_devices(sch,offset)
    physical={ref for ref,g,p in terminals}
    for part in list(sch.findall('parts/part')):
        if part.get('name') not in physical: sch.find('parts').remove(part)
    for inst in list(sheet.findall('instances/instance')):
        if inst.get('part') not in physical: sheet.find('instances').remove(inst)
    lib=element(sch.find('libraries'),'library',name='RevisionParts')
    for tag in ('packages','symbols','devicesets'): element(lib,tag)
    for part in plan['parts']:
        if part.get('footprint'): terminals.update(add_device(sch,lib,part,project,tree,offset))
    physical.update(p['ref'] for p in plan['parts'] if p.get('footprint'))
    expected={}
    for node,count in parse_netlist(revision/'after.xml').nodes.items():
        if node.ref not in physical: continue
        if count!=1: raise ValueError('Repeated physical terminal in checked netlist')
        net=None if node.net.startswith('unconnected-(') else node.net.removeprefix(plan['net_prefix'])
        expected[(node.ref,node.pin)]=net
    power_instances=[s for s in children(tree,'symbol') if props(s).get('Value') in plan.get('power_symbols',{}) and props(s).get('Reference') not in physical]
    power_pins=pin_map(tree,{props(s)['Reference'] for s in power_instances})
    def supply_landing(symbol):
        ref=props(symbol)['Reference']
        anchors=[p['at'] for key,p in power_pins.items() if key.rsplit('.',1)[0]==ref]
        if len(anchors)!=1: raise ValueError('Supply symbol requires one physical pin anchor')
        return anchors[0]
    power_labels=[(supply_landing(s),props(s)['Value']) for s in power_instances]
    segments,labels,find=connected_groups(tree,terminals,power_labels)
    names={}
    for key,(at,pads) in terminals.items():
        assigned={expected.get((key[0],pad)) for pad in pads}
        if len(assigned)!=1: raise ValueError('Native shared pin maps to different revised nets: '+str(key))
        net=next(iter(assigned))
        if net is not None: names.setdefault(find(at),set()).add(net)
    for at,net in labels: names.setdefault(find(at),set()).add(net)
    if any(len(n)>1 for n in names.values()): raise ValueError('Native pin landings disagree with revised drawing: '+str([n for n in names.values() if len(n)>1]))
    nets=sheet.find('nets');nets.clear(); groups={}; net_nodes={}
    def group(at):
        key=find(at)
        if key not in names: return None
        net=next(iter(names[key]))
        if net not in net_nodes: net_nodes[net]=element(nets,'net',name=net,**{'class':'0'})
        if key not in groups: groups[key]=element(net_nodes[net],'segment')
        return groups[key]
    actual=Counter()
    for (ref,gate,pin),(at,pads) in terminals.items():
        seg=group(at)
        if seg is None: continue
        net=next(iter(names[find(at)]))
        element(seg,'pinref',part=ref,gate=gate,pin=pin)
        for pad in pads: actual[(net,ref,pad)]+=1
    for a,b in segments:
        seg=group(a)
        if seg is None: continue
        element(seg,'wire',x1=number(a[0]),y1=number(offset-a[1]),x2=number(b[0]),y2=number(offset-b[1]),width='0.1524',layer='91')
    for at,net in labels:
        if (at,net) not in power_labels:
            element(group(at),'label',x=number(at[0]),y=number(offset-at[1]),size='1.27',layer='95')
    for junction in children(tree,'junction'):
        at=point(child(junction,'at')[1:]); seg=group(at)
        if seg is not None: element(seg,'junction',x=number(at[0]),y=number(offset-at[1]))
    for note in plan.get('notes',[]):
        element(sheet.find('plain'),'text',x=number(note['at'][0]),y=number(offset-note['at'][1]),size=number(note.get('size',1.27)),layer='97').text=note['text']
    # Standard ground glyphs are retained as supply devices in the native file.
    for symbol in power_instances:
        net=props(symbol)['Value']
        powerlib=next(l for l in sch.findall('libraries/library') if l.find("devicesets/deviceset[@name='%s']"%net) is not None)
        ds=powerlib.find("devicesets/deviceset[@name='%s']"%net)
        gate=ds.find('gates/gate'); native_symbol=powerlib.find("symbols/symbol[@name='%s']"%gate.get('symbol'))
        native_pin=native_symbol.find('pin')
        at=supply_landing(symbol); ref=props(symbol)['Reference'].replace('#','')
        element(sch.find('parts'),'part',name=ref,library=powerlib.get('name'),library_urn=powerlib.get('urn'),deviceset=net,device='',value=net)
        element(sheet.find('instances'),'instance',part=ref,gate=gate.get('name'),x=number(at[0]-float(native_pin.get('x'))),y=number(offset-at[1]-float(native_pin.get('y'))))
        seg=group(at)
        if seg is None: raise ValueError('Ground glyph has no connected segment')
        element(seg,'pinref',part=ref,gate=gate.get('name'),pin=native_pin.get('name'))
    wanted=Counter((net,ref,pin) for (ref,pin),net in expected.items() if net is not None)
    if wanted!=actual: raise ValueError('Native terminal multiset mismatch: '+str((wanted-actual,actual-wanted)))
    xml=ET.tostring(native,encoding='utf-8',xml_declaration=True)
    (output/'updated.sch').write_bytes(xml)
    report=repack(source,output/'updated.f3z',schematic=xml)
    with FusionArchive(output/'updated.f3z') as check:
        if check.board_bytes()!=board: raise ValueError('Retained Fusion board changed')
    # The existing importer refuses mixed pin-label visibility. A separate
    # presentation-only projection permits its native electrical oracle;
    # this does not qualify reopening the actual archive in Fusion.
    from ..emit.legacy_sch import convert_schematic, check_parity
    projection=copy.deepcopy(native)
    for pin in projection.findall('.//symbol/pin'): pin.set('visible','both')
    projection_path=output/'visibility-projection.sch'
    projection_path.write_bytes(ET.tostring(projection,encoding='utf-8',xml_declaration=True))
    convert_schematic(projection_path,output/'projection-check','verification')
    errors,parity=check_parity(projection_path,output/'projection-check')
    if errors: raise ValueError('Native validation projection failed: '+str(errors))
    if any(sha(name)!=digest for name,digest in input_hashes.items()): raise ValueError('Export input changed during build')
    report.update(inputs=input_hashes,
                  terminal_multiset_verified=True,physical_terminals=sum(actual.values()),
                  pcb_implementation='not_verified',fusion_native_reopen='not_verified',package_graphics='pads_only; non-copper package artwork not exported',
                  board_unchanged=True,visibility_projection_parity=parity,
                  visibility_projection_sha256=sha(projection_path),
                  outputs={name:sha(output/name) for name in ('updated.sch','updated.f3z')},
                  scope='Schematic revision only; retained board is not synchronized with new circuitry.')
    save(output/'fusion-revision-report.json',report)
    return report


def publish(root, output):
    """Expose explicitly provisional Fusion files alongside the current KiCad package."""
    import json
    from . import build as delivery, prepare, checks
    root=Path(root).resolve(); output=(root/output).resolve(); output.relative_to(root)
    report=json.loads((output/'fusion-revision-report.json').read_bytes())
    for name,digest in report['inputs'].items():
        if sha(name)!=digest: raise ValueError('Fusion export input changed')
    for name,digest in report['outputs'].items():
        if sha(output/name)!=digest: raise ValueError('Fusion export output changed')
    cfg_path=root/'review-source.json'; previous=cfg_path.read_bytes(); cfg=json.loads(previous)
    policy=json.loads(delivery.require_record(root,cfg['policy']).read_bytes())
    for role,name in (('fusion_schematic_candidate','updated.sch'),('fusion_archive_candidate','updated.f3z'),('fusion_candidate_report','fusion-revision-report.json')):
        cfg['inputs'][role]=delivery.record(root,output/name)
        if role not in policy['downloads']: policy['downloads'].append(role)
    cfg['scope']+=' Fusion candidate includes the revised schematic; native Fusion reopening is not_verified and its PCB remains the baseline.'
    save(output/'review-policy.json',policy);cfg['policy']=delivery.record(root,output/'review-policy.json')
    try:
        save(cfg_path,cfg)
        return delivery.build(root,'review-source.json',publish=True,
            prepare=lambda r,c,p,pl,publish=False:prepare.build_preparation(r,c,p,pl,publish=publish,runner=checks.kicad_runner))
    except Exception:
        cfg_path.write_bytes(previous)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('root','revision','source','out'): parser.add_argument('--'+key,required=True)
    parser.add_argument('--native-y-offset',type=float,required=True)
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    report=build(args.root,args.revision,args.source,args.out,args.native_y_offset)
    if args.publish: publish(args.root,args.out)
    print('Native schematic terminal multiset verified; Fusion reopening and PCB implementation not_verified')
    return 6


if __name__=='__main__': raise SystemExit(main())
