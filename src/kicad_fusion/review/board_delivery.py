"""Package a routed revision with its current schematic and portable 3D evidence.

Keep electrical checks and missing model/manufacturing qualifications explicit.
The caller supplies the project, schematic revision, source STEP and scope as
data. Existing Fusion candidates remain historical until separately regenerated.
"""
import argparse
import copy
import json
from pathlib import Path
import shutil

from . import build as delivery
from .schematic_revision import PCB_IMPLEMENTATION


def assembly_title(missing):
    return 'Assembly models and thickness require qualification' if missing else 'Assembly thickness requires qualification'


def assembly_description(missing):
    """What is known about the assembly, stated from the delivery's own data: the declared
    missing models, and that the board thickness was not compared with the source here."""
    parts=[]
    if missing:
        shown=', '.join(missing[:12])+(' ...' if len(missing)>12 else '')
        parts.append('%d placed item(s) have no exact solid model (%s).'%(len(missing),shown))
    parts.append('The board thickness against the source design is not verified by this delivery.')
    return ' '.join(parts)
from .schematic_revision import save, sha


def build(root, plan_path, output):
    from .. import env
    from ..fab import gate
    from ..emit.linked_import import _run
    from . import assembly_models, kicad_package
    from .playground import copy_electronics, project_entrypoints
    root=Path(root).resolve();output=delivery.local(root,str(output))
    plan=json.loads(Path(plan_path).read_bytes())
    if output.exists():raise ValueError('Delivery output must be new')
    previous=(root/'review-source.json').read_bytes();cfg=json.loads(previous)
    source=delivery.require_record(root,plan['board'])
    revision=delivery.require_record(root,plan['schematic'])
    mode=plan.get('model_mode','attach')
    if mode not in ('attach','preserve'):raise ValueError('Unknown model mode')
    if plan.get('intake'):
        from ..roundtrip.intake import verify_intake
        receipt=delivery.require_record(root,plan['intake'])
        verify_intake(receipt.parent)
        source.relative_to(receipt.parent/'saved');revision.relative_to(receipt.parent/'saved')
    source_step=delivery.require_record(root,plan['source_step']) if mode=='attach' else None
    copy_electronics(source.parent,output/'project')
    project=output/'project'
    for path in revision.parent.rglob('*'):
        if path.is_file() and (path.suffix in ('.kicad_sch','.kicad_sym','.kicad_wks') or path.name=='sym-lib-table'):
            target=project/path.relative_to(revision.parent);target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
    board,sch,_=project_entrypoints(project)
    rules=board.with_suffix('.kicad_pro').read_bytes()
    save(output/'delivery-plan.json',plan)
    save(output/'baseline-review-source.json',cfg)
    if mode=='preserve':
        if plan.get('model_assignments'):raise ValueError('Preserve mode cannot replace saved assignments')
        assignments=[];models=assembly_models.inventory(board)
    else:
        assignments=assembly_models.assign_models(root,board,plan.get('model_assignments',{}))
        models=assembly_models.attach(board,source_step,output/'models.json',missing_models=plan.get('missing_models',[]))
    models['explicit_assignments']=assignments
    for row in models['models']:
        if any(a['reference']==row['reference'] for a in assignments):
            row['origin']='explicit vendor STEP; hash and declared package/contact dimensions checked'
    save(output/'models.json',models)
    gate.run_drc(board,output/'drc.json',refill_zones=True,schematic_parity=True)
    if board.with_suffix('.kicad_pro').read_bytes()!=rules:raise ValueError('Project rules changed')
    drc=json.loads((output/'drc.json').read_bytes())
    if drc.get('unconnected_items') or drc.get('schematic_parity'):
        raise ValueError('Delivery has open connections or schematic mismatch')
    _run([env.kicad_cli(),'sch','erc','--format','json','--severity-all','--exit-code-violations','-o',output/'erc.json',sch],output/'erc.log')
    package,_=kicad_package.build(root,project,out_zip=(output/'KiCad-project.zip').relative_to(root),
        doc_path=(output/'kicad-review.json').relative_to(root),source_id=cfg['review_id'])
    report=dict(schema_version=1,board_sha256=sha(board),schematic_sha256=sha(sch),
        publication_source_sha256=sha(root/'review-source.json'),inputs=plan,
        project_rules_unchanged=True,unconnected=0,schematic_parity=0,
        drc_findings=len(drc['violations']),models=models,
        fabrication_ready=False,fusion_return='not_verified',bench_qualification='not_verified')
    save(output/'board-delivery-report.json',report)
    return report


