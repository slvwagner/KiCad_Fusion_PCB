"""Loss-aware, baseline-bound readback of saved KiCad review workspaces.

Adopted from the predecessor; source pins and adaptations: vendor/PROVENANCE.md.

Every project file is inventoried. Unsupported design changes remain visible and
block automatic application; they are never silently dropped from an intake.
"""
from pathlib import Path
from collections import Counter
import copy,hashlib,json,math,re,zipfile
from ..review.kicad_review import inspect_archive, safe_member
from .tokens import parse_sexpr

SCHEMA=1
RUNTIME_SUFFIXES={'.kicad_prl','.lck','.bak','.tmp'}
BOARD_ITEMS={'footprint','segment','arc','via','zone','gr_text','gr_text_box','gr_line','gr_arc','gr_circle','gr_rect','gr_poly','dimension','group','image','target','gr_curve','rule_area'}
SCHEMATIC_ITEMS={'symbol','wire','bus','bus_entry','junction','no_connect','label','global_label','hierarchical_label','text','text_box','polyline','rectangle','circle','arc','image','sheet','group','rule_area'}

def sha(data):return hashlib.sha256(data).hexdigest()
def atom(x):
    if isinstance(x,str) and x.startswith('"'):return json.loads(x)
    return x

def children(n,key):return [x for x in n[1:] if isinstance(x,list) and x and x[0]==key]
def child(n,key,default=None):return next(iter(children(n,key)),default)
def value(n,key,default=''):
    c=child(n,key);return atom(c[1]) if c and len(c)>1 else default

def props(n):return {atom(x[1]):atom(x[2]) for x in children(n,'property')}
def canonical(n):
    if not isinstance(n,list):
        if isinstance(n,str) and not n.startswith('"'):
            try:
                number = float(n)
            except ValueError:
                pass
            else:
                if not math.isfinite(number): raise ValueError('Nonfinite number')
                return round(number, 9)
        return atom(n)
    # Child order is immaterial except actual vertex/point order, layer stack,
    # text runs, pin lists and transformations. Never sort geometry sequences.
    out=[canonical(x) for x in n]
    if n and n[0] not in ('pts','xy','xyz','layers','polygon','filled_polygon','points','bezier','pins') and len(n)>1:
        out=[canonical(x) for x in n if not isinstance(x,list)]+sorted([canonical(x) for x in n if isinstance(x,list)],key=lambda x:json.dumps(x,sort_keys=True))
    return out

def encoded(obj):return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def identity(n):return value(n,'uuid') or 'content:'+sha(encoded(canonical(n)))
def strip_children(n,keys):return [x for x in n if not(isinstance(x,list) and x and x[0] in keys)]
def named_net(n):
    c=child(n,'net')
    if not c:return ''
    return atom(c[-1])

def semantic_board(text):
    tree=parse_sexpr(text)
    if tree[0]!='kicad_pcb':raise ValueError('Expected a KiCad PCB')
    net_codes = {}
    for n in children(tree, 'net'):
        if len(n) != 3 or n[1] in net_codes:
            raise ValueError('Invalid or duplicate net declaration')
        net_codes[n[1]] = atom(n[2])
    net_names = set(net_codes.values()) - {''}
    def resolve_nets(n):
        if not isinstance(n, list): return
        if n and n[0] == 'net':
            if len(n) == 2 and not n[1].startswith('"'):
                if n[1] not in net_codes: raise ValueError('Undeclared net code')
                n[:] = ['net', json.dumps(net_codes[n[1]])]
            elif len(n) == 3:
                if n[1] not in net_codes or atom(n[2]) != net_codes[n[1]]:
                    raise ValueError('Pad net code/name mismatch')
                n[:] = ['net', json.dumps(atom(n[2]))]
            if len(n) == 2:
                name = atom(n[1])
                if name: net_names.add(name)
            return
        for item in n[1:]: resolve_nets(item)
    for n in tree[1:]:
        if isinstance(n, list) and n[0] != 'net': resolve_nets(n)
    items={}
    for n in tree[1:]:
        if not isinstance(n,list) or n[0] not in BOARD_ITEMS:continue
        key=identity(n)
        if key in items:raise ValueError('Duplicate KiCad object UUID')
        summary={'kind':n[0],'uuid':key}
        if n[0]=='footprint':
            p=props(n);summary.update(reference=p.get('Reference',''),value=p.get('Value',''),library_id=atom(n[1]),position=canonical(child(n,'at',[])),side=value(n,'layer'),properties=p)
        else:summary.update(net=named_net(n),layer=value(n,'layer'),position=canonical(child(n,'at',child(n,'start',[]))))
        items[key]={'summary':summary,'node':n,'semantic':canonical(n)}
    metadata=[n for n in tree[1:] if not(isinstance(n,list) and n[0] in BOARD_ITEMS|{'generator','generator_version','version','net','embedded_fonts'})]
    return dict(tree=tree,items=items,metadata=canonical(['board_metadata',*metadata,
                ['net_names', *[json.dumps(n) for n in sorted(net_names)]]]))

