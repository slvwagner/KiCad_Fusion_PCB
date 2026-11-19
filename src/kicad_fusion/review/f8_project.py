"""Prepare a copy for stable single-unit native schematic-to-board updates.

Unconnected lands absent from the native device mapping become unnumbered only
in the KiCad projection. Exact native identities and pad UUIDs are retained in
an explicit report; native source and all physical pad geometry stay unchanged.
"""
from pathlib import Path
import argparse,copy,hashlib,json,re,subprocess,zipfile
import xml.etree.ElementTree as ET
from .. import env
from ..ir.sexpr import parse,dumps,Node,Q,child,children,value
from .kicad_review import inspect_archive
from .project_links import _root
from ..roundtrip.workflow import documents


def natural(text):return [int(x) if x.isdigit() else x for x in re.split('(\d+)',text)]
def put(node,key,item):
    old=child(node,key)
    if old is not None:node.remove(old)
    node.append(item)

def repair(project,native,netlist,observed_board=None,references=None):
    project=Path(project);tree=ET.parse(netlist).getroot()
    comps={x.get('ref'):x for x in tree.findall('components/comp')}
    libs={(x.get('lib'),x.get('part')):x for x in tree.findall('libparts/libpart')}
    nativeboard=native['brd'].find('drawing/board');nativesch=native['sch'].find('drawing/schematic')
    boards=list(project.glob('*.kicad_pcb'))
    if len(boards)!=1:raise ValueError('Expected one board')
    board=boards[0];pcb=parse(board.read_text(encoding='utf-8-sig'));records=[]
    previous_projection=project/'pad-projection.json'
    if previous_projection.exists():records=copy.deepcopy(json.loads(previous_projection.read_bytes())['pads'])
    observed={}
    if observed_board is not None:
        for fp in children(parse(Path(observed_board).read_text(encoding='utf-8-sig')),'footprint'):
            ref=next(str(p[2]) for p in children(fp,'property') if str(p[1])=='Reference')
            if ref in observed:raise ValueError('Duplicate observed reference')
            observed[ref]=fp
    for fp in children(pcb,'footprint'):
        props={str(x[1]):str(x[2]) for x in children(fp,'property')};ref=props['Reference']
        if references is not None and ref not in references:continue
        comp=comps[ref];source=comp.find('libsource')
        lib=libs[(source.get('lib'),source.get('part'))]
        pins={x.get('num'):x for x in lib.findall('pins/pin')}
        part=nativesch.find("parts/part[@name='%s']"%ref)
        if part is None:raise ValueError('Missing native part: '+ref)
        library=next(x for x in nativesch.findall('libraries/library') if x.get('name')==part.get('library') and x.get('urn','')==part.get('library_urn',''))
        device=library.find("devicesets/deviceset[@name='%s']/devices/device[@name='%s']"%(part.get('deviceset'),part.get('device','')))
        if device is None:raise ValueError('Missing native device mapping')
        mapped={p for x in device.findall('connects/connect') for p in x.get('pad','').split()}
        sheet=comp.find('sheetpath');names=sheet.get('names','')
        timestamp=sheet.get('tstamps','')
        # Resolve this occurrence from the exported schematic hierarchy.
        target=None
        for file in project.rglob('*.kicad_sch'):
            sch=parse(file.read_text(encoding='utf-8-sig'))
            if str(value(sch,'uuid'))==timestamp.strip('/').split('/')[-1]:target=file
        if target is None:raise ValueError('Cannot resolve component sheet: '+ref)
        instances=[s for s in children(parse(target.read_text(encoding='utf-8-sig')),'symbol') if any(str(p[1])=='Reference' and str(p[2])==ref for p in children(s,'property'))]
        if len(instances)!=1 or str(value(instances[0],'unit','1'))!='1':raise ValueError('Multi-unit metadata requires the qualified unit adapter')
        put(fp,'sheetname',Node(['sheetname',Q(names)]));put(fp,'sheetfile',Node(['sheetfile',Q(target.relative_to(project).as_posix())]))
        if observed:
            sample=observed[ref];units=child(sample,'units');groups=children(units,'unit') if units is not None else []
            if value(sample,'path')!=value(fp,'path') or len(groups)!=1 or value(groups[0],'name')!='A':raise ValueError('Observed unit identity differs')
            numbers=list(map(str,child(groups[0],'pins')[1:]))
            if sorted(numbers)!=sorted(pins):raise ValueError('Observed unit pins differ from native schematic')
            put(fp,'units',copy.deepcopy(units))
        for record in [r for r in records if r['reference']==ref]:
            matches=[p for p in children(fp,'pad') if str(value(p,'uuid'))==record['uuid']]
            if len(matches)!=1 or str(matches[0][1])!='' or child(matches[0],'net') or record['native_pad'] in mapped:raise ValueError('Existing support-pad projection no longer matches native definition')
        renamed=[]
        for pad in children(fp,'pad'):
            number=str(pad[1])
            if not number:continue
            if number in pins:
                definition=pins[number]
                put(pad,'pinfunction',Node(['pinfunction',Q(definition.get('name',''))]));put(pad,'pintype',Node(['pintype',Q(definition.get('type','passive'))]))
            else:
                if child(pad,'net') or number in mapped:raise ValueError('Unmapped electrical pad: '+ref+'.'+number)
                if any(c.get('element')==ref and c.get('pad')==number for c in nativeboard.findall('signals/signal/contactref')):raise ValueError('Native pad is electrically connected')
                if str(pad[2])!='smd':raise ValueError('Only proven unconnected SMD support lands are covered')
                record=dict(reference=ref,native_pad=number,kicad_pad='',uuid=str(value(pad,'uuid')),footprint=str(fp[1]))
                records.append(record);renamed.append(number);pad[1]=Q('')
        if renamed:
            libname,footname=str(fp[1]).split(':',1);path=project/(libname+'.pretty')/(footname+'.kicad_mod')
            local=parse(path.read_text(encoding='utf-8-sig'));found=[]
            for pad in children(local,'pad'):
                if str(pad[1]) in renamed:
                    if child(pad,'net'):raise ValueError('Local library pad carries an unexpected net')
                    found.append(str(pad[1]));pad[1]=Q('')
            if sorted(found)!=sorted(renamed):raise ValueError('Board/local library support pads differ')
            path.write_text(dumps(local)+'\n',encoding='utf-8')
    board.write_text(dumps(pcb)+'\n',encoding='utf-8')
    report=dict(schema_version=1,kind='native_unconnected_support_pad_projection',pads=records,
                electrical_connections_changed=False,physical_geometry_changed=False,native_f8_verified=False)
    (project/'pad-projection.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


def build(package,native,output,observed_project=None):
    package,native,output=map(Path,(package,native,output))
    if output.exists():raise ValueError('Use a new project output')
    manifest,prefix=inspect_archive(package)
    pins={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (package,native)}
    output.mkdir(parents=True)
    with zipfile.ZipFile(package) as archive:archive.extractall(output)
    project=output/prefix
    netlist=output/'native-netlist.xml'
    result=env.run_hidden([str(env.kicad_cli()),'sch','export','netlist','--format','kicadxml','-o',str(netlist),str(_root(project))],timeout=120)
    (output/'netlist.log').write_text(result.stdout+result.stderr,encoding='utf-8')
    if result.returncode:raise ValueError('Native netlist export failed')
    observed_board=None
    if observed_project is not None:
        observed_project=Path(observed_project)
        expected={name:pin for name,pin in manifest['files'].items() if Path(name).suffix in ('.kicad_sch','.kicad_sym')}
        actual={p.relative_to(observed_project).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in observed_project.rglob('*') if p.suffix in ('.kicad_sch','.kicad_sym')}
        if expected!=actual:raise ValueError('Observed schematic/library changed; cannot reuse native F8 metadata')
        observed_board=observed_project/manifest['board'];pins[str(observed_board)]=hashlib.sha256(observed_board.read_bytes()).hexdigest()
    report=repair(project,documents(native),netlist,observed_board);report['inputs']=pins
    (project/'pad-projection.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if any(hashlib.sha256(Path(p).read_bytes()).hexdigest()!=pin for p,pin in pins.items()):raise ValueError('Source changed')
    (output/'f8-preparation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return project,report

def verify_geometry(before,after,projection):
    from ..roundtrip.readback import semantic_board,props,child as raw_child,children as raw_children,canonical,encoded
    from collections import Counter
    aliases={row['uuid']:row['native_pad'] for row in projection['pads']}
    def normalized(text,reverse):
        board=semantic_board(text);tree=copy.deepcopy(board['tree'])
        for fp in raw_children(tree,'footprint'):
            fp[:]=[x for x in fp if not(isinstance(x,list) and x[0] in ('sheetfile','sheetname','units'))]
            for pad in raw_children(fp,'pad'):
                pad[:]=[x for x in pad if not(isinstance(x,list) and x[0] in ('pinfunction','pintype'))]
                uid=raw_child(pad,'uuid');uid=json.loads(uid[1]) if uid else ''
                if reverse and uid in aliases:
                    if pad[1]!='""' or raw_child(pad,'net'):raise ValueError('Invalid support-pad projection')
                    pad[1]=json.dumps(aliases[uid])
        return canonical(tree)
    if normalized(before,False)!=normalized(after,True):raise ValueError('F8 preparation changed physical CAD, connections or board settings')
    return dict(passed=True,geometry_routing_nets_and_settings_preserved=True,support_pad_aliases=len(aliases))


def publish(root,output):
    from . import build as delivery, kicad_package
    from ..roundtrip.routing_bundle import verify_pad_projection
    root=Path(root).resolve();output=Path(output).resolve();output.relative_to(root)
    pointer_path=root/'releases/current-review.json';previous=pointer_path.read_bytes();pointer=json.loads(previous)
    cfg=json.loads(delivery.require_record(root,pointer['source']).read_bytes())
    report=json.loads((output/'f8-preparation.json').read_bytes())
    for path,pin in report['inputs'].items():
        if delivery.sha(Path(path))!=pin:raise ValueError('F8 source inputs changed')
    source=delivery.require_record(root,cfg['inputs']['board']);package=delivery.require_record(root,cfg['inputs']['kicad_package'])
    if str(package) not in report['inputs']:raise ValueError('Prepared project is not from current package')
    manifest,prefix=inspect_archive(package);project=output/prefix;board=project/manifest['board'];schematic=project/manifest['schematic']
    geometry=verify_geometry(source.read_text(encoding='utf-8-sig'),board.read_text(encoding='utf-8-sig'),report)
    for mode,target in [('pcb',board),('sch',schematic)]:
        kind='drc' if mode=='pcb' else 'erc';command=[str(env.kicad_cli()),mode,kind,'--format','json','--severity-all','--exit-code-violations','-o',str(output/(kind+'.json')),str(target)]
        if mode=='pcb':command.insert(-3,'--schematic-parity')
        completed=env.run_hidden(command,timeout=120);(output/(kind+'.log')).write_text(completed.stdout+completed.stderr,encoding='utf-8')
        if completed.returncode not in (0,5):raise ValueError('Native '+kind+' failed: '+completed.stderr)
    drc=json.loads((output/'drc.json').read_bytes());erc=json.loads((output/'erc.json').read_bytes())
    if drc.get('unconnected_items') or drc.get('schematic_parity'):raise ValueError('Native connections/parity did not pass')
    from collections import Counter
    old_drc=json.loads(delivery.require_record(root,cfg['inputs']['drc_report']).read_bytes())
    if Counter(x['type'] for x in drc.get('violations',[]))!=Counter(x['type'] for x in old_drc.get('violations',[])):raise ValueError('DRC finding classes/counts changed; inspect before publishing')
    report.update(geometry=geometry,drc=drc,erc=erc,board_sha256=delivery.sha(board),native_f8_verified=False)
    proof=output/'verified-f8-preparation.json';proof.write_text(json.dumps(report,indent=2)+'\n')
    native=delivery.require_record(root,cfg['inputs']['fusion_bundle'])
    doc,_=kicad_package.build(root,project,out_zip=(output/'F8-prepared-KiCad.zip').relative_to(root),doc_path=(output/'kicad-review.json').relative_to(root),models_dir=project/'models',source_id=cfg['review_id'],derived_from_schematic_sha=cfg['inputs']['schematic']['sha256'],fusion_source=native)
    # Reuse geometric presentation only after the exact equivalence proof above.
    for role in ('views3d','findings'):
        data=json.loads(delivery.require_record(root,cfg['inputs'][role]).read_bytes());data['board_sha256']=delivery.sha(board)
        if role=='findings':data.pop('review_id',None)
        data['geometry_equivalence']=delivery.record(root,proof)
        path=output/(role+'.json');path.write_text(json.dumps(data,indent=2)+'\n');cfg['inputs'][role]=delivery.record(root,path)
    evidence=dict(status='failed' if drc.get('violations') or erc.get('violations') else 'passed',board_sha256=delivery.sha(board),finding=f"Fresh native checks: {len(drc.get('violations',[]))} DRC findings, {len(erc.get('violations',[]))} ERC findings; zero opens and schematic-parity issues. F8 GUI retest pending.",input_hashes={str(board):delivery.sha(board),str(output/'drc.json'):delivery.sha(output/'drc.json')})
    ev=output/'native-evidence.json';ev.write_text(json.dumps(evidence,indent=2)+'\n')
    for role,path in [('board',board),('kicad_package',output/'F8-prepared-KiCad.zip'),('kicad_review',output/'kicad-review.json'),('pad_projection',project/'pad-projection.json'),('f8_preparation',proof),('drc_report',output/'drc.json'),('erc_report',output/'erc.json'),('drc_evidence',ev)]:cfg['inputs'][role]=delivery.record(root,path)
    cfg['evidence_binding']['board_sha256']=delivery.sha(board)
    cfg['scope']+=' F8 export repair: proven-unconnected support pads are unnumbered in KiCad with native identities retained; local footprints and verified metadata synchronized. Geometry is unchanged. Native GUI F8 retest is pending.'
    policy=json.loads(delivery.require_record(root,cfg['policy']).read_bytes())
    policy['downloads']+=['pad_projection','f8_preparation']
    policy_path=output/'review-policy.json';policy_path.write_text(json.dumps(policy,indent=2)+'\n');cfg['policy']=delivery.record(root,policy_path)
    path=output/'review-source.json';path.write_text(json.dumps(cfg,indent=2)+'\n')
    result=delivery.build(root,path.relative_to(root),publish=False)
    with delivery.build_lock(root):
        if pointer_path.read_bytes()!=previous:raise ValueError('Current review advanced')
        delivery.verify_delivery(root,result);delivery.publish_review(root,pointer_path,result,previous)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('package','native','output'):p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--observed-project',type=Path)
    p.add_argument('--review-root',type=Path)
    a=p.parse_args();project,report=build(a.package,a.native,a.output,a.observed_project);print(json.dumps(dict(project=str(project),unnumbered_support_pads=len(report['pads']))))
    if a.review_root:print(publish(a.review_root,a.output)['review_page'])
