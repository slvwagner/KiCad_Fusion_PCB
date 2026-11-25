"""Compile supported current KiCad sheets into paired native Electronics symbols.

The engine netlist supplies terminal identities; drawn wire connectivity is
independently checked at every emitted pin. Repeated sheet instances, buses and
multi-unit parts refuse export until their native mapping is implemented.
"""
from collections import Counter
import copy
import math
import re
from pathlib import Path
import xml.etree.ElementTree as ET
from ..ir.sexpr import parse, child, children, value
from ..review.schematic_revision import props
from ..review.fusion_schematic_revision import connected_groups
from .fusion_geometry import element, graphic, text, wire, number, hidden, font_size
from ..roundtrip.policy import native_canonical


def sheets(root):
    project=Path(root).parent.resolve();seen=set();result=[]
    def walk(path):
        path=path.resolve();path.relative_to(project)
        if path in seen:raise ValueError('Repeated/cyclic schematic sheets need explicit instance mapping')
        seen.add(path);tree=parse(path.read_text(encoding='utf-8-sig'))
        for tag in ('bus','bus_entry','hierarchical_label'):
            if children(tree,tag):raise ValueError('Unsupported schematic construct: '+tag)
        if children(tree,'symbol'):result.append((path,tree))
        for sheet in children(tree,'sheet'):
            p=props(sheet);walk(path.parent/(p.get('Sheetfile') or p['Sheet file']))
    walk(Path(root))
    return result


def field_align(field):
    """Fusion text alignment for a KiCad field's ``justify`` (left/right, top/bottom)."""
    effects=child(field,'effects');just=child(effects,'justify') if effects is not None else None
    words=[str(w) for w in just[1:]] if just is not None else []
    horizontal='left' if 'left' in words else 'right' if 'right' in words else 'center'
    vertical='top' if 'top' in words else 'bottom' if 'bottom' in words else 'center'
    return 'center' if (horizontal,vertical)==('center','center') else vertical+'-'+horizontal


def transform(instance):
    at=child(instance,'at');x,y,a=map(float,at[1:4]);mirror=value(instance,'mirror')
    c,s=math.cos(math.radians(a)),math.sin(math.radians(a))
    def convert(p):
        u,v=p
        # KiCad symbol mirror x reflects library Y; mirror y reflects X.
        if mirror=='x':v=-v
        elif mirror=='y':u=-u
        elif mirror:raise ValueError('Unsupported symbol mirror')
        return (round(x+c*u-s*v,6),round(y-s*u-c*v,6))
    return convert


