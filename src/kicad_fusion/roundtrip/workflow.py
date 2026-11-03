"""Common-source transactions for both saved KiCad and returned Fusion data.

Generalizes the reference capture/prepare/publish protocol. The existing review
pointer remains the sole authority. A trusted local recipe produces validated
matching artifacts; HTTP clients never supply commands, paths or source policy.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from ..review import build as delivery
from ..review.kicad_review import inspect_archive
from ..ir.fusion import FusionArchive
from . import intake, readback, fusion_return
from .policy import validate_policy, native_canonical


def documents(path):
    with FusionArchive(path) as archive:
        return dict(brd=ET.fromstring(archive.board_bytes()),sch=ET.fromstring(archive.schematic_bytes()))


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n',encoding='utf-8')


class Workflow:
    def __init__(self,root,config='common-workflow.json'):
        self.root=Path(root).resolve()
        self.config=delivery.local(self.root,config)
        self.cfg=json.loads(self.config.read_bytes())
        allowed={'schema_version','pointer','storage','roles','policy','recipe','recipe_inputs','timeout_seconds'}
        if set(self.cfg)-allowed or self.cfg.get('schema_version')!=1:raise ValueError('Invalid common-workflow profile')
        if set(self.cfg['roles'])!={'design','library','kicad'}:raise ValueError('Explicit design/library/kicad roles required')
        self.pointer=delivery.local(self.root,self.cfg['pointer'])
        self.storage=delivery.local(self.root,self.cfg['storage'])
        self.policy=validate_policy(self.cfg['policy'])
        self.config_hash=delivery.sha(self.config)
        for rec in self.cfg.get('recipe_inputs',[]):delivery.require_record(self.root,rec)
        timeout=self.cfg.get('timeout_seconds',600)
        if type(timeout) is not int or not 1<=timeout<=3600:raise ValueError('Invalid recipe timeout')
        recipe=self.cfg.get('recipe',[])
        if not isinstance(recipe,list) or any(not isinstance(c,list) or not c or any(not isinstance(v,str) for v in c) for c in recipe):raise ValueError('Recipe must contain argv lists; shell strings are forbidden')

    def current(self):
        raw=self.pointer.read_bytes();pointer=json.loads(raw)
        delivery.verify_delivery(self.root,pointer)
        source=json.loads(delivery.require_record(self.root,pointer['source']).read_bytes())
        assets={key:source['inputs'][role] for key,role in self.cfg['roles'].items()}
        paths={key:delivery.require_record(self.root,rec) for key,rec in assets.items()}
        manifest=self.verify_binding(paths['design'],paths['kicad'])
        self.verify_review_inputs(source,paths['design'],manifest)
        return raw,pointer,source,assets

    @staticmethod
    def verify_binding(design,package):
        manifest,_=inspect_archive(package)
        with FusionArchive(design) as archive:
            for key,data in [('fusion_board_sha256',archive.board_bytes()),('fusion_schematic_sha256',archive.schematic_bytes())]:
                if manifest.get(key)!=hashlib.sha256(data).hexdigest():raise ValueError('KiCad package lacks matching native source ancestry: '+key)
        return manifest

    def verify_review_inputs(self,source,design,manifest):
        with FusionArchive(design) as native:
            expected={'board':{hashlib.sha256(native.board_bytes()).hexdigest(),manifest['board_sha256']},
                      'schematic':{hashlib.sha256(native.schematic_bytes()).hexdigest(),manifest['schematic_sha256']}}
        for role,pins in expected.items():
            path=delivery.require_record(self.root,source['inputs'][role])
            if delivery.sha(path) not in pins:raise ValueError('Review input differs from common CAD: '+role)

    def folder(self,identity):
        if not re.fullmatch('[0-9a-f]{32}',identity):raise ValueError('Invalid common intake identity')
        return delivery.local(self.root,(self.storage/'intakes'/identity).relative_to(self.root))

    def capture(self,kind,path):
        if kind not in ('kicad','fusion'):raise ValueError('Unknown intake kind')
        path=delivery.local(self.root,path)
        raw,pointer,source,assets=self.current()
        identity=uuid.uuid4().hex;folder=self.folder(identity)
        # Completion receipt is last; failed/partial captures remain for diagnosis.
        folder.mkdir(parents=True)
        design=delivery.require_record(self.root,assets['design'])
        if kind=='kicad':
            receipt,report=intake.capture(delivery.require_record(self.root,assets['kicad']),path,folder/'capture',source=design)
            origin=dict(workspace=path.relative_to(self.root).as_posix(),workspace_hashes=report['workspace_file_hashes'])
        else:
            original=path.read_bytes();(folder/'returned.f3z').write_bytes(original)
            try:report=dict(fusion_return.inspect(documents(design),documents(folder/'returned.f3z')),supported=True)
            except ValueError as error:report=dict(supported=False,reason=str(error))
            if path.read_bytes()!=original:raise ValueError('Fusion return changed during intake')
            origin=dict(returned=delivery.record(self.root,folder/'returned.f3z'))
        if kind=='kicad':
            with zipfile.ZipFile(folder/'edited-kicad-project.zip','w',zipfile.ZIP_DEFLATED) as archive:
                for saved in sorted((folder/'capture/saved').rglob('*')):
                    if saved.is_file():archive.write(saved,saved.relative_to(folder/'capture/saved').as_posix())
        write(folder/'comparison.json',report)
        write(folder/'baseline-source.json',source)
        if self.pointer.read_bytes()!=raw or delivery.sha(self.config)!=self.config_hash:raise ValueError('Common source/profile advanced during intake')
        result=dict(schema_version=1,id=identity,kind=kind,baseline_pointer_sha256=hashlib.sha256(raw).hexdigest(),
                    baseline_assets=assets,config_sha256=self.config_hash,origin=origin,tool_dependencies=delivery.dependencies(),
                    files={p.relative_to(folder).as_posix():delivery.sha(p) for p in folder.rglob('*') if p.is_file()})
        write(folder/'intake.json',result)
        return result

    def load(self,identity,*,current=True):
        folder=self.folder(identity);item=json.loads((folder/'intake.json').read_bytes())
        if item['id']!=identity or item['config_sha256']!=delivery.sha(self.config):raise ValueError('Intake identity/profile changed')
        delivery.verify_dependencies(item['tool_dependencies'])
        for rec in self.cfg.get('recipe_inputs',[]):delivery.require_record(self.root,rec)
        actual={p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
        if actual!=set(item['files'])|{'intake.json'}:raise ValueError('Intake file set changed')
        for name,pin in item['files'].items():
            path=(folder/name).resolve();path.relative_to(folder)
            if delivery.sha(path)!=pin:raise ValueError('Intake bytes changed: '+name)
        if current:
            raw,*_=self.current()
            if hashlib.sha256(raw).hexdigest()!=item['baseline_pointer_sha256']:raise ValueError('Common source advanced; reconcile retained edits')
            if item['kind']=='kicad':
                files,_=readback.read_workspace(delivery.local(self.root,item['origin']['workspace']))
                if {k:hashlib.sha256(v).hexdigest() for k,v in files.items()}!=item['origin']['workspace_hashes']:raise ValueError('New saved edits; capture again')
        return folder,item

    def prepare(self,identity):
        folder,item=self.load(identity)
        output=self.storage/'candidates'/identity
        if output.exists():raise ValueError('Candidate already exists; preserved for inspection')
        source=delivery.require_record(self.root,item['baseline_assets']['design'])
        comparison=json.loads((folder/'comparison.json').read_bytes())
        if comparison.get('supported') is False:return dict(id=identity,state='blocked',exit_code=5,reason=comparison['reason'])
        if item['kind']=='kicad':
            result,code=intake.prepare(folder/'capture',source,self.policy,output)
            if code==5:return dict(id=identity,state='blocked',exit_code=5,details=result)
            candidate=output/'candidate.f3z'
            if not candidate.exists():return dict(id=identity,state='unchanged',exit_code=6,details=result)
        else:
            output.mkdir(parents=True)
            # Recompute the scope comparison, never trust a supplied verdict.
            result=fusion_return.inspect(documents(source),documents(folder/'returned.f3z'))
            candidate=output/'candidate.f3z';shutil.copyfile(folder/'returned.f3z',candidate)
        candidate_pin=delivery.sha(candidate)
        if not self.cfg.get('recipe'):
            result=dict(id=identity,state='not_verified',exit_code=6,reason='Configure the matching-artifact and native-validation recipe',candidate=delivery.record(self.root,candidate))
            write(output/'result.json',result);return result
        context=dict(root=str(self.root),candidate=str(candidate),output=str(output),intake=str(folder),python=sys.executable,revision=identity)
        for index,command in enumerate(self.cfg['recipe']):
            argv=[arg.format_map(context) for arg in command]
            started=time.perf_counter();code=None
            try:
                with (output/('recipe-%02d.log'%index)).open('wb') as log:
                    completed=subprocess.run(argv,cwd=self.root,stdout=log,stderr=subprocess.STDOUT,shell=False,timeout=self.cfg.get('timeout_seconds',600));code=completed.returncode
            finally:write(output/('recipe-%02d-process.json'%index),dict(argv=argv,elapsed_seconds=time.perf_counter()-started,exit_code=code,completed=code is not None))
            if code:raise ValueError('Candidate recipe failed; retained log '+str(index))
        if delivery.sha(candidate)!=candidate_pin:raise ValueError('Recipe changed the mapped candidate')
        new_source=output/'review-source.json'
        cfg=delivery.load_source(self.root,new_source)
        design=delivery.require_record(self.root,cfg['inputs'][self.cfg['roles']['design']])
        expected,actual=documents(candidate),documents(design)
        if any(native_canonical(expected[k])!=native_canonical(actual[k]) for k in expected):raise ValueError('Recipe exported different CAD')
        library=delivery.require_record(self.root,cfg['inputs'][self.cfg['roles']['library']])
        if delivery.sha(library)!=item['baseline_assets']['library']['sha256']:raise ValueError('Unsupported library change in returned bundle')
        package=delivery.require_record(self.root,cfg['inputs'][self.cfg['roles']['kicad']])
        manifest=self.verify_binding(design,package)
        self.verify_review_inputs(cfg,design,manifest)
        proof=json.loads((output/'validation.json').read_bytes())
        expected_inputs=dict(design=delivery.sha(design),library=delivery.sha(library),kicad=delivery.sha(package))
        if proof.get('inputs')!=expected_inputs:raise ValueError('Validation belongs to different output files')
        required={'forward_geometry','terminal_parity','native_drc','native_erc','library_parity','rules_preserved','drc_regression'}
        if not required<=proof.get('checks',{}).keys():raise ValueError('Incomplete return validation')
        for key in required:
            check=proof['checks'][key]
            allowed=('passed','findings') if key in ('native_drc','native_erc') else ('passed',)
            if check.get('status') not in allowed:raise ValueError('Unverified return check: '+key)
            delivery.require_record(self.root,check['evidence'])
        target_policy=delivery.load_policy(self.root,cfg)
        if delivery.local(self.root,target_policy['pointer'])!=self.pointer:raise ValueError('Recipe changed the authoritative pointer')
        prepared=delivery.build(self.root,new_source.relative_to(self.root),publish=False)
        self.load(identity)
        receipt=dict(schema_version=1,id=identity,state='prepared',exit_code=0,
                     expected_pointer_sha256=item['baseline_pointer_sha256'],pointer=prepared,
                     dependencies=delivery.dependencies(),validation_evidence=[proof['checks'][k]['evidence'] for k in required],
                     files={p.relative_to(output).as_posix():delivery.sha(p) for p in output.rglob('*') if p.is_file()},
                     manufacturing_approved=False)
        write(output/'prepared.json',receipt);return receipt

    def publish(self,identity):
        output=self.storage/'candidates'/identity
        receipt=json.loads((output/'prepared.json').read_bytes())
        if receipt.get('state')!='prepared' or receipt.get('id')!=identity:raise ValueError('Candidate has not been prepared')
        with delivery.build_lock(self.root):
            self.load(identity)
            delivery.verify_dependencies(receipt['dependencies'])
            for evidence in receipt['validation_evidence']:delivery.require_record(self.root,evidence)
            for name,pin in receipt['files'].items():
                path=(output/name).resolve();path.relative_to(output)
                if delivery.sha(path)!=pin:raise ValueError('Prepared artifact changed')
            previous=self.pointer.read_bytes()
            if hashlib.sha256(previous).hexdigest()!=receipt['expected_pointer_sha256']:raise ValueError('Common source advanced')
            delivery.verify_delivery(self.root,receipt['pointer'])
            delivery.publish_review(self.root,self.pointer,receipt['pointer'],previous)
        result=dict(id=identity,state='published',source_id=receipt['pointer']['source_id'],manufacturing_approved=False)
        write(output/'published.json',result);return result


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--config',default='common-workflow.json')
    sub=parser.add_subparsers(dest='action',required=True)
    for action in ('scan-kicad','scan-fusion'):
        sub.add_parser(action).add_argument('path')
    for action in ('prepare','publish'):
        sub.add_parser(action).add_argument('identity')
    args=parser.parse_args(argv)
    try:
        workflow=Workflow(args.root,args.config)
        if args.action.startswith('scan-'):result=workflow.capture(args.action[5:],args.path)
        else:result=getattr(workflow,args.action)(args.identity)
        print(json.dumps(result,indent=2));return result.get('exit_code',0)
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as error:
        print('common-source: '+str(error),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
