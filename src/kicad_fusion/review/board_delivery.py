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
    source_step=delivery.require_record(root,plan['source_step'])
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
    models=assembly_models.attach(board,source_step,output/'models.json',missing_models=plan.get('missing_models',[]))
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
    rows=copy.deepcopy(prior['findings'])
    for row in rows:
        if row['id'].endswith('-pcb-implementation'):
            row['title']='PCB placed and routed; manufacturing qualification remains open'
            row['description']='Native DRC reports zero open connections and no schematic parity mismatch. Remaining DRC findings are retained; fabrication is not approved.'
    rows=[row for row in rows if row['id']!='assembly-model-qualification']
    rows.append(dict(id='assembly-model-qualification',kind='board_revision',status='open',severity='warning',
        references=report['models']['missing_models'],title='Assembly models and thickness require qualification',
        description='Some placed items have no exact solid model. Source and KiCad board thickness differ; enclosure clearance is not_verified.'))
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
    # Retain measured body outlines only when occurrence placement is unchanged.
    old_view=json.loads(delivery.require_record(root,cfg['inputs']['views3d']).read_bytes())
    evidence_views=[old_view];seen=set()
    while evidence_views[-1].get('source_body_evidence'):
        rec=evidence_views[-1]['source_body_evidence']
        if rec['sha256'] in seen:raise ValueError('Cyclic body evidence')
        seen.add(rec['sha256'])
        evidence_views.append(json.loads(delivery.require_record(root,rec).read_bytes()))
    for row in view['rows']:
        for evidence_view in evidence_views:
            old=next((r for r in evidence_view['rows'] if r['reference']==row['reference']),{})
            a,b=row.get('position'),old.get('position')
            if a and b and max(abs(x-y) for x,y in zip(a,b))<=0.0001 and row.get('rotation')==old.get('rotation'):
                for key in ('body_outline_step_mm','body_outline_source'):
                    if key in old:row.setdefault(key,old[key])
    view['source_body_evidence']=cfg['inputs']['views3d']
    view['model']['note']+=' Missing exact component models and assembly thickness qualification remain not_verified.'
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