def build(template, root_schematic, packages, netlist, net_names, pad_aliases=()):
    result=copy.deepcopy(template);sch=result.find('drawing/schematic')
    for tag in ('libraries','parts','sheets'):
        old=sch.find(tag)
        if old is not None:old.clear()
        else:element(sch,tag)
    lib=element(sch.find('libraries'),'library',name='CurrentDesign')
    for tag in ('packages','symbols','devicesets'):element(lib,tag)
    for package in packages.values():lib.find('packages').append(copy.deepcopy(package))
    expected={}
    for net in netlist.findall('nets/net'):
        name=net.get('name')
        for node in net.findall('node'):
            key=(node.get('ref'),node.get('pin'))
            if key in expected:raise ValueError('Duplicate engine terminal')
            expected[key]=None if name.startswith('unconnected-(') else net_names[name]
    actual=Counter();components=set();landings={};supply_definitions={};supply_instances=[];annotation_references=set()
    for path,tree in sheets(root_schematic):
        title=str(value(child(tree,'title_block') or [],'title',path.stem))
        sheet=element(sch.find('sheets'),'sheet',name=title);plain=element(sheet,'plain')
        instances=element(sheet,'instances');nets=element(sheet,'nets')
        definitions={str(n[1]):n for n in children(child(tree,'lib_symbols'),'symbol')}
        terminals={};pins=[];supplies=[];annotation_pins=[]
        for placed in children(tree,'symbol'):
            ref=props(placed).get('Reference');physical=ref in packages
            if physical and ref in components:raise ValueError('Multi-unit/repeated component unsupported: '+ref)
            if physical:components.add(ref)
            unit=int(value(placed,'unit',1));definition=definitions[str(value(placed,'lib_id'))]
            trans=transform(placed);origin=tuple(map(float,child(placed,'at')[1:3]))
            local=lambda p: (trans(p)[0]-origin[0],origin[1]-trans(p)[1])
            absolute=lambda p: (trans(p)[0],-trans(p)[1])
            if not physical:
                native_reference=ref.lstrip('#')
                if not native_reference or native_reference in packages or native_reference in annotation_references:
                    raise ValueError('Native power reference collision: '+ref)
                annotation_references.add(native_reference)
                signal=props(placed).get('Value','')
                bodies=[b for b in children(definition,'symbol') if int(str(b[1]).rsplit('_',2)[1]) in (0,unit)]
                power_pins=[p for b in bodies for p in children(b,'pin')]
                if len(power_pins)!=1:raise ValueError('Package-free device requires one explicit power pin: '+ref)
                # a supply symbol's value is the short net name; the engine names the net by
                # its sheet path ('/Sheet 1/+5V' -> '+5V'), so look among the short names too
                pin=power_pins[0];short_names={v:v for v in net_names.values()}
                supply_name=net_names.get(signal) or short_names.get(signal);is_supply=supply_name is not None
                if not is_supply and pin[1] not in ('power_out','output'):raise ValueError('Unmapped package-free device: '+ref)
                device_name=supply_name if is_supply else signal
                if device_name in packages:raise ValueError('Power device name collides with physical device')
                native_pin=supply_name if is_supply else 'P'
                candidate=ET.Element('symbol',{'name':device_name})
                for body in bodies:
                    for item in body[1:]:
                        if isinstance(item,list) and item[0]!='pin':graphic(candidate,item,local,'94')
                anchor=tuple(map(float,child(pin,'at')[1:3]));landing=trans(anchor);px,py=local(anchor)
                element(candidate,'pin',name=native_pin,x=number(px),y=number(py),length='point',visible='off',direction='sup' if is_supply else 'out')
                signature=native_canonical(candidate)
                if device_name in supply_definitions:
                    if supply_definitions[device_name]!=signature:raise ValueError('Inconsistent power artwork for '+device_name)
                else:
                    supply_definitions[device_name]=signature
                    field=next((f for f in children(placed,'property') if f[1]=='Value'),None)
                    if field is not None and is_supply:
                        label_at=child(field,'at')
                        text(candidate,'>VALUE',(float(label_at[1])-origin[0],origin[1]-float(label_at[2])),font_size(field),'96')
                    lib.find('symbols').append(candidate)
                    ds=element(lib.find('devicesets'),'deviceset',name=device_name,prefix='SUPPLY' if is_supply else 'PWR',uservalue='no')
                    element(element(ds,'gates'),'gate',name='G$1',symbol=device_name,x='0',y='0')
                    dev=element(element(ds,'devices'),'device',name='')
                    element(element(dev,'technologies'),'technology',name='')
                element(sch.find('parts'),'part',name=native_reference,library='CurrentDesign',deviceset=device_name,device='',value=signal)
                instance=element(instances,'instance',part=native_reference,gate='G$1',x=number(origin[0]),y=number(-origin[1]),smashed='yes')
                for field in children(placed,'property'):
                    if field[1] not in ('Reference','Value') or (field[1]=='Reference' and hidden(field)):continue
                    at=child(field,'at')
                    element(instance,'attribute',name='NAME' if field[1]=='Reference' else 'VALUE',x=number(at[1]),y=number(-float(at[2])),size=number(font_size(field)),layer='95' if field[1]=='Reference' else '96',align='center',display='off' if hidden(field) else 'value')
                key=(native_reference,'G$1',native_pin);terminals[key]=(landing,[]);annotation_pins.append(key)
                if is_supply:supplies.append((landing,supply_name))
                supply_instances.append(dict(reference=ref,native_reference=native_reference,device=device_name,pin=native_pin,supply=is_supply,landing=landing))
                continue
            # Library geometry stays in its own frame. Rotation/mirroring is
            # instance data, otherwise rotated copies become separate symbols.
            symbol=element(lib.find('symbols'),'symbol',name=ref)
            draw=lambda p:tuple(p)
            connects=[]
            def shown(tag):
                node=child(definition,tag)
                return node is None or not ('hide' in node or value(node,'hide')=='yes')
            show_names,show_numbers=shown('pin_names'),shown('pin_numbers')
            names_node=child(definition,'pin_names')
            name_offset=float(value(names_node,'offset',0.508)) if names_node is not None else 0.508
            for body in children(definition,'symbol'):
                u,style=map(int,str(body[1]).rsplit('_',2)[1:])
                if u not in (0,unit) or style not in (0,1):continue
                for item in body[1:]:
                    if not isinstance(item,list):continue
                    if item[0]!='pin':graphic(symbol,item,draw,'94');continue
                    at=child(item,'at');p=tuple(map(float,at[1:3]));pin=str(value(item,'number'))
                    landing=trans(p)
                    if not physical:
                        name=props(placed).get('Value')
                        if name in net_names:supplies.append((landing,net_names[name]))
                        continue
                    native_pin='P'+str(len(connects)+1)
                    connects.append((native_pin,pin))
                    x,y=p
                    directions={'input':'in','output':'out','bidirectional':'io','tri_state':'hiz','passive':'pas','power_in':'pwr','power_out':'out','open_collector':'oc','open_emitter':'oe','no_connect':'nc','unspecified':'pas'}
                    directions['unconnected']='nc'
                    if item[1] not in directions:raise ValueError('Unsupported pin electrical type: '+str(item[1]))
                    element(symbol,'pin',name=native_pin,x=number(x),y=number(y),length='point',visible='off',direction=directions[item[1]])
                    a=math.radians(float(at[3]));length=float(value(item,'length'));end=(p[0]+length*math.cos(a),p[1]+length*math.sin(a))
                    wire(symbol,p,end,.1524,'94')
                    if 'hide' not in item and value(item,'hide')!='yes':
                        # Number beside the pin line, name just inside the body end, both turned
                        # with the pin; each only when KiCad shows it (symbol-wide pin_numbers /
                        # pin_names hide, per-pin hide).
                        dx,dy=round(math.cos(a)),round(math.sin(a));vertical=dx==0
                        rot=90 if vertical else 0
                        if show_numbers:
                            mid=((p[0]+end[0])/2,(p[1]+end[1])/2)
                            off=(-.4,0) if vertical else (0,.4)
                            text(symbol,pin,(mid[0]+off[0],mid[1]+off[1]),.8,'94',rot,align='bottom-center')
                        pname=str(value(item,'name'))
                        if show_names and pname not in ('~','',pin):
                            at_name=(end[0]+dx*name_offset,end[1]+dy*name_offset)
                            forward=(dx>0) if not vertical else (dy>0)
                            text(symbol,pname,at_name,.8,'94',rot,align='center-left' if forward else 'center-right')
                    key=(ref,'G$1',native_pin);terminals[key]=(landing,[pin]);pins.append((key,pin))
                    landings[ref+'.'+pin]=landing
            if physical:
                # Reusable symbols need editable instance labels. Their defaults
                # belong to the symbol; actual placed field positions below are
                # attributes of each occurrence, never literal reference text.
                ys=[float(n.get(k)) for n in symbol.iter() for k in ('y','y1','y2') if n.get(k) is not None]
                for label,y in [('>NAME',max(ys,default=0)+2.54),('>VALUE',min(ys,default=0)-2.54)]:
                    if not any(t.text==label for t in symbol.findall('text')):
                        text(symbol,label,(0,y),1.27,'95' if label=='>NAME' else '96')
                prefix=re.match(r'[^0-9]+',ref)
                ds=element(lib.find('devicesets'),'deviceset',name=ref,prefix=prefix.group() if prefix else 'U',uservalue='yes')
                element(element(ds,'gates'),'gate',name='G$1',symbol=ref,x='0',y='0')
                dev=element(element(ds,'devices'),'device',name='',package=ref);links=element(dev,'connects')
                pad_names={p.get('name') for p in packages[ref] if p.tag in ('pad','smd')}
                for native_pin,pin in connects:
                    if pin not in pad_names:raise ValueError('Schematic pin has no native package pad: '+ref+'.'+pin)
                    aliases=[a['native_pad'] for a in pad_aliases if a['reference']==ref and a['kicad_pad']==pin]
                    element(links,'connect',gate='G$1',pin=native_pin,pad=' '.join([pin,*aliases]))
                element(element(dev,'technologies'),'technology',name='')
                element(sch.find('parts'),'part',name=ref,library='CurrentDesign',deviceset=ref,device='',value='' if props(placed).get('Value','') == '~' else props(placed).get('Value',''))
                angle=float(child(placed,'at')[3]);mirror=value(placed,'mirror')
                rotation=('MR' if mirror else 'R')+number((angle+(180 if mirror=='x' else 0))%360)
                instance=element(instances,'instance',part=ref,gate='G$1',x=number(origin[0]),y=number(-origin[1]),rot=rotation,smashed='yes')
            for field in children(placed,'property'):
                if str(field[1]) not in ('Reference','Value'):continue
                at=child(field,'at');a=float(at[3]) if len(at)>3 else 0
                # KiCad stores a field's angle in the symbol's frame and draws it readable
                # (horizontal or vertical) after the symbol's own rotation: a 90 degree field on a
                # 270 degree symbol is horizontal. Fusion's attribute angle is absolute.
                shown=(a+float(child(placed,'at')[3]))%180
                element(instance,'attribute',name='NAME' if field[1]=='Reference' else 'VALUE',
                        x=number(at[1]),y=number(-float(at[2])),size=number(font_size(field)),
                        layer='95' if field[1]=='Reference' else '96',rot='R'+number(shown),
                        align=field_align(field),display='off' if hidden(field) else 'value')
        for note in children(tree,'text'):graphic(plain,note,lambda p:(p[0],-p[1]),'97')
        for marker in children(tree,'no_connect'):
            x,y=map(float,child(marker,'at')[1:3])
            for sign in (-1,1):wire(plain,(x-.635,-y-sign*.635),(x+.635,-y+sign*.635),.1524,'94')
        global_labels=[(tuple(map(float,child(n,'at')[1:3])),str(n[1])) for n in children(tree,'global_label')]
        segments,labels,find=connected_groups(tree,terminals,supplies+global_labels)
        groups={};names={};net_nodes={}
        for key,pin in pins:
            name=expected.get((key[0],pin))
            if name is not None:names.setdefault(find(terminals[key][0]),set()).add(name)
        for at,name in labels:
            candidates={v for k,v in net_names.items() if k==name or k.endswith('/'+name)}|({name} if name in net_names.values() else set())
            if len(candidates)!=1:raise ValueError('Ambiguous/unresolved drawn net label: '+name)
            names.setdefault(find(at),set()).update(candidates)
        if any(len(n)!=1 for n in names.values()):raise ValueError('Drawn wires join distinct engine nets')
        def segment(at):
            key=find(at)
            if key not in names:return None
            name=next(iter(names[key]))
            if name not in net_nodes:net_nodes[name]=element(nets,'net',name=name,**{'class':'0'})
            if key not in groups:groups[key]=element(net_nodes[name],'segment')
            return groups[key]
        for key,pin in pins:
            at=terminals[key][0];seg=segment(at);name=next(iter(names[find(at)])) if find(at) in names else None
            if name!=expected.get((key[0],pin)):raise ValueError('Pin landing differs from engine: '+str(key))
            if seg is not None:
                element(seg,'pinref',part=key[0],gate=key[1],pin=key[2]);actual[(name,key[0],pin)]+=1
        for key in annotation_pins:
            seg=segment(terminals[key][0])
            if seg is None:raise ValueError('Power device has no connected net: '+key[0])
            element(seg,'pinref',part=key[0],gate=key[1],pin=key[2])
        for a,b in segments:
            seg=segment(a)
            if seg is None:raise ValueError('Unassigned drawn wire needs explicit mapping')
            wire(seg,(a[0],-a[1]),(b[0],-b[1]),.1524,'91')
        # a label keeps its KiCad orientation (a vertical label stays vertical, not stacked)
        label_angles={(tuple(map(float,child(n,'at')[1:3])),str(n[1])):float(child(n,'at')[3]) if len(child(n,'at'))>3 else 0.0
                      for n in children(tree,'label')}
        for at,name in labels:
            if (at,name) not in supplies:
                angle=label_angles.get((tuple(map(float,at)),name),0.0)
                element(segment(at),'label',x=number(at[0]),y=number(-at[1]),size='1.27',layer='95',rot='R'+number(angle%360))
        for junction in children(tree,'junction'):
            at=tuple(map(float,child(junction,'at')[1:3]));seg=segment(at)
            if seg is not None:element(seg,'junction',x=number(at[0]),y=number(-at[1]))
    wanted=Counter((name,ref,pin) for (ref,pin),name in expected.items() if ref in packages and name is not None)
    if actual!=wanted:raise ValueError('Native schematic terminal multiset differs from engine')
    if components!=set(packages):raise ValueError('Native schematic/board component coverage differs')
    return result,dict(components=len(components),connected_terminals=sum(actual.values()),terminal_multiset_verified=True,pin_landings=landings,power_devices=sorted(supply_definitions),power_instances=supply_instances)
