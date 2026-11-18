"""Apply an explicit added-pad connection to paired native and KiCad project copies.

The JSON plan supplies references, pad identities, symbol graphics and existing
wire join points. Existing rules, placements, pad geometry and routes are retained.
Only unassigned pads may be added to an existing supply-pad net. Native netlists
and connectivity clusters verify the addition; findings are never waived.
Currently supports single-unit, unrotated, unmirrored schematic instances and
straight schematic wires. PCB placement is measured by the pinned KiCad engine.
"""
import argparse
from collections import Counter
import copy
import json
import math
from pathlib import Path
import shutil
import uuid
import xml.etree.ElementTree as ET

from .. import env
from ..autoroute.boards import _run_worker
from ..emit.fusion import repack
from ..emit.linked_import import _run
from ..ir.sexpr import parse, dumps, child, children, Node, Q
from ..roundtrip.workflow import documents
from ..roundtrip.readback import semantic_board
from ..roundtrip.merge import frame, to_native
from ..roundtrip.policy import native_canonical
from ..verify.parity import parse_netlist
from . import build as delivery, project_links
from .playground import copy_electronics, project_entrypoints


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')


def uid(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'pad-connection:'+':'.join(map(str,parts))))


def props(node):
    return {str(p[1]):str(p[2]) for p in children(node,'property')}


def on_line(p,a,b):
    return abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]))<1e-7 and all(min(a[k],b[k])-1e-7<=p[k]<=max(a[k],b[k])+1e-7 for k in range(2))


def n(value):
    return format(float(value),'.9g')


def pin_name(plan, index, pad):
    return plan['pin']['name'] if index==0 else plan['pin']['name']+'_'+pad


def extend_native(documents_, plan, board_nets):
    """Add one explicit symbol pin, pad mapping and physically joined wire per instance."""
    sch=documents_['sch'].find('drawing/schematic');board=documents_['brd'].find('drawing/board')
    resolved={};modified=set();references={r['reference'] for r in plan['instances']}
    for item in plan['instances']:
        ref=item['reference'];part=sch.find("parts/part[@name='%s']"%ref)
        if part is None:raise ValueError('Missing native part: '+ref)
        library=next(l for l in sch.findall('libraries/library') if l.get('name')==part.get('library') and l.get('urn','')==part.get('library_urn',''))
        ds=library.find("devicesets/deviceset[@name='%s']"%part.get('deviceset'))
        device=ds.find("devices/device[@name='%s']"%part.get('device',''))
        mapping=[c for c in device.findall('connects/connect') if plan['supply_pad'] in c.get('pad','').split()]
        if len(mapping)!=1:raise ValueError('Ambiguous native supply pin: '+ref)
        supply=mapping[0];gate=supply.get('gate');symbol_name=ds.find("gates/gate[@name='%s']"%gate).get('symbol')
        symbol=library.find("symbols/symbol[@name='%s']"%symbol_name)
        for other in sch.findall('parts/part'):
            if other.get('library')==part.get('library') and other.get('deviceset')==part.get('deviceset') and other.get('name') not in references:
                raise ValueError('Shared native device also used by an unselected part: '+other.get('name'))
        key=(id(symbol),id(device))
        if key not in modified:
            if symbol.find("pin[@name='%s']"%plan['pin']['name']) is not None:raise ValueError('Added symbol pin already exists')
            existing={p for c in device.findall('connects/connect') for p in c.get('pad','').split()}
            if existing.intersection(plan['pads']):raise ValueError('Added pads already have native pin mappings')
            for index,pad in enumerate(plan['pads']):
                name=pin_name(plan,index,pad)
                ET.SubElement(symbol,'pin',dict(name=name,x=n(plan['pin']['at'][0]),y=n(plan['pin']['at'][1]),
                    length='point' if index else plan['pin']['length'],visible='off' if index else 'both',direction='pas',rot='R'+n(plan['pin']['angle'])))
                ET.SubElement(device.find('connects'),'connect',dict(gate=gate,pin=name,pad=pad))
            modified.add(key)
        matches=[(sheet,inst) for sheet in sch.findall('sheets/sheet') for inst in sheet.findall('instances/instance') if inst.get('part')==ref and inst.get('gate')==gate]
        if len(matches)!=1:raise ValueError('Ambiguous native schematic occurrence: '+ref)
        sheet,inst=matches[0]
        if inst.get('rot','R0')!='R0':raise ValueError('Rotated/mirrored schematic connection is not yet supported')
        matches=[(net,segment) for net in sheet.findall('nets/net') for segment in net.findall('segment') if any(p.get('part')==ref and p.get('gate')==gate and p.get('pin')==supply.get('pin') for p in segment.findall('pinref'))]
        if len(matches)!=1:raise ValueError('Supply pin needs one physical net segment')
        net,segment=matches[0];net_name=net.get('name');join=item['join_native'];at=[float(inst.get(k)) for k in ('x','y')]
        landing=[at[k]+plan['pin']['at'][k] for k in range(2)]
        wires=[w for w in segment.findall('wire') if not w.get('curve') and on_line(join,[float(w.get('x1')),float(w.get('y1'))],[float(w.get('x2')),float(w.get('y2'))])]
        if not wires:raise ValueError('Join is not on the existing supply wire: '+ref)
        for wire in wires:
            a=[float(wire.get('x1')),float(wire.get('y1'))];b=[float(wire.get('x2')),float(wire.get('y2'))]
            if join==a or join==b:continue
            segment.remove(wire)
            for start,end in ((a,join),(join,b)):
                attrs=dict(wire.attrib,x1=n(start[0]),y1=n(start[1]),x2=n(end[0]),y2=n(end[1]));ET.SubElement(segment,'wire',attrs)
        ET.SubElement(segment,'wire',dict(x1=n(landing[0]),y1=n(landing[1]),x2=n(join[0]),y2=n(join[1]),width=wires[0].get('width'),layer='91'))
        if not any(abs(float(j.get('x'))-join[0])<1e-7 and abs(float(j.get('y'))-join[1])<1e-7 for j in segment.findall('junction')):
            ET.SubElement(segment,'junction',dict(x=n(join[0]),y=n(join[1])))
        for index,pad in enumerate(plan['pads']):ET.SubElement(segment,'pinref',dict(part=ref,gate=gate,pin=pin_name(plan,index,pad)))
        signal=board.find("signals/signal[@name='%s']"%net_name)
        if signal is None or board_nets[ref]!=net_name:raise ValueError('Native/KiCad target supply nets differ')
        for pad in plan['pads']:
            if any(c.get('element')==ref and c.get('pad')==pad for s in board.findall('signals/signal') for c in s.findall('contactref')):raise ValueError('Added native pad is already netted')
            ET.SubElement(signal,'contactref',dict(element=ref,pad=pad))
        resolved[ref]=dict(native_at=at,native_landing=landing,native_join=join,net=net_name)
    return resolved


