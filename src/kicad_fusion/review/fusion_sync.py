"""Hash-triggered native F3Z generation from the review's current KiCad project.

The output contains both electronics documents, not an import ZIP. Generation
checks engine terminal multisets and forward-imported routed geometry. Native
Fusion refill, rule semantics and retained mechanical cache are not_verified.
No old F3Z is substituted when generation or a comparison fails.
"""
import argparse
from collections import Counter
import copy
import hashlib
import json
import shutil
from pathlib import Path
import xml.etree.ElementTree as ET
from .. import env
from ..emit import fusion_board, fusion_schematic, fusion_geometry, legacy_sch
from ..emit import fusion_library, fusion_catalog
from ..ir import design_truth
from ..emit.fusion import repack
from ..emit.linked_import import _run
from ..emit.kicad_pcb import import_board
from ..ir.sexpr import parse,children,child,value,dumps,Q
from ..roundtrip.workflow import documents
from ..roundtrip.merge import verify_copper_projection
from ..roundtrip.policy import native_canonical
from ..autoroute.boards import _run_worker
from . import build as delivery
from .schematic_revision import save,sha


def input_records(root,cfg,config):
    board=delivery.require_record(root,cfg['inputs']['board'])
    schematic=delivery.require_record(root,cfg['inputs']['schematic'])
    template=delivery.require_record(root,config['template'])
    files={board,schematic,template,board.with_suffix('.kicad_pro')}
    if config.get('library_binding_registry'):files.add(delivery.require_record(root,config['library_binding_registry']))
    if config.get('models3d_library'):files.add(delivery.require_record(root,config['models3d_library']))
    files.update(p for p in schematic.parent.rglob('*') if p.is_file() and p.suffix in ('.kicad_sch','.kicad_sym','.kicad_mod','.kicad_dru','.step','.stp','.wrl'))
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(files)}


def net_names(netlist):
    names=[n.get('name') for n in netlist.findall('nets/net') if not n.get('name').startswith('unconnected-(')]
    paths=sorted({n.get('names') for n in netlist.findall('components/comp/sheetpath') if n.get('names')},key=len,reverse=True)
    def short_name(name):
        return next((name[len(p):] for p in paths if name.startswith(p)),name)
    short=Counter(short_name(n) for n in names)
    result={n:(short_name(n) if short[short_name(n)]==1 else n) for n in names}
    if len(set(result.values()))!=len(result):raise ValueError('Native net aliases collide')
    return result


def board_net_names(board,netlist,names):
    terminals={(p.get('ref'),p.get('pin')):n.get('name') for n in netlist.findall('nets/net') for p in n.findall('node')}
    result=dict(names)
    for fp in children(parse(board.read_text()),'footprint'):
        ref=next(p[2] for p in children(fp,'property') if p[1]=='Reference')
        for pad in children(fp,'pad'):
            n=child(pad,'net');raw=str(n[-1]) if n else ''
            expected=terminals.get((ref,str(pad[1])))
            if not raw or raw.startswith('unconnected-('):continue
            if expected not in names:raise ValueError('PCB net has no engine terminal mapping')
            if raw in result and result[raw]!=names[expected]:raise ValueError('PCB net combines distinct engine nets')
            result[raw]=names[expected]
    # A net that only copper carries (e.g. a pour on a net with no pad) has no terminal:
    # it keeps its own name, unless that name already stands for an engine net.
    tree=parse(board.read_text())
    for kind in ('segment','arc','via','zone'):
        for item in children(tree,kind):
            n=child(item,'net');raw=str(n[-1]) if n else ''
            if not raw or raw in result:continue
            if raw in result.values():raise ValueError('Copper-only net name collides with an engine net: '+raw)
            result[raw]=raw
    return result


def authorized_rules(template,updates):
    changes=[]
    for update in updates:
        if not all(update.get(k) for k in ('name','before','after','authorized_by','date','reason')):
            raise ValueError('Native rule update requires explicit human authorization and rationale')
        matches=template.findall("drawing/board/designrules/param[@name='%s']"%update['name'])
        if len(matches)!=1 or matches[0].get('value')!=update['before']:
            raise ValueError('Authorized native rule baseline differs')
        matches[0].set('value',update['after']);changes.append(dict(update))
    return changes