def carry_body_outlines(row, old, translation=(0,0)):
    """Retain measured world-STEP silhouettes across a verified board translation."""
    a,b=row.get('position'),old.get('position')
    if not a or not b:return
    angle=(row.get('rotation',0)-old.get('rotation',0))%360
    if min(angle,360-angle)>1e-9:return
    if row.get('family')!=old.get('family'):return
    side=lambda value:'bottom' if value in ('B','bottom') else 'top'
    if side(row.get('side'))!=side(old.get('side')):return
    if max(abs(a[i]-b[i]-translation[i]) for i in (0,1))>0.0001:return
    if old.get('body_outline_step_mm'):
        dx,dy=translation
        row.setdefault('body_outline_step_mm',[[[x+dx,y-dy] for x,y in ring] for ring in old['body_outline_step_mm']])
        if 'body_outline_source' in old:row.setdefault('body_outline_source',old['body_outline_source'])


def publish(root, output):
    from . import board3d,checks,prepare,schematic
    from .playground import project_entrypoints
    from .tasks import review_id
    root=Path(root).resolve();output=delivery.local(root,str(output))
    plan=json.loads((output/'delivery-plan.json').read_bytes())
    report=json.loads((output/'board-delivery-report.json').read_bytes())
    config=root/'review-source.json';previous=config.read_bytes();cfg=json.loads(previous)
    if sha(config)!=report['publication_source_sha256']:raise ValueError('Current review advanced')
    board,sch,_=project_entrypoints(output/'project')
    if sha(board)!=report['board_sha256'] or sha(sch)!=report['schematic_sha256']:raise ValueError('Delivery CAD changed')
    policy=json.loads(delivery.require_record(root,cfg['policy']).read_bytes())
    prior=json.loads(delivery.require_record(root,cfg['inputs']['findings']).read_bytes())
    from .assembly_models import inventory
    from ..roundtrip.readback import semantic_board,board_translation
    old_board=delivery.require_record(root,cfg['inputs']['board'])
    family_aliases={}
    if plan.get('native_return_report'):
        returned=json.loads(delivery.require_record(root,plan['native_return_report']).read_bytes())
        if returned['before_board_sha256']!=sha(old_board) or returned['board_sha256']!=plan['board']['sha256']:
            raise ValueError('Native return evidence does not bind the current board transition')
        family_aliases=returned['model_family_aliases']
    if plan.get('f8_cleanup_report'):
        cleanup_path=delivery.require_record(root,plan['f8_cleanup_report'])
        cleanup=json.loads(cleanup_path.read_bytes())
        if not cleanup['physical_geometry_unchanged'] or cleanup['before_board_sha256']!=sha(old_board) or cleanup['board_sha256']!=sha(board):
            raise ValueError('F8 cleanup evidence does not bind this review transition')
        for name,digest in cleanup.get('outputs',{}).items():
            if sha(output/'project'/name)!=digest:raise ValueError('F8 cleanup project changed before publication')
        family_aliases=cleanup['footprint_aliases']
    translation=board_translation(semantic_board(old_board.read_text()),semantic_board(board.read_text())) or (0,0)
    old_models={r['reference']:r for r in inventory(old_board)['models']}
    new_models={r['reference']:r for r in inventory(board)['models']}
    compatible={ref for ref in old_models.keys() & new_models.keys()
        if old_models[ref]['sha256']==new_models[ref]['sha256'] and
        all(abs(a-b)<=1e-9 for key in ('offset','rotate','scale')
            for a,b in zip(old_models[ref]['transform'][key],new_models[ref]['transform'][key]))}
    rows=copy.deepcopy(prior['findings'])
    for row in rows:
        if row['id'].endswith('-' + PCB_IMPLEMENTATION):
            row['title']='PCB placed and routed; manufacturing qualification remains open'
            row['description']='Native DRC reports zero open connections and no schematic parity mismatch. Remaining DRC findings are retained; fabrication is not approved.'
    rows=[row for row in rows if row['id']!='assembly-model-qualification']
    missing=list(report['models']['missing_models'])
    rows.append(dict(id='assembly-model-qualification',kind='board_revision',status='open',severity='warning',
        references=missing,title=assembly_title(missing),description=assembly_description(missing)))
    scope=plan['scope']
    findings=dict(schema_version=1,board_sha256=sha(board),engine=prior['engine'],findings=rows,
        input_hashes={'board_delivery_report':sha(output/'board-delivery-report.json')},scope=scope)
    findings['review_id']=review_id(findings);save(output/'findings.json',findings)
    for role in list(cfg['inputs']):
        if role.startswith('fusion_') and 'candidate' in role:
            alias='historical_'+role;cfg['inputs'][alias]=cfg['inputs'].pop(role)
            policy['downloads']=[alias if r==role else r for r in policy['downloads']]
    for role,path in [('board',board),('schematic',sch),('findings',output/'findings.json'),
        ('kicad_package',output/'KiCad-project.zip'),('kicad_review',output/'kicad-review.json'),
        ('native_drc_report',output/'drc.json'),('board_delivery_report',output/'board-delivery-report.json'),
        ('assembly_models_report',output/'models.json')]:
        cfg['inputs'][role]=delivery.record(root,path)
        if role not in policy['downloads']:policy['downloads'].append(role)
    if plan.get('intake'):
        for role,path in [('saved_kicad_intake',delivery.require_record(root,plan['intake'])),
                          ('saved_kicad_readback',delivery.require_record(root,plan['intake']).parent/'readback.json')]:
            cfg['inputs'][role]=delivery.record(root,path)
            if role not in policy['downloads']:policy['downloads'].append(role)
    if plan.get('f8_cleanup_report'):
        cfg['inputs']['f8_cleanup_report']=plan['f8_cleanup_report']
        if 'f8_cleanup_report' not in policy['downloads']:policy['downloads'].append('f8_cleanup_report')
    for role in ('fusion_export_config','native_return_report'):
        if plan.get(role):
            delivery.require_record(root,plan[role]);cfg['inputs'][role]=plan[role]
            if role not in policy['downloads']:policy['downloads'].append(role)
    cfg['title']=plan['title'];cfg['scope']=scope
    cfg['evidence_binding']=dict(board_sha256=sha(board),schematic_sha256=sha(sch))
    save(output/'review-policy.json',policy);cfg['policy']=delivery.record(root,output/'review-policy.json')
    # Build 3D against a private contract; freeze its outputs before publication.
    temporary=output/'assembly-source.json';save(temporary,cfg)
    save(output/'model-map.json',dict(schema_version=1,models={}))
    view=board3d.build(root,model_map_path=output/'model-map.json',source_name=temporary.relative_to(root))
    frozen=output/'assembly';frozen.mkdir()
    for role in ('derived_board','model','families'):
        source=delivery.require_record(root,view[role]);target=frozen/source.name
        shutil.copyfile(source,target);view[role].update(delivery.record(root,target))
    pin_source=root/'review'/view['model_pins'];shutil.copyfile(pin_source,frozen/pin_source.name)
    # A whole-board translation moves the measured world-STEP silhouettes too.
    old_view=json.loads(delivery.require_record(root,cfg['inputs']['views3d']).read_bytes())
    evidence_views=[(old_view,translation)];seen=set()
    while evidence_views[-1][0].get('source_body_evidence'):
        ancestor,delta=evidence_views[-1]
        rec=ancestor['source_body_evidence']
        if rec['sha256'] in seen:raise ValueError('Cyclic body evidence')
        seen.add(rec['sha256'])
        prior_delta=ancestor.get('source_body_translation_mm',[0,0])
        evidence_views.append((json.loads(delivery.require_record(root,rec).read_bytes()),
            [delta[i]+prior_delta[i] for i in (0,1)]))
    for row in view['rows']:
        if row['reference'] not in compatible:continue
        for evidence_view,delta in evidence_views:
            old=next((r for r in evidence_view['rows'] if r['reference']==row['reference']),{})
            alias=family_aliases.get(row['reference'])
            if alias and old.get('family')==alias['before'] and row.get('family')==alias['after']:
                old=dict(old,family=alias['after'])
            carry_body_outlines(row,old,delta)
    view['source_body_evidence']=cfg['inputs']['views3d']
    view['source_body_translation_mm']=list(translation)
    view['model']['note']+=' '+assembly_description(list(report['models']['missing_models']))
    save(frozen/'views3d.json',view);cfg['inputs']['views3d']=delivery.record(root,frozen/'views3d.json')
    if config.read_bytes()!=previous:raise ValueError('Current review advanced during preparation')
    try:
        save(config,cfg)
        schematic.build(root,(output/'schematic').relative_to(root))
        return delivery.build(root,'review-source.json',publish=True,
            prepare=lambda r,c,p,pl,publish=False:prepare.build_preparation(r,c,p,pl,publish=publish,runner=checks.kicad_runner))
    except Exception:
        config.write_bytes(previous)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('root','plan','out'):parser.add_argument('--'+key,required=True)
    parser.add_argument('--publish',action='store_true');args=parser.parse_args()
    report=build(args.root,args.plan,args.out)
    if args.publish:publish(args.root,args.out)
    print(json.dumps(dict(output=args.out,unconnected=report['unconnected'],drc_findings=report['drc_findings'])))
    return 5 if report['drc_findings'] else 6


if __name__=='__main__':raise SystemExit(main())