def changed_fields(a,b):
    fields={}
    keys=set(k[0] for n in (a,b) for k in n[1:] if isinstance(k,list) and k)
    for key in sorted(keys):
        aa=canonical([key,*children(a,key)]);bb=canonical([key,*children(b,key)])
        if aa!=bb:fields[key]={'before':aa,'after':bb}
    aa=[x for x in a if not isinstance(x,list)];bb=[x for x in b if not isinstance(x,list)]
    if aa!=bb:fields['header']={'before':aa,'after':bb}
    return fields

def finding(kind,label,before=None,after=None,*,supported=False,reason='',file=None,details=None):
    data=dict(kind=kind,title=label,before=before,after=after,supported=supported,reason=reason,file=file,details=details or {})
    data['id']=sha(encoded(data))[:24];return data

def board_translation(old,new):
    """Recognize a changed projection frame from the complete board outline."""
    deltas=[]
    for key,item in old['items'].items():
        if item['summary'].get('layer')!='Edge.Cuts':continue
        other=new['items'].get(key)
        if not other or item['summary']['kind']!=other['summary']['kind']:return None
        for tag in ('start','end','mid','center'):
            a,b=child(item['node'],tag),child(other['node'],tag)
            if a is None and b is None:continue
            if not a or not b:return None
            deltas.append((round(float(b[1])-float(a[1]),6),round(float(b[2])-float(a[2]),6)))
    if len(deltas)<3 or len(set(deltas))!=1 or deltas[0]==(0,0):return None
    if {k for k,v in old['items'].items() if v['summary'].get('layer')=='Edge.Cuts'}!={k for k,v in new['items'].items() if v['summary'].get('layer')=='Edge.Cuts'}:return None
    return deltas[0]

def unshift_board(board,delta):
    tree=copy.deepcopy(board['tree']);dx,dy=delta
    def point(node):
        node[1]=format(round(float(node[1])-dx,6),'.12g');node[2]=format(round(float(node[2])-dy,6),'.12g')
    def nested(n):
        if isinstance(n,list):
            if n and n[0] in ('xy','start','end','mid','center','at') and len(n)>2 and all(isinstance(v,str) for v in n[1:3]):point(n)
            else:
                for x in n[1:]:nested(x)
    for item in tree[1:]:
        if not isinstance(item,list) or item[0] not in BOARD_ITEMS:continue
        if item[0]=='footprint':
            at=child(item,'at')
            if at:point(at)
            # Footprint rule-area polygons are serialized in board coordinates.
            # Pads/text remain footprint-local and must not be shifted here.
            for zone in children(item,'zone'):nested(zone)
        else:nested(item)
    # Parse-free equivalent of semantic_board, retaining raw nodes for adapters.
    result=copy.deepcopy(board);result['tree']=tree
    indexed={identity(n):n for n in tree[1:] if isinstance(n,list) and n[0] in BOARD_ITEMS}
    for key,item in result['items'].items():item['node']=indexed[key];item['semantic']=canonical(indexed[key]);item['summary']['position']=canonical(child(indexed[key],'at',child(indexed[key],'start',[])))
    return result