def verify_pads(source,forward,template,board_report,projection,policy):
    from ..roundtrip.readback import semantic_board
    from ..roundtrip.merge import frame
    left=frame(semantic_board(projection.read_text()),template,policy)
    right=frame(semantic_board(forward.read_text()),template,policy)
    aliases={a['reference']+'.'+a['native_pad']:a['reference']+'.'+a['kicad_pad'] for a in board_report['mechanical_pad_aliases']}
    # KiCad gives all-digit EAGLE references an UNK prefix on import. Only
    # accept that alias for a known native element and when the imported board
    # retained neither the original label nor another element with the alias.
    native_refs = {element.get('name') for element in template.findall('drawing/board/elements/element')}
    forward_pads = _run_worker('pads',forward)['pads']
    forward_refs = {pad['label'].partition('.')[0] for pad in forward_pads}
    imported_refs = {'UNK'+ref: ref for ref in native_refs
                     if ref.isdecimal() and ref not in forward_refs and 'UNK'+ref not in native_refs}

    def normalized(path,ctx,pads,alias,reference_alias):
        rows={}
        for pad in pads:
            if path==source and pad['label'] in {a['reference']+'.' for a in board_report['paste_only_apertures']}:continue
            ref, separator, number = pad['label'].partition('.')
            label = reference_alias.get(ref, ref) + separator + number
            key=alias.get(label,label);p=dict(pad)
            p['x']-=ctx['dx'];p['y']=ctx['dy']-p['y']
            p['box']=[p['box'][0]-ctx['dx'],ctx['dy']-p['box'][3],p['box'][2]-ctx['dx'],ctx['dy']-p['box'][1]]
            rows.setdefault(key,[]).append(p)
        return rows
    a = normalized(source,left,_run_worker('pads',source)['pads'],{},{})
    b = normalized(forward,right,forward_pads,aliases,imported_refs)
    if a.keys()!=b.keys():raise ValueError('Forward imported pad identities differ')
    for key in a:
        x,y=sorted(a[key],key=lambda p:(p['x'],p['y'])),sorted(b[key],key=lambda p:(p['x'],p['y']))
        if len(x)!=len(y):raise ValueError('Forward pad multiplicity changed: '+key)
        for p,q in zip(x,y):
            if max(abs(v-w) for v,w in zip([p['x'],p['y'],*p['box']],[q['x'],q['y'],*q['box']]))>3e-6:raise ValueError('Forward pad position/extent changed: '+key+' '+str((p,q)))
    return dict(passed=True,pad_count=sum(map(len,a.values())),engine_positions_and_extents_verified=True)


