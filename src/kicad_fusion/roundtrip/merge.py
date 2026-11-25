"""Plan and replay explicit KiCad changes against an unchanged Fusion baseline.

Adopted from the predecessor; source pins and adaptations: vendor/PROVENANCE.md.

The planner accounts for every readback finding. Only fully mapped transactions
can be applied; mixed supported/unsupported edits are never partially published.
"""
import copy,hashlib,json,math,statistics,xml.etree.ElementTree as ET
from collections import defaultdict
from .readback import semantic_board,child,children,atom,value,props,canonical,encoded
from .policy import native_canonical, validate_policy
from .via_layers import diameters as via_layer_diameters
from .overlays import PROJECTION_KINDS, normalized_fields, project_overlay, board_overlay

EPS=1e-5

def number(x):
    x=float(x)
    if not math.isfinite(x):raise ValueError('Nonfinite CAD coordinate or size')
    return format(x,'.12g')
def xy(node):return tuple(float(x) for x in node[1:3])
def normpt(p):return tuple(round(x,6) for x in p)
def angle(a,b):return (float(a)-float(b)+180)%360-180

def frame(baseline,native,policy):
    policy = validate_policy(policy)
    fps={i['summary']['reference']:i['node'] for i in baseline['items'].values() if i['summary']['kind']=='footprint'}
    elements={e.get('name'):e for e in native.findall('drawing/board/elements/element')}
    # A part the native design carries under its own name (``U$4`` saved back as ``4``,
    # emit.fusion_bindings.native_name) is the same component, compared under that name.
    from ..emit.fusion_bindings import native_name
    fps={(native_name(r,elements) or r):n for r,n in fps.items()};refs=fps.keys()&elements.keys()
    footprints = [i for i in baseline['items'].values() if i['summary']['kind']=='footprint']
    if len(fps) != len(footprints) or len(elements) != len(native.findall('drawing/board/elements/element')):
        raise ValueError('Duplicate component reference in baseline')
    if fps.keys() != elements.keys():
        raise ValueError('Native/KiCad baseline component coverage differs')
    if len(refs)<2:raise ValueError('Insufficient identities to verify the coordinate frame')
    dx=statistics.median(float(child(fps[r],'at')[1])-float(elements[r].get('x')) for r in refs);dy=statistics.median(float(child(fps[r],'at')[2])+float(elements[r].get('y')) for r in refs)
    for r in refs:
        at=child(fps[r],'at');e=elements[r];mirror='M' in e.get('rot','R0');a=float(e.get('rot','R0').split('R')[-1]);ka=float(at[3]) if len(at)>3 else 0
        if abs(float(at[1])-dx-float(e.get('x')))>EPS or abs(dy-float(at[2])-float(e.get('y')))>EPS:raise ValueError('Placement baseline differs: '+r)
        if (value(fps[r],'layer')=='B.Cu')!=mirror or abs(angle(ka,180-a if mirror else a))>1e-4:raise ValueError('Rotation baseline differs: '+r)
    nets={}
    for sig in native.findall('drawing/board/signals/signal'):
        for contact in sig.findall('contactref'):
            ref,pad=contact.get('element'),contact.get('pad');fp=fps[ref];matched=[p for p in children(fp,'pad') if atom(p[1])==pad];names={atom(child(p,'net')[-1]) for p in matched if child(p,'net')}
            if len(names)!=1:raise ValueError('Missing/split baseline pad net: '+ref+'.'+pad)
            kn=next(iter(names));previous=nets.setdefault(kn,sig.get('name'))
            if previous!=sig.get('name'):raise ValueError('Baseline merged distinct Fusion nets')
    layers = dict(policy['layers'])
    declared = {str(v.get('number')) for v in native.findall('drawing/layers/layer')}
    if set(layers.values()) - declared: raise ValueError('Mapped source layer is not declared')
    anchors=defaultdict(set)
    board=native.find('drawing/board');elements={e.get('name'):e for e in board.findall('elements/element')}
    for sig in board.findall('signals/signal'):
        name=sig.get('name')
        for w in sig.findall('wire'):
            if w.get('layer')!='19':
                for suffix in ('1','2'):anchors[name].add((float(w.get('x'+suffix)),float(w.get('y'+suffix))))
        for v in sig.findall('via'):anchors[name].add((float(v.get('x')),float(v.get('y'))))
        for contact in sig.findall('contactref'):
            e=elements[contact.get('element')];package=next((p for lib in board.findall('libraries/library') if lib.get('name')==e.get('library') and lib.get('urn','')==e.get('library_urn','') for p in lib.findall('packages/package') if p.get('name')==e.get('package')),None)
            if package is None:continue  # Minimal synthetic tests have no library.
            pad=next((p for p in package if p.tag in ('pad','smd') and p.get('name')==contact.get('pad')),None)
            if pad is not None:
                x,y=float(pad.get('x')),float(pad.get('y'));m=matrix(e.get('rot','R0'));anchors[name].add((float(e.get('x'))+m[0][0]*x+m[0][1]*y,float(e.get('y'))+m[1][0]*x+m[1][1]*y))
    via_rules={p.get('name'):p.get('value') for p in native.findall('drawing/board/designrules/param') if p.get('name','').startswith(('rvVia','rlMinVia','rlMaxVia','useDiameter'))}
    return dict(via_rules=via_rules, dx=round(dx,6),dy=round(dy,6),nets=nets,layers=layers,policy=policy,anchors={k:sorted(v) for k,v in anchors.items()})