def extend_kicad(project, plan, resolved):
    """Retain existing symbol artwork/UUIDs; add a visible pin and stacked extra pads."""
    libraries={};added=[];references=set(resolved)
    for path in project.rglob('*.kicad_sch'):
        tree=parse(path.read_text(encoding='utf-8-sig'));changed=False;patched=set()
        for symbol in children(tree,'symbol'):
            ref=props(symbol).get('Reference')
            if ref not in references:continue
            at=child(symbol,'at');lib_id=str(child(symbol,'lib_id')[1]);unit=str(child(symbol,'unit')[1])
            if float(at[3])!=0 or child(symbol,'mirror') is not None or unit!='1':raise ValueError('Only single-unit unrotated schematic instances are supported')
            if any(str(child(s,'lib_id')[1])==lib_id and props(s).get('Reference') not in references for s in children(tree,'symbol')):raise ValueError('Unselected instance shares the modified symbol')
            library=next(s for s in children(child(tree,'lib_symbols'),'symbol') if s[1]==lib_id)
            if lib_id not in patched:
                pins=[(block,p) for block in children(library,'symbol') for p in children(block,'pin')]
                if any(str(child(p,'number')[1]) in plan['pads'] for _,p in pins):raise ValueError('Added KiCad pin already exists')
                block,template=next((b,p) for b,p in pins if str(child(p,'number')[1])==plan['supply_pad'])
                for index,pad in enumerate(plan['pads']):
                    pin=copy.deepcopy(template);pin[1]='passive';child(pin,'at')[1:]=[*map(n,plan['pin']['at']),n(plan['pin']['angle'])]
                    child(pin,'length')[1]=n({'short':2.54,'middle':5.08,'long':7.62}[plan['pin']['length']])
                    child(pin,'name')[1]=Q(pin_name(plan,index,pad));child(pin,'number')[1]=Q(pad)
                    if index:pin.append(Node(['hide','yes']))
                    block.append(pin)
                patched.add(lib_id);libraries[lib_id]=copy.deepcopy(library)
            origin=list(map(float,at[1:3]));source=resolved[ref]
            landing=[origin[0]+plan['pin']['at'][0],origin[1]-plan['pin']['at'][1]]
            join=[origin[0]+source['native_join'][0]-source['native_at'][0],origin[1]-source['native_join'][1]+source['native_at'][1]]
            wires=[w for w in children(tree,'wire') if on_line(join,*[list(map(float,p[1:3])) for p in children(child(w,'pts'),'xy')])]
            if not wires:raise ValueError('KiCad join is not on existing wire: '+ref)
            for wire in wires:
                a,b=[list(map(float,p[1:3])) for p in children(child(wire,'pts'),'xy')]
                if max(abs(join[k]-a[k]) for k in range(2))<1e-6 or max(abs(join[k]-b[k]) for k in range(2))<1e-6:continue
                tree.remove(wire)
                for index,(start,end) in enumerate(((a,join),(join,b))):
                    piece=copy.deepcopy(wire);child(piece,'pts')[1:]=[Node(['xy',*map(n,start)]),Node(['xy',*map(n,end)])]
                    child(piece,'uuid')[1]=Q(uid(ref,'split',child(wire,'uuid')[1],index));tree.append(piece)
            tree.append(Node(['wire',Node(['pts',Node(['xy',*map(n,landing)]),Node(['xy',*map(n,join)])]),copy.deepcopy(child(wires[0],'stroke')),Node(['uuid',Q(uid(ref,'wire'))])]))
            if not any(max(abs(float(child(j,'at')[k+1])-join[k]) for k in range(2))<1e-6 for j in children(tree,'junction')):
                tree.append(Node(['junction',Node(['at',*map(n,join)]),Node(['diameter','0']),Node(['color','0','0','0','0']),Node(['uuid',Q(uid(ref,'junction'))])]))
            added.append(ref);changed=True
        if changed:path.write_text(dumps(tree)+'\n',encoding='utf-8')
    if Counter(added)!=Counter(references):raise ValueError('Each selected reference must occur once')
    for lib_id,definition in libraries.items():
        lib,name=lib_id.split(':',1);path=project/(lib+'.kicad_sym')
        tree=parse(path.read_text(encoding='utf-8-sig'));old=next(s for s in children(tree,'symbol') if s[1]==name)
        definition[1]=Q(name);tree[tree.index(old)]=definition;path.write_text(dumps(tree)+'\n',encoding='utf-8')