def generate(root,cfg,config,output):
    root=Path(root).resolve();output=Path(output).resolve();output.relative_to(root)
    if output.exists():raise ValueError('Native export output must be new')
    pins=input_records(root,cfg,config);output.mkdir(parents=True)
    truth_folder,truth=design_truth.capture(root,cfg)
    # Even a read/export CLI may save project-local view settings. Native tools
    # operate only on a generated working copy, never on the truth revision.
    source_project=(truth_folder/truth['board']).parent
    working=output/'project';shutil.copytree(source_project,working)
    board=working/Path(truth['board']).name
    sch=working/(truth_folder/truth['schematic']).relative_to(source_project)
    # The Fusion-side inputs come from the ground-truth revision (design_truth.store_native),
    # so the revision alone regenerates this export; the config only says which ones it took.
    native=truth.get('native') or {}
    nat=lambda role:(truth_folder/native[role]) if role in native else None
    template=nat('template') or delivery.require_record(root,config['template'])
    _run([env.kicad_cli(),'sch','export','netlist','--format','kicadxml','-o',output/'engine.xml',sch],output/'netlist.log')
    netlist=ET.parse(output/'engine.xml').getroot();names=net_names(netlist);original=documents(template)
    rule_changes=authorized_rules(original['brd'],config.get('native_rule_updates',[]))
    brd,packages,pcb_report=fusion_board.build(original['brd'],board,board_net_names(board,netlist,names),json.loads(board.with_suffix('.kicad_pro').read_bytes()))
    pcb_report['source_stack_and_rules_preserved']=not bool(rule_changes)
    pcb_report['source_stack_preserved']=True
    pcb_report['rules_unchanged_except_authorized_updates']=True
    schematic,sch_report=fusion_schematic.build(original['sch'],sch,packages,netlist,names,pcb_report['mechanical_pad_aliases'])
    catalog=json.loads((truth_folder/truth['library_catalog']).read_bytes())
    sharing=fusion_catalog.consolidate(schematic,brd,catalog)
    if config.get('library_binding_registry'):
        from ..emit import fusion_bindings
        registry=json.loads((nat('library_binding_registry') or delivery.require_record(root,config['library_binding_registry'])).read_bytes())
        sharing['native_bindings']=fusion_bindings.restore(schematic,brd,original,sch,registry,pcb_report)
    if config.get('models3d_library'):
        # 3D package references from the owner's managed library, only for footprints
        # whose pads match it exactly (emit.fusion_models3d).
        from ..emit import fusion_models3d
        sharing['models3d']=fusion_models3d.apply(schematic,brd,fusion_models3d.managed_library(
            nat('models3d_library') or delivery.require_record(root,config['models3d_library'])))
    save(output/'library-reuse.json',sharing)
    # Fusion's own schematic/board consistency check, on what was written (verify.fusion_consistency):
    # a design with a consistency error never reaches the owner.
    from ..verify.fusion_consistency import require as require_consistent
    consistency=require_consistent(schematic,brd,'the native export',reference=original['brd'])
    library_report=fusion_library.build(schematic,brd,output/'CurrentDesign.lbr',native.get('standalone_library',config.get('standalone_library')))
    # the export names the ground-truth revision it comes from, so a return can be bound to it (GT2)
    from .fusion_ancestry import stamp as stamp_ancestry
    for doc in (schematic,brd):stamp_ancestry(doc,truth['id'])
    for filename,doc in [('current.brd',brd),('current.sch',schematic)]:
        (output/filename).write_bytes(ET.tostring(doc,encoding='utf-8',xml_declaration=True))
    # Verify actual native pinrefs/contactrefs, not counters supplied by writers.
    aliases={(a['reference'],a['native_pad']):a['kicad_pad'] for a in pcb_report['mechanical_pad_aliases']}
    refs=Counter(set((s.get('name'),c.get('element'),aliases.get((c.get('element'),c.get('pad')),c.get('pad'))) for s in brd.findall('drawing/board/signals/signal') for c in s.findall('contactref')))
    expected=Counter((names[n.get('name')],p.get('ref'),p.get('pin')) for n in netlist.findall('nets/net') if n.get('name') in names for p in n.findall('node') if p.get('ref') in packages)
    if refs!=expected:raise ValueError('Native board/schematic terminal multisets differ')
    from ..ir.fusion_native import projection as native_projection
    projected_native,projection_notes=native_projection(brd)
    import_source=output/'import.brd';import_source.write_bytes(ET.tostring(projected_native,encoding='utf-8',xml_declaration=True))
    forward=output/'forward/current.kicad_pcb';imported=import_board(import_source,forward)
    imported['native_projection']=projection_notes
    policy=config['return_policy']
    projected_board=parse(board.read_text());by_uuid={a['uuid']:a for a in pcb_report['mechanical_pad_aliases']}
    for fp in children(projected_board,'footprint'):
        for pad in children(fp,'pad'):
            if str(value(pad,'uuid')) in by_uuid:pad[1]=Q(by_uuid[str(value(pad,'uuid'))]['native_pad'])
    projection_path=output/'pad-identity-projection.kicad_pcb';projection_path.write_text(dumps(projected_board))
    copper=verify_copper_projection(projection_path.read_text(),forward.read_text(),brd,policy)
    pads=verify_pads(board,forward,brd,pcb_report,projection_path,policy)
    projection,_=native_projection(schematic)
    for pin in projection.findall('.//symbol/pin'):pin.set('visible','both')
    projected=output/'visibility-projection.sch';projected.write_bytes(ET.tostring(projection,encoding='utf-8',xml_declaration=True))
    legacy_sch.convert_schematic(projected,output/'schematic-forward','verification')
    errors,parity=legacy_sch.check_parity(projected,output/'schematic-forward')
    if errors:raise ValueError('Forward schematic parity failed: '+str(errors))
    target=output/'Current-design.f3z';exchange=repack(template,target,schematic=(output/'current.sch').read_bytes(),board=(output/'current.brd').read_bytes())
    roundtrip=documents(target)
    if native_canonical(roundtrip['brd'])!=native_canonical(brd) or native_canonical(roundtrip['sch'])!=native_canonical(schematic):raise ValueError('F3Z documents differ after repacking')
    if input_records(root,cfg,config)!=pins:raise ValueError('Source project changed during native export')
    from . import kicad_package
    package_doc,_=kicad_package.build(root,board.parent,out_zip=(output/'Current-KiCad-project.zip').relative_to(root),
        doc_path=(output/'kicad-review.json').relative_to(root),source_id=cfg['review_id'],fusion_source=target,
        ground_truth=dict(id=truth['id'],sha256=sha(truth_folder/'ground-truth.json')))
    from .model_identity import bindings as model_bindings
    report=dict(schema_version=1,inputs=pins,board_sha256=sha(board),schematic_sha256=sha(sch),
        native_archive_sha256=sha(target),native_documents_current=True,board=pcb_report,schematic=sch_report,
        native_archive=exchange,forward_import=imported,copper=copper,pads=pads,schematic_forward_parity=parity,
        net_names=names,engine_version=env.kicad_version(),fusion_native_reopen='not_verified',
        authorized_native_rule_changes=rule_changes,
        ground_truth=delivery.record(root,truth_folder/'ground-truth.json'),
        library_catalog=delivery.record(root,truth_folder/'library-catalog.json'),
        fusion_library=dict(library_report,sha256=sha(output/'CurrentDesign.lbr')),
        fusion_consistency=consistency,
        # per part: what each side binds as its 3D model; equivalence stays not_verified (3D-5)
        models3d_bindings=model_bindings(board,brd),
        library_reuse=sharing,
        kicad_package=package_doc['archive'],
        fusion_refill='not_verified',fusion_rules='not_verified',
        fusion_3d=('package references linked from the managed library; resolution in Fusion not_verified' if config.get('models3d_library') else 'retained_template_cache_requires_sync'),manufacturing_approved=False)
    save(output/'fusion-sync-report.json',report)
    save(output/'export-manifest.json',dict(schema_version=1,inputs=pins,
         files={p.relative_to(output).as_posix():sha(p) for p in output.rglob('*') if p.is_file()}))
    return report