def to_native(pt,context,name=None):
    point=(float(pt[0])-context['dx'],context['dy']-float(pt[1]))
    if name:
        matches={tuple(round(v,10) for v in a) for a in context.get('anchors',{}).get(name,[]) if max(abs(point[i]-a[i]) for i in range(2))<=2.1e-6}
        if len(matches)>1:raise ValueError('Ambiguous source vertex within KiCad integer-coordinate conversion tolerance')
        if matches:return next(iter(matches))
    return normpt(point)
def net(node,context):
    item=child(node,'net');name=atom(item[-1]) if item else ''
    if name not in context['nets']:raise ValueError('Net has no common-source mapping: '+name)
    return context['nets'][name]

def sweep(a,m,b):
    ax,ay=a;mx,my=m;bx,by=b;d=2*(ax*(my-by)+mx*(by-ay)+bx*(ay-my))
    if abs(d)<1e-12:raise ValueError('Degenerate curved track')
    cx=((ax*ax+ay*ay)*(my-by)+(mx*mx+my*my)*(by-ay)+(bx*bx+by*by)*(ay-my))/d
    cy=((ax*ax+ay*ay)*(bx-mx)+(mx*mx+my*my)*(ax-bx)+(bx*bx+by*by)*(mx-ax))/d
    start,mid,end=[math.degrees(math.atan2(y-cy,x-cx))%360 for x,y in (a,m,b)];extent=(end-start)%360
    return extent if (mid-start)%360<extent else extent-360

def wire_from(node,context):
    name=net(node,context);a=to_native(xy(child(node,'start')),context,name);b=to_native(xy(child(node,'end')),context,name);layer=value(node,'layer')
    if layer not in context['layers']:raise ValueError('Unsupported route layer: '+layer)
    out=dict(x1=number(a[0]),y1=number(a[1]),x2=number(b[0]),y2=number(b[1]),width=number(float(value(node,'width'))),layer=context['layers'][layer])
    if node[0]=='arc':out['curve']=number(sweep(a,to_native(xy(child(node,'mid')),context),b))
    return net(node,context),out

def wire_key(n,attrs):
    a=normpt((float(attrs['x1']),float(attrs['y1'])));b=normpt((float(attrs['x2']),float(attrs['y2'])));curve=round(float(attrs.get('curve',0)),5)
    if b<a:a,b,curve=b,a,-curve
    layer=str(attrs['layer'])
    return n,layer,round(float(attrs['width']),6),a,b,curve

def via_mask(node):
    tenting=child(node,'tenting')
    if tenting is None:return None
    front,back=value(tenting,'front'),value(tenting,'back')
    if front not in ('yes','no') or back!=front:
        raise ValueError('Asymmetric or inherited via tenting needs explicit native reconciliation')
    return 'off' if front=='yes' else 'on'