def compare_board(before,after,filename):
    old,new=semantic_board(before),semantic_board(after);rows=[]
    delta=board_translation(old,new)
    if delta:
        new=unshift_board(new,delta);rows.append(finding('coordinate_frame','Whole-board coordinate shift',{'offset_mm':[0,0]},{'offset_mm':list(delta)},supported=True,file=filename,details={'translation_mm':list(delta),'rule':'Complete board-outline translation establishes a projection change; all other geometry is still compared after compensation.'}))
    removed=old['items'].keys()-new['items'].keys();added=new['items'].keys()-old['items'].keys();reidentified=set()
    buckets={}
    for key in sorted(removed):
        n=old['items'][key]['node']
        if n[0] in ('segment','arc','via','gr_line','gr_arc','gr_circle','gr_rect','gr_text','gr_poly'):
            buckets.setdefault(encoded(canonical(strip_children(n,{'uuid'}))),[]).append(key)
    for key in sorted(added):
        n=new['items'][key]['node'];matches=buckets.get(encoded(canonical(strip_children(n,{'uuid'}))),[])
        if matches:
            previous=matches.pop();reidentified.update((previous,key));rows.append(finding('object_identity','Unchanged '+n[0]+' received a new KiCad UUID',{'uuid':previous},{'uuid':key},supported=True,file=filename,details={'geometry_unchanged':True,'before_node':old['items'][previous]['node'],'after_node':n}))
    for key in sorted(old['items'].keys()|new['items'].keys()):
        if key in reidentified:continue
        a,b=old['items'].get(key),new['items'].get(key)
        if a and b and a['semantic']==b['semantic']:continue
        summary=(b or a)['summary'];kind=summary['kind'];label=summary.get('reference') or summary.get('net') or key[:10]
        operation='added' if a is None else 'removed' if b is None else 'modified'
        fields=changed_fields(a['node'],b['node']) if a and b else {}
        supported=kind in ('segment','arc','via') or (kind=='footprint' and a and b and set(fields)<={'at','layer','property','path','sheetname','sheetfile','units'})
        if kind=='zone':supported=True
        rows.append(finding('board_'+kind,f'{kind} {label}: {operation}',a['summary'] if a else None,b['summary'] if b else None,supported=bool(supported),file=filename,details={'object_id':key,'operation':operation,'fields':fields,'before_node':a['node'] if a else None,'after_node':b['node'] if b else None}))
    if old['metadata']!=new['metadata']:
        rows.append(finding('board_settings','Board layers, stack or fabrication settings changed',old['metadata'],new['metadata'],file=filename,reason='Settings require an explicit Fusion mapping and validation.'))
    return rows

def compare_schematic(before,after,filename):
    a,b=parse_sexpr(before),parse_sexpr(after)
    def objects(tree):
        if tree[0] != 'kicad_sch': raise ValueError('Expected a KiCad schematic')
        nodes = [n for n in tree[1:] if isinstance(n,list) and n[0] in SCHEMATIC_ITEMS]
        result = {identity(n):n for n in nodes}
        if len(result) != len(nodes): raise ValueError('Duplicate schematic object identity')
        return result
    aa,bb=objects(a),objects(b);rows=[]
    for key in sorted(aa.keys()|bb.keys()):
        x,y=aa.get(key),bb.get(key)
        if x and y and canonical(x)==canonical(y):continue
        n=y or x;p=props(n);fields=changed_fields(x,y) if x and y else {};op='added' if x is None else 'removed' if y is None else 'modified';label=p.get('Reference') or (atom(n[1]) if len(n)>1 and isinstance(n[1],str) else key[:10]);kind=n[0]
        rows.append(finding('schematic_'+kind,f'{kind} {label}: {op}',canonical(x) if x else None,canonical(y) if y else None,file=filename,details={'object_id':key,'operation':op,'fields':fields,'before_node':x,'after_node':y}))
    def metadata(t):return canonical(['metadata',*[n for n in t[1:] if not(isinstance(n,list) and n[0] in SCHEMATIC_ITEMS|{'version','generator','generator_version','embedded_fonts'})]])
    if metadata(a)!=metadata(b):rows.append(finding('schematic_metadata','Schematic symbols, hierarchy or sheet settings changed',metadata(a),metadata(b),file=filename))
    return rows

def runtime_file(name):
    p=Path(name)
    return p.suffix in RUNTIME_SUFFIXES or p.name.startswith(('~','_autosave-')) or any(x.endswith('-backups') or x in ('.git','__pycache__','.history') for x in p.parts)