def edit_board(board, native, plan, positions, context):
    tree=parse(board.read_text(encoding='utf-8-sig'));routes=[];nets={}
    fps={props(f)['Reference']:f for f in children(tree,'footprint')}
    for item in plan['instances']:
        ref=item['reference'];fp=fps[ref];pads={str(p[1]):p for p in children(fp,'pad')}
        net=child(pads[plan['supply_pad']],'net')
        if net is None or len(net)!=2:raise ValueError('Existing supply pad needs an inline named net')
        nets[ref]=str(net[1]);a=positions[ref+'.'+plan['pads'][0]];b=positions[ref+'.'+plan['supply_pad']]
        for index,number in enumerate(plan['pads']):
            pad=pads[number]
            if child(pad,'net') is not None:raise ValueError('Added KiCad pad is already assigned: '+ref+'.'+number)
            if math.hypot(positions[ref+'.'+number][0]-a[0],positions[ref+'.'+number][1]-a[1])>1e-6:raise ValueError('Stacked added pads must share their centre')
            pad.append(copy.deepcopy(net));pad.append(Node(['pinfunction',Q(pin_name(plan,index,number))]));pad.append(Node(['pintype',Q('passive')]))
        dx,dy=b[0]-a[0],b[1]-a[1]
        turn=[a[0]+dx,a[1]+math.copysign(abs(dx),dy)] if abs(dy)>=abs(dx) else [a[0]+math.copysign(abs(dy),dx),a[1]+dy]
        points=[a,turn,b]
        for i,(start,end) in enumerate(zip(points,points[1:])):
            if math.dist(start,end)<1e-8:continue
            track=Node(['segment',Node(['start',*map(n,start)]),Node(['end',*map(n,end)]),Node(['width',n(plan['track_width'])]),Node(['layer',Q(plan['layer'])]),copy.deepcopy(net),Node(['uuid',Q(uid(ref,'route',i))])])
            tree.append(track);routes.append({'reference':ref,'start':start,'end':end,'width':plan['track_width'],'layer':plan['layer'],'net':nets[ref]})
            x,y=to_native(start,context);u,v=to_native(end,context)
            signal=native['brd'].find("drawing/board/signals/signal[@name='%s']"%context['nets'][nets[ref]])
            ET.SubElement(signal,'wire',dict(x1=n(x),y1=n(y),x2=n(u),y2=n(v),width=n(plan['track_width']),layer=context['layers'][plan['layer']]))
    board.write_text(dumps(tree)+'\n',encoding='utf-8');return nets,routes