def via_from(node,context):
    layers=[atom(x) for x in child(node,'layers',[])[1:]]
    if layers!=['F.Cu','B.Cu'] or any(x in node for x in ('blind','micro')):raise ValueError('Blind/buried/microvia needs a qualified Fusion padstack mapping')
    pt=to_native(xy(child(node,'at')),context,net(node,context));size=float(value(node,'size'));drill=float(value(node,'drill'))
    rules = context['policy']
    if not all(math.isfinite(v) and v > 0 for v in (drill, size)): raise ValueError('Invalid via dimensions')
    if drill < rules['min_via_drill_mm'] or (size-drill)/2 + 1e-12 < rules['min_annular_ring_mm']: raise ValueError('Via violates the declared drill/annular-ring minimum')
    expected=via_layer_diameters(drill,size,context['via_rules']) if context.get('via_rules') else {'Outer':size,'Inner':size}
    if abs(expected['Outer']-size)>EPS:raise ValueError('Via outer diameter does not meet source layer rules')
    actual={'Inner':size,'B.Cu':size};ps=child(node,'padstack')
    if ps:
        if value(ps,'mode')!='front_inner_back' or any(c[0] not in ('mode','layer') for c in ps[1:]):raise ValueError('Unmapped via padstack structure')
        seen=set()
        for layer in children(ps,'layer'):
            name=atom(layer[1])
            if name not in actual or name in seen or len(layer)!=3 or layer[2][0]!='size':raise ValueError('Unmapped via padstack layer')
            seen.add(name);actual[name]=float(value(layer,'size'))
    if abs(actual['Inner']-expected['Inner'])>EPS or abs(actual['B.Cu']-expected['Outer'])>EPS:
        raise ValueError('Unequal per-layer via diameters need explicit native padstack reconciliation')
    return net(node,context),dict(x=number(pt[0]),y=number(pt[1]),drill=number(drill),diameter=number(size),extent=context['policy']['through_via_extent'],shape='round')

def via_key(n,attrs):return n,normpt((float(attrs['x']),float(attrs['y']))),round(float(attrs['drill']),6)