def ensure_current(root,source,cfg):
    if 'fusion_export_config' not in cfg['inputs']:return cfg
    source_before=source.read_bytes()
    if json.loads(source_before)!=cfg:raise ValueError('Review changed before native synchronization')
    config=json.loads(delivery.require_record(root,cfg['inputs']['fusion_export_config']).read_bytes())
    inputs=input_records(root,cfg,config)
    tools=delivery.dependencies()
    identity=hashlib.sha256(delivery.encode(dict(inputs=inputs,config=config,tools=tools,engine=env.kicad_version()))).hexdigest()
    output=delivery.local(root,config.get('output_root','fusion-exports'))/identity
    if not output.exists():
        generate(root,cfg,config,output)
    report_path=output/'fusion-sync-report.json'
    if not report_path.exists():raise ValueError('Previous native export is incomplete; inspect its diagnostics')
    manifest=json.loads((output/'export-manifest.json').read_bytes())
    for name,digest in manifest['files'].items():
        if sha(delivery.local(output,name))!=digest:raise ValueError('Generated native export evidence changed: '+name)
    report=json.loads(report_path.read_bytes())
    if report['inputs']!=inputs or sha(output/'Current-design.f3z')!=report['native_archive_sha256']:raise ValueError('Native export inputs/output changed')
    updated=copy.deepcopy(cfg);policy=delivery.load_policy(root,cfg)
    for role in list(updated['inputs']):
        if role.startswith('fusion_import_'):
            historical='historical_'+role
            updated['inputs'][historical]=updated['inputs'].pop(role)
            policy['downloads']=[historical if r==role else r for r in policy['downloads']]
    for role,name in [('fusion_bundle','Current-design.f3z'),('fusion_library','CurrentDesign.lbr'),('fusion_library_reuse','library-reuse.json'),('fusion_sync_report','fusion-sync-report.json'),
                      ('kicad_package','Current-KiCad-project.zip'),('kicad_review','kicad-review.json')]:
        updated['inputs'][role]=delivery.record(root,output/name)
    for role in ('ground_truth','library_catalog'):updated['inputs'][role]=report[role]
    new_roles=['fusion_bundle','fusion_library','fusion_library_reuse','fusion_sync_report','ground_truth','library_catalog']
    policy['downloads']=new_roles+[r for r in policy['downloads'] if r not in new_roles]
    policy_path=output/('review-policy-'+hashlib.sha256(delivery.encode(policy)).hexdigest()[:16]+'.json')
    if not policy_path.exists():save(policy_path,policy)
    elif json.loads(policy_path.read_bytes())!=policy:raise ValueError('Cached export policy changed')
    updated['policy']=delivery.record(root,policy_path)
    if input_records(root,cfg,config)!=inputs:raise ValueError('CAD changed during native synchronization')
    if updated!=cfg:delivery.atomic_json(source,updated,expected=source_before)
    return updated


def main():
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0]);p.add_argument('--root',type=Path,required=True);p.add_argument('--config',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--source',type=Path,default=Path('review-source.json'))
    a=p.parse_args()
    try:
        cfg=json.loads((a.root/a.source).read_bytes());config=json.loads(a.config.read_bytes())
        result=generate(a.root,cfg,config,a.root/a.out)
    except (ValueError,OSError,RuntimeError) as error:
        print(json.dumps(dict(error=str(error),native_archive_published=False)))
        return 2
    print(json.dumps(dict(archive=str(a.out/'Current-design.f3z'),components=result['schematic']['components'],fusion_native_reopen='not_verified')))
    return 6


if __name__=='__main__':raise SystemExit(main())