def align_board_net_names(board, mapping, schematic_nodes):
    """Align only complete physical net partitions; retain the original plain labels."""
    mapping={a:b for a,b in mapping.items() if a!=b}
    if not mapping:return {}
    if len(set(mapping.values()))!=len(mapping):raise ValueError('Net-name alignment would merge nets')
    settings=board.with_suffix('.kicad_pro')
    if settings.exists():
        config=json.loads(settings.read_bytes()).get('net_settings',{})
        if config.get('netclass_patterns') or config.get('netclass_assignments'):
            raise ValueError('Net-name-specific netclasses require a separate alignment review')
    if board.with_suffix('.kicad_dru').exists():raise ValueError('Custom rules require a separate net-name alignment review')
    tree=parse(board.read_text(encoding='utf-8-sig'));members={};refs=set()
    for fp in children(tree,'footprint'):
        ref=props(fp)['Reference'];refs.add(ref)
        for pad in children(fp,'pad'):
            net=child(pad,'net')
            if net:members.setdefault(str(net[-1]),Counter())[(ref,str(pad[1]))]+=1
    def names(node):
        return ({str(node[-1])} if node and node[0]=='net' else set()).union(*(names(c) for c in node if isinstance(c,list)))
    present=names(tree)
    if set(mapping.values())&present:raise ValueError('Net-name alignment would collide with an existing PCB net')
    for old,new in mapping.items():
        expected=Counter()
        for node,count in schematic_nodes.items():
            if node.net==new and node.ref in refs:expected[(node.ref,node.pin)]+=count
        if not expected or members.get(old)!=expected:raise ValueError('PCB/schematic terminal partitions differ for net alignment: '+old)
    def rename(node):
        if node[0] in ('net','net_name') and str(node[-1]) in mapping:node[-1]=Q(mapping[str(node[-1])])
        for c in node:
            if isinstance(c,list):rename(c)
    rename(tree);board.write_text(dumps(tree)+'\n',encoding='utf-8');return mapping


def copper_preserved(before_path, after_path, plan, net_names=None):
    """Compare complete retained copper multisets, with only the declared additions removed."""
    from ..verify.copper import read_copper
    references={row['reference'] for row in plan['instances']}
    added={uid(ref,'route',i) for ref in references for i in range(2)}
    def normalized(value):
        if isinstance(value,float):return round(value,6)
        if isinstance(value,(list,tuple)):return [normalized(v) for v in value]
        if isinstance(value,dict):return {k:normalized(v) for k,v in value.items()}
        return value
    def signature(path,after):
        rows=[]
        for row in read_copper(path):
            if row['kind']=='fill' or after and row.get('uuid') in added:continue
            if after and row['kind']=='pad' and row.get('reference') in references and row.get('name') in plan['pads']:row['net']=''
            if not after:row['net']=(net_names or {}).get(row['net'],row['net'])
            rows.append(json.dumps(normalized(row),sort_keys=True))
        return Counter(rows)
    if signature(before_path,False)!=signature(after_path,True):raise ValueError('Retained copper or pad geometry/net membership changed')
    return {'retained_copper_multiset_equal':True,'only_declared_pad_nets_and_tracks_added':True,'net_name_alignment':net_names or {}}