def plan(report,baseline_files,current_files,docs,manifest,policy):
    baseline=semantic_board(baseline_files[manifest['board']].decode('utf-8-sig'));context=frame(baseline,docs['brd'],policy);b=docs['brd'].find('drawing/board');s=docs['sch'].find('drawing/schematic');operations=[];unsupported=[];accounted=[];values={}
    wires=defaultdict(list);vias=defaultdict(list)
    for sig in b.findall('signals/signal'):
        for n in sig.findall('wire'):
            if n.get('layer') in set(context['layers'].values()):wires[wire_key(sig.get('name'),n.attrib)].append(dict(n.attrib))
        for n in sig.findall('via'):vias[via_key(sig.get('name'),n.attrib)].append(dict(n.attrib))
    consumed_wires=defaultdict(int);consumed_vias=defaultdict(int)
    for f in report['findings']:
        try:
            kind=f['kind'];details=f['details'];a=details.get('before_node');z=details.get('after_node')
            overlay=board_overlay(f)
            if overlay:
                operations.append(dict(kind=overlay,finding_id=f['id'],changed_fields=sorted(details['fields']),before_sha256=hashlib.sha256(encoded(canonical(a))).hexdigest(),after_sha256=hashlib.sha256(encoded(canonical(z))).hexdigest()))
            elif kind=='project_settings':
                changes=project_overlay(f['before'],f['after'])
                operations.append(dict(kind='projection_drc_exclusions',finding_id=f['id'],changes=changes,release_approval=False))
            elif kind=='schematic_symbol' and a and z:
                oldp,newp=props(a),props(z);ref=oldp.get('Reference')
                if not ref or ref!=newp.get('Reference'):raise ValueError('Schematic reference change requires paired identity reconciliation')
                if set(details['fields'])!={'property'} or any(oldp.get(k)!=newp.get(k) for k in oldp.keys()|newp.keys() if k!='Value'):raise ValueError('Schematic geometry or non-value fields need explicit source mapping')
                def without_value(n):
                    n=copy.deepcopy(n)
                    for field in children(n,'property'):
                        if atom(field[1])=='Value':field[2]='"<value>"'
                    return canonical(n)
                if without_value(a)!=without_value(z):raise ValueError('Value field position/style changed too; source text anchors need reconciliation')
                part=s.find("parts/part[@name='%s']"%ref);element=b.find("elements/element[@name='%s']"%ref)
                if part is None or element is None:raise ValueError('Schematic-only/new symbol requires native component mapping')
                if element.get('value','')!=oldp.get('Value','') or part.get('value','')!=oldp.get('Value',''):raise ValueError('Component value baseline differs')
                previous=values.get(ref)
                if previous and previous['after']!=newp['Value']:raise ValueError('Schematic and PCB propose different values')
                values[ref]=dict(kind='part_value',reference=ref,before=element.get('value',''),after=newp['Value'],finding_id=f['id'])
            elif kind=='object_identity':
                operations.append(dict(kind='projection_identity',before=f['before'],after=f['after'],finding_id=f['id']))
            elif kind=='coordinate_frame':
                operations.append(dict(kind='projection_translation',translation_mm=details['translation_mm'],finding_id=f['id']))
            elif kind in ('board_segment','board_arc'):
                if a is None and z is not None and (any(isinstance(n,list) and n[0] not in {'start','end','mid','width','layer','net','uuid'} for n in z[1:]) or any(not isinstance(n,list) for n in z[1:])):
                    raise ValueError('New track has unmapped flags or fields')
                if set(details.get('fields',{}))-{'start','end','mid','width','layer','net','header'}:raise ValueError('Track flags changed without a verified Fusion mapping')
                remove=[];add=[];target=None;old_attrs=None
                if a:
                    target,attrs=wire_from(a,context);key=wire_key(target,attrs);items=wires[key];index=consumed_wires[key]
                    if index>=len(items):raise ValueError('Source wire cannot be matched exactly')
                    old_attrs=items[index];remove=[old_attrs];consumed_wires[key]+=1
                if z:
                    n,attrs=wire_from(z,context)
                    if target is not None and n!=target:raise ValueError('Changing a routed net requires a paired schematic/netlist transaction')
                    target=n;merged=dict(old_attrs or {},**attrs)
                    if z[0]=='segment':merged.pop('curve',None)
                    add=[merged]
                operations.append(dict(kind='signal_wires',net=target,remove=remove,add=add,finding_id=f['id']))
            elif kind=='board_via':
                if a is None and z is not None and any(isinstance(n,list) and n[0] not in {'at','size','drill','net','layers','padstack','tenting','uuid'} for n in z[1:]):
                    raise ValueError('New via has unmapped fields')
                if set(details.get('fields',{}))-{'at','size','drill','net','layers','padstack','tenting','header'}:raise ValueError('Via mask/flags changed without a verified Fusion mapping')
                remove=[];add=[];target=None;old_attrs=None
                if a:
                    target,attrs=via_from(a,context);key=via_key(target,attrs);items=vias[key];index=consumed_vias[key]
                    if index>=len(items):raise ValueError('Source via cannot be matched exactly')
                    old_attrs=items[index];remove=[old_attrs];consumed_vias[key]+=1
                if z:
                    n,attrs=via_from(z,context)
                    if target is not None and n!=target:raise ValueError('Changing a via net requires a paired schematic/netlist transaction')
                    target=n;merged=dict(old_attrs or {},**attrs);mask=via_mask(z)
                    if mask is not None:
                        previous=merged.get('solderMask')
                        if not (mask=='on' and previous in ('on','auto')):merged['solderMask']=mask
                        merged.pop('alwaysstop',None)
                        if mask=='off':merged.pop('solderMaskOffset',None)
                    add=[merged]
                operations.append(dict(kind='signal_vias',net=target,remove=remove,add=add,finding_id=f['id']))
            elif kind=='board_footprint' and a and z:
                ref=props(a).get('Reference');newref=props(z).get('Reference');e=b.find("elements/element[@name='%s']"%ref)
                if e is None:raise ValueError('Mechanical-only footprint requires its source-hole mapping')
                fields=details['fields'];allowed={'at','layer','path','property'}
                if set(fields)-allowed:raise ValueError('Footprint pad/graphics/model/package changes require library reconciliation')
                if ref!=newref:raise ValueError('Reference rename requires paired schematic and library identity update')
                if child(a,'path')!=child(z,'path'):raise ValueError('Footprint schematic identity changed')
                oldp,newp=props(a),props(z)
                if any(oldp.get(k)!=newp.get(k) for k in oldp.keys()|newp.keys() if k!='Value'):raise ValueError('Component fields other than Value require explicit native attribute reconciliation')
                if 'property' in fields:
                    if normalized_fields(a)!=normalized_fields(z):raise ValueError('Footprint field presentation changed; preserve and reconcile text anchors')
                if oldp.get('Value')!=newp.get('Value'):
                    if e.get('value','')!=oldp.get('Value'):raise ValueError('Component value baseline differs')
                    native_part = s.find("parts/part[@name='%s']"%ref)
                    if native_part is None or native_part.get('value','') != oldp.get('Value'):
                        raise ValueError('Schematic component value baseline differs')
                    previous=values.get(ref)
                    if previous and previous['after']!=newp['Value']:raise ValueError('Schematic and PCB propose different values')
                    values[ref]=dict(kind='part_value',reference=ref,before=e.get('value',''),after=newp['Value'],finding_id=f['id'])
                aa=child(a,'at');zz=child(z,'at');newpos=to_native(xy(zz),context);ka=float(zz[3]) if len(zz)>3 else 0;mirrored=value(z,'layer')=='B.Cu';rot=(180-ka)%360 if mirrored else ka%360
                before=dict(e.attrib);after=dict(before,x=number(newpos[0]),y=number(newpos[1]),rot=('MR' if mirrored else 'R')+number(rot))
                if {'at','layer'}&set(fields) and before!=after:operations.append(dict(kind='element_pose',reference=ref,before=before,after=after,finding_id=f['id']))
            else:raise ValueError(f.get('reason') or 'This change needs a verified reverse mapping before Fusion application')
            accounted.append(f['id'])
        except (ValueError,KeyError,TypeError) as error:unsupported.append(dict(finding_id=f['id'],title=f['title'],reason=str(error)))
    operations.extend(values.values())
    return dict(schema_version=1,readback_id=report['readback_id'],context=context,operations=operations,accounted_findings=accounted,unsupported=unsupported,can_apply=not unsupported and bool(operations),source_native_sha256=hashlib.sha256(encoded(native_canonical(docs['brd']))).hexdigest(),source_schematic_sha256=hashlib.sha256(encoded(native_canonical(docs['sch']))).hexdigest())