def read_workspace(folder):
    folder=folder.resolve();files={};runtime=[]
    for p in sorted(folder.rglob('*')):
        if p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()):raise ValueError('Link in KiCad workspace; intake cancelled')
        try:p.resolve().relative_to(folder)
        except ValueError:raise ValueError('Workspace entry escapes its directory; intake cancelled')
        if not p.is_file():continue
        name=p.relative_to(folder).as_posix();safe_member(name)
        if runtime_file(name):runtime.append(name);continue
        data=p.read_bytes()
        if len(data)>150_000_000:raise ValueError('Workspace file exceeds intake limit: '+name)
        files[name]=data
    if sum(map(len,files.values()))>500_000_000:raise ValueError('Workspace exceeds intake limit')
    return files,runtime

def project_changes(before,after):
    profile = {}  # No project or engine defaults are silently exempted.
    changes=[]
    def walk(a,b,path=''):
        if isinstance(a,dict) and isinstance(b,dict):
            for key in sorted(a.keys()|b.keys()):
                name=path+'/'+key
                if key not in a:
                    if name in profile and profile[name]==b[key]:continue
                    changes.append(dict(path=name,before=None,after=b[key]))
                elif key not in b:changes.append(dict(path=name,before=a[key],after=None))
                else:walk(a[key],b[key],name)
        elif a!=b:changes.append(dict(path=path,before=a,after=b))
    walk(before,after);return changes

def inspect(archive,folder):
    archive_hash = sha(Path(archive).read_bytes())
    manifest,prefix=inspect_archive(archive)
    with zipfile.ZipFile(archive) as z:baseline={n[len(prefix):]:z.read(n) for n in z.namelist() if not runtime_file(n[len(prefix):])}
    current,runtime=read_workspace(folder);rows=[];changed=[];normalizations=[]
    for name in sorted(baseline.keys()|current.keys()):
        a,b=baseline.get(name),current.get(name)
        if a==b:continue
        changed.append(dict(path=name,before_sha256=sha(a) if a is not None else None,after_sha256=sha(b) if b is not None else None))
        prior_count=len(rows);suffix=Path(name).suffix
        if a is not None and b is not None and suffix=='.kicad_pcb':rows+=compare_board(a.decode('utf-8-sig'),b.decode('utf-8-sig'),name)
        elif a is not None and b is not None and suffix=='.kicad_sch':rows+=compare_schematic(a.decode('utf-8-sig'),b.decode('utf-8-sig'),name)
        elif a is not None and b is not None and suffix=='.kicad_pro':
            aa,bb=json.loads(a),json.loads(b)
            # All changes retained. Defaults added by opening the older schematic
            # are shown for review rather than misreported as routed geometry.
            delta=project_changes(aa,bb)
            if delta:rows.append(finding('project_settings','KiCad project/ERC/BOM settings changed',aa,bb,file=name,details={'paths':delta}))
        else:rows.append(finding('project_file',name+(' added' if a is None else ' removed' if b is None else ' changed'),sha(a) if a is not None else None,sha(b) if b is not None else None,file=name,reason='Library/model/assets changes need explicit reconciliation.'))
        if len(rows)==prior_count:normalizations.append(name)
    result=dict(normalized_or_initialization_files=normalizations,schema_version=SCHEMA,archive_sha256=archive_hash,source_id=manifest.get('source_id', ''),baseline_board_sha256=manifest.get('board_sha256'),baseline_schematic_sha256=manifest.get('schematic_sha256'),files=changed,findings=rows,runtime_files=runtime,workspace_file_hashes={k:sha(v) for k,v in current.items()},baseline_file_hashes={k:sha(v) for k,v in baseline.items()},coverage='All saved non-runtime files inventoried; every unsupported design edit blocks automatic application.',unsaved_editor_state_read=False)
    if sha(Path(archive).read_bytes()) != archive_hash: raise ValueError('Archive changed during inspection')
    again, _ = read_workspace(folder)
    if {k:sha(v) for k,v in again.items()} != result['workspace_file_hashes']: raise ValueError('Workspace changed during inspection')
    result['readback_id']=sha(encoded({k:v for k,v in result.items() if k!='runtime_files'}));return result,current,baseline,manifest