def build(root, plan_path, output, source='review-source.json'):
    root=Path(root).resolve();plan_path=Path(plan_path).resolve();output=(root/output).resolve();output.relative_to(root)
    if output.exists():raise ValueError('Connection output must be new')
    source_path=delivery.local(root,source);source=json.loads(source_path.read_bytes());plan=json.loads(plan_path.read_bytes())
    if plan.get('schema_version')!=1:raise ValueError('Connection plan schema_version must be 1')
    if env.kicad_version()!=plan['expected_version']:raise ValueError('Unexpected KiCad engine version')
    original=delivery.require_record(root,source['inputs']['board']);sch=delivery.require_record(root,source['inputs']['schematic'])
    archive=delivery.require_record(root,source['inputs'][plan['source_role']]);docs=documents(archive)
    pins={str(p):delivery.sha(p) for p in (source_path,plan_path,archive)}
    pins[str(root/'review-source.json')]=delivery.sha(root/'review-source.json')
    pins.update({str(p):delivery.sha(p) for p in original.parent.rglob('*') if p.is_file() and '.engine-profile' not in p.parts and p.suffix!='.kicad_prl'})
    context=frame(semantic_board(original.read_text(encoding='utf-8-sig')),docs['brd'],plan['return_policy'])
    measurements=_run_worker('pads',original)['pads'];positions={}
    for row in measurements:
        if row['label'] in positions:raise ValueError('Ambiguous duplicate PCB pad label')
        positions[row['label']]=[row['x'],row['y']]
    output.mkdir(parents=True);save(output/'connection-plan.json',plan);(output/'baseline-review-source.json').write_bytes(source_path.read_bytes())
    project=output/'project';copy_electronics(original.parent,project)
    board=project/original.name;root_sch=project/sch.name
    cli=env.kicad_cli()
    _run([cli,'sch','export','netlist','--format','kicadxml','-o',output/'before.xml',sch],output/'before-netlist.log')
    _run([cli,'pcb','drc','--refill-zones','--format','json','--severity-all','--all-track-errors','--schematic-parity','--exit-code-violations','-o',output/'before-drc.json',original],output/'before-drc.log')
    nets,routes=edit_board(board,docs,plan,positions,context)
    resolved=extend_native(docs,plan,{ref:context['nets'][net] for ref,net in nets.items()});extend_kicad(project,plan,resolved)
    invalidated_fills=0
    for pour in docs['brd'].findall('drawing/board/signals/signal/polygonpour'):
        for cached in pour.findall('polygonfilldetails'):pour.remove(cached);invalidated_fills+=1
    native_sch=output/'source.sch';native_board=output/'source.brd'
    for path,doc in ((native_sch,docs['sch']),(native_board,docs['brd'])):path.write_bytes(ET.tostring(doc,encoding='utf-8',xml_declaration=True))
    for old in (project/'source').glob('*.sch'):old.write_bytes(native_sch.read_bytes())
    native_out=output/'corrected.f3z';archive_report=repack(archive,native_out,schematic=native_sch.read_bytes(),board=native_board.read_bytes())
    if any(native_canonical(documents(native_out)[k])!=native_canonical(docs[k]) for k in docs):raise ValueError('Native archive readback differs')
    _run([cli,'sch','export','netlist','--format','kicadxml','-o',output/'after.xml',root_sch],output/'after-netlist.log')
    before=parse_netlist(output/'before.xml').nodes;after=parse_netlist(output/'after.xml').nodes
    from ..verify.parity import Node as Terminal
    net_names={}
    for ref,net in nets.items():
        candidates={node.net for node in before if node.ref==ref and node.pin==plan['supply_pad']}
        if len(candidates)!=1:raise ValueError('Missing baseline supply terminal')
        old=next(iter(candidates))
        if old!=net and not old.endswith('/'+net):raise ValueError('Supply net name is not a hierarchical spelling of the PCB net')
        if net in net_names and net_names[net]!=old:raise ValueError('Supply net naming is ambiguous')
        net_names[net]=old
    expected=before.copy()
    for ref,net in nets.items():
        for pad in plan['pads']:expected[Terminal(net_names[net],ref,pad)]+=1
    if expected!=after:raise ValueError('Native netlist differs beyond declared added pads')
    renamed=align_board_net_names(board,net_names,after)
    for ref,net in nets.items():resolved[ref]['pcb_net']=net_names[net]
    for route in routes:
        route['native_net']=context['nets'][route['net']];route['net']=net_names[route['net']]
    for path in original.parent.rglob('*.kicad_sch'):
        old_tree=parse(path.read_text(encoding='utf-8-sig'));new_tree=parse((project/path.relative_to(original.parent)).read_text(encoding='utf-8-sig'))
        labels=lambda tree:Counter(dumps(node) for tag in ('label','global_label','hierarchical_label') for node in children(tree,tag))
        if labels(old_tree)!=labels(new_tree):raise ValueError('Schematic labels changed during pad repair')
    # A new schematic pin must survive a future native update by full identity.
    linked=output/'linked.tmp';identity=project_links.repair(board,output/'after.xml',project,linked);linked.replace(board)
    refill=_run_worker('verify',board)
    # BOARD.Save migrates the neighbouring project JSON, adding engine defaults.
    # Restore the exact source settings before judging or packaging the candidate.
    for suffix in ('.kicad_pro','.kicad_dru'):
        old=original.with_suffix(suffix)
        if old.exists():shutil.copyfile(old,board.with_suffix(suffix))
    clusters=_run_worker('clusters',board,'members')
    for ref,net in nets.items():
        wanted={ref+'.'+pad for pad in [plan['supply_pad'],*plan['pads']]}
        if not any(wanted<=set(group) for group in clusters['members'].get(net_names[net],[])):raise ValueError('Added pads are not physically joined to supply')
    _run([cli,'pcb','drc','--format','json','--severity-all','--all-track-errors','--schematic-parity','--exit-code-violations','-o',output/'drc.json',board],output/'drc.log')
    _run([cli,'sch','erc','--format','json','--severity-all','--exit-code-violations','-o',output/'erc.json',root_sch],output/'erc.log')
    from ..emit.legacy_sch import check_parity
    errors,parity=check_parity(native_sch,project)
    if errors:raise ValueError('Updated native source parity failed: '+str(errors))
    for suffix in ('.kicad_pro','.kicad_dru'):
        old=original.with_suffix(suffix)
        if old.exists() and delivery.sha(old)!=delivery.sha(board.with_suffix(suffix)):raise ValueError('Project rules/settings changed')
    if any(delivery.sha(Path(p))!=pin for p,pin in pins.items()):raise ValueError('Connection input changed during build')
    preservation=copper_preserved(original,board,plan,renamed)
    drc=json.loads((output/'drc.json').read_bytes());erc=json.loads((output/'erc.json').read_bytes())
    before_drc=json.loads((output/'before-drc.json').read_bytes())
    def groups(document):
        return Counter(json.dumps([v['type'],v['severity'],sorted((i.get('uuid'),json.dumps(i.get('pos'),sort_keys=True)) for i in v.get('items',[]))],sort_keys=True) for v in document['violations'])
    new_groups=groups(drc)-groups(before_drc)
    if new_groups:raise ValueError('New DRC object groups require review: '+str(list(new_groups)))
    report={'schema_version':1,'inputs':pins,'engine':plan['expected_version'],'plan':plan,'board_sha256':delivery.sha(board),
            'schematic_sha256':delivery.sha(root_sch),'native_archive_sha256':delivery.sha(native_out),'added_routes':routes,
            'source_parity':parity,'netlist_only_declared_additions':True,'schematic_labels_preserved':True,'supply_net_name_alignment':renamed,'physical_connections':resolved,'clusters':clusters,
            'refill':refill,'identity':identity,'archive':archive_report,'drc':drc,'erc':erc,
            'rules_unchanged':True,'copper_preservation':preservation,'native_fill':'refresh_required','invalidated_native_fill_caches':invalidated_fills,
            'drc_comparison':{'before':dict(Counter(v['type'] for v in before_drc['violations'])),'after':dict(Counter(v['type'] for v in drc['violations'])),
                              'new_violation_object_groups':list(new_groups),'basis':'type, severity and complete located object UUID multiset; raw reports retain description and net changes'},
            'native_f8':'not_verified','fusion_application_acceptance':'not_verified','thermal_performance':'not_verified'}
    save(output/'connection-report.json',report);return report