def matrix(rot):
    mirrored='M' in rot;a=math.radians(float(rot.split('R')[-1]));c,s=math.cos(a),math.sin(a);return ((-c,s), (s,c)) if mirrored else ((c,-s),(s,c))
def transform_attributes(e,before,after):
    old,new=matrix(before.get('rot','R0')),matrix(after.get('rot','R0'))
    for attr in e.findall('attribute'):
        if attr.get('x') is None or attr.get('y') is None:continue
        v=(float(attr.get('x'))-float(before['x']),float(attr.get('y'))-float(before['y']));local=(old[0][0]*v[0]+old[1][0]*v[1],old[0][1]*v[0]+old[1][1]*v[1]);attr.set('x',number(float(after['x'])+new[0][0]*local[0]+new[0][1]*local[1]));attr.set('y',number(float(after['y'])+new[1][0]*local[0]+new[1][1]*local[1]))
        if before.get('rot','R0')!=after.get('rot','R0'):
            ar=attr.get('rot','R0');basis=matrix(ar)
            mul=lambda a,b:tuple(tuple(sum(a[i][k]*b[k][j] for k in range(2)) for j in range(2)) for i in range(2))
            inverse=tuple(zip(*old));target=mul(mul(new,inverse),basis);mirrored=target[0][0]*target[1][1]-target[0][1]*target[1][0]<0
            degrees=math.degrees(math.atan2(target[1][0],-target[0][0] if mirrored else target[0][0]))%360
            attr.set('rot',('S' if 'S' in ar else '')+('M' if mirrored else '')+'R'+number(degrees))
            if ('M' in before.get('rot','R0'))!=('M' in after.get('rot','R0')):
                pairs={str(a):str(b) for a,b in [(21,22),(22,21),(25,26),(26,25),(27,28),(28,27),(29,30),(30,29),(31,32),(32,31),(35,36),(36,35),(39,40),(40,39),(51,52),(52,51)]}
                if attr.get('layer') in pairs:attr.set('layer',pairs[attr.get('layer')])