def publish(root, output):
    """Bind the checked candidate and rebuild all affected review evidence."""
    from . import kicad_package, schematic, prepare, checks, step3d
    from .playground import _findings_report
    root=Path(root).resolve();output=(root/output).resolve();output.relative_to(root)
    report_path=output/'connection-report.json';report=json.loads(report_path.read_bytes())
    for path,pin in report['inputs'].items():
        if delivery.sha(Path(path))!=pin:raise ValueError('Connection input changed before publication')
    cfg_path=root/'review-source.json';previous=cfg_path.read_bytes();cfg=json.loads(previous)
    project=output/'project';board,sch,_=project_entrypoints(project)
    if delivery.sha(board)!=report['board_sha256'] or delivery.sha(sch)!=report['schematic_sha256']:raise ValueError('Connection candidate changed')
    old_findings=json.loads(delivery.require_record(root,cfg['inputs']['findings']).read_bytes())
    if old_findings.get('findings'):raise ValueError('Nonempty custom findings require a fresh producer before rebinding')
    old_views=json.loads(delivery.require_record(root,cfg['inputs']['views3d']).read_bytes()) if 'views3d' in cfg['inputs'] else None
    if old_views and old_views.get('source_kind')!='step_assembly':raise ValueError('This 3D source needs its own geometry rebuild')
    source_step=delivery.require_record(root,old_views['source_step']) if old_views else None
    scope='Added the explicitly reviewed exposed-pad connections. Source and KiCad terminal multisets agree; physical supply joins are verified with fresh fills. Remaining ERC, DRC and schematic-parity findings remain open. Native F8/Fusion application acceptance and thermal performance are not_verified.'
    findings=output/'findings.json';save(findings,_findings_report(delivery.sha(board),scope))
    package,_=kicad_package.build(root,project,out_zip=(output/'KiCad-project.zip').relative_to(root),doc_path=(output/'kicad-review.json').relative_to(root),
                                  source_id=cfg['review_id'],fusion_source=output/'corrected.f3z')
    for role,path in [('board',board),('schematic',sch),('findings',findings),('kicad_review',output/'kicad-review.json'),
                      ('connection_report',report_path),('connection_plan',output/'connection-plan.json'),('corrected_fusion_archive',output/'corrected.f3z'),
                      ('native_drc_report',output/'drc.json'),('previous_native_drc_report',output/'before-drc.json')]:
        cfg['inputs'][role]=delivery.record(root,path)
    cfg['inputs']['kicad_package']=package['archive'];cfg['scope']=scope
    cfg['evidence_binding']={'board_sha256':delivery.sha(board),'schematic_sha256':delivery.sha(sch)}
    policy=json.loads(delivery.require_record(root,cfg['policy']).read_bytes())
    for role in ('connection_report','connection_plan','corrected_fusion_archive','native_drc_report','previous_native_drc_report'):
        if role not in policy['downloads']:policy['downloads'].append(role)
    policy_path=output/'review-policy.json';save(policy_path,policy);cfg['policy']=delivery.record(root,policy_path)
    try:
        save(cfg_path,cfg)
        schematic.build(root,(output/'schematic').relative_to(root),source=(output/'source.sch').relative_to(root))
        if source_step:
            step3d.build(root,source_step,(output/'step-review').relative_to(root))
            view_path=output/'step-review/views3d.json';view=json.loads(view_path.read_bytes())
            view['model']['note']+=' Component placements are unchanged. STEP copper predates this electrical repair; use the PCB view for current routing.'
            save(view_path,view);cfg=json.loads(cfg_path.read_bytes());cfg['inputs']['views3d']=delivery.record(root,view_path);save(cfg_path,cfg)
        return delivery.build(root,'review-source.json',publish=True,prepare=lambda r,c,p,pl,publish=False:prepare.build_preparation(r,c,p,pl,publish=publish,runner=checks.kicad_runner))
    except Exception:
        cfg_path.write_bytes(previous)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0]);parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--plan',type=Path,required=True);parser.add_argument('--out',type=Path,required=True);parser.add_argument('--publish',action='store_true')
    parser.add_argument('--source',default='review-source.json',help='Root-relative baseline review contract; defaults to current source');args=parser.parse_args()
    try:
        result=build(args.root,args.plan,args.out,args.source)
        if args.publish:publish(args.root,args.out)
        findings=sum(len(result['drc'].get(k,[])) for k in ('violations','unconnected_items','schematic_parity'))+sum(len(s.get('violations',[])) for s in result['erc'].get('sheets',[]))
        print(json.dumps({'output':str(args.out),'findings':findings,'declared_netlist_additions_verified':True,'physical_connections_verified':True}));return 5 if findings else 6
    except (ValueError,OSError,KeyError,StopIteration,env.ConfigError) as error:print(json.dumps({'error':str(error)}));return 2


if __name__=='__main__':raise SystemExit(main())