def apply(docs,plan):
    if plan['unsupported'] or not plan['can_apply']:raise ValueError('Readback has unresolved changes; no partial merge permitted')
    if hashlib.sha256(encoded(native_canonical(docs['brd']))).hexdigest()!=plan['source_native_sha256']:raise ValueError('Fusion baseline changed; replan instead of overwriting')
    if hashlib.sha256(encoded(native_canonical(docs['sch']))).hexdigest()!=plan['source_schematic_sha256']:raise ValueError('Fusion schematic baseline changed; replan instead of overwriting')
    result=copy.deepcopy(docs);b=result['brd'].find('drawing/board')
    for op in plan['operations']:
        if op['kind'] in PROJECTION_KINDS:continue
        elif op['kind']=='element_pose':
            e=b.find("elements/element[@name='%s']"%op['reference'])
            if dict(e.attrib)!=op['before']:raise ValueError('Component changed concurrently')
            transform_attributes(e,op['before'],op['after']);e.attrib.clear();e.attrib.update(op['after'])
        elif op['kind']=='part_value':
            e=b.find("elements/element[@name='%s']"%op['reference']);part=result['sch'].find("drawing/schematic/parts/part[@name='%s']"%op['reference'])
            if e is None or part is None or e.get('value','')!=op['before']:raise ValueError('Component value changed concurrently')
            e.set('value',op['after']);part.set('value',op['after'])
            for node in (e,part):
                for attr in node.findall("attribute[@name='VALUE']"):attr.set('value',op['after'])
        elif op['kind'] in ('signal_wires','signal_vias'):
            tag='wire' if op['kind']=='signal_wires' else 'via';sig=b.find("signals/signal[@name='%s']"%op['net'])
            if sig is None:raise ValueError('Missing signal')
            for attrs in op['remove']:
                hits=[n for n in sig.findall(tag) if n.attrib==attrs]
                if not hits:raise ValueError('Route changed concurrently')
                sig.remove(hits[0])
            for attrs in op['add']:ET.SubElement(sig,tag,attrs)
        else:raise ValueError('Unknown merge operation')
    return result


def verify_copper_projection(before_text,after_text,native,policy):
    """Compare every track and via with an independent Fusion->KiCad conversion.
    Match a geometric multiset within the two-nanometre conversion envelope;
    never use DRC success as a substitute for route/dimension preservation.
    """
    def rows(text):
        board=semantic_board(text);ctx=frame(board,native,policy);out=[]
        for item in board['items'].values():
            n=item['node'];kind=n[0]
            if kind not in ('segment','arc','via'):continue
            name=net(n,ctx)
            if kind in ('segment','arc'):
                a,b=sorted((to_native(xy(child(n,'start')),ctx),to_native(xy(child(n,'end')),ctx)));vector=[*a,*b,float(value(n,'width'))]
                if kind=='arc':vector+=to_native(xy(child(n,'mid')),ctx)
                key=(kind,name,ctx['layers'][value(n,'layer')])
            else:
                vector=[*to_native(xy(child(n,'at')),ctx),float(value(n,'size')),float(value(n,'drill'))]
                key=(kind,name,tuple(atom(x) for x in child(n,'layers')[1:]),encoded(canonical(child(n,'padstack',[]))),via_mask(n))
            out.append((key,vector))
        return out
    left,right=rows(before_text),rows(after_text)
    if len(left)!=len(right):raise ValueError('Forward conversion changed the routed object count')
    pool=defaultdict(list);cell=.0001
    for key,vector in right:pool[(key,math.floor(vector[0]/cell),math.floor(vector[1]/cell))].append(vector)
    for key,vector in left:
        x,y=math.floor(vector[0]/cell),math.floor(vector[1]/cell);found=False
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                bucket=pool[(key,x+dx,y+dy)]
                for i,other in enumerate(bucket):
                    if len(vector)==len(other) and max(abs(a-b) for a,b in zip(vector,other))<=2.1e-6:
                        bucket.pop(i);found=True;break
                if found:break
            if found:break
        if not found:raise ValueError('Forward conversion changed routed copper or via geometry: '+str(key[:3]))
    return dict(passed=True,tracks_and_vias=len(left),max_allowed_conversion_error_mm=2.1e-6,via_tenting_checked=True)
