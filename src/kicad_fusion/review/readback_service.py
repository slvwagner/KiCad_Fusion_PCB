"""Explicit immutable saved-file intake for the shared review UI.

No inference of a common Fusion source from an original-input download.
The source UI is retained; preparation/publication need a qualified adapter.
"""
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import uuid
import zipfile
from . import kicad_review
from ..roundtrip import intake

BLOCKER = 'Prepare/apply requires a matched common-source binding and qualified validation/publication adapter; this review has neither. Saved-file readback remains available.'

class ReadbackService:
    def __init__(self, root):
        self.root=Path(root).resolve()
        self.base=self.root/'.tools/review-readback'
        self.lock=threading.Lock()
        self.jobs={}

    def common(self):
        config=self.root/'common-workflow.json'
        if not config.exists():return None
        from ..roundtrip.workflow import Workflow
        return Workflow(self.root)

    def _archive(self, doc):
        if not doc: raise ValueError('No bound KiCad package')
        path=(self.root/doc['archive']['path']).resolve()
        path.relative_to(self.root)
        if kicad_review.sha(path)!=doc['archive']['sha256']:raise ValueError('Changed KiCad archive')
        manifest,prefix=kicad_review.inspect_archive(path)
        return path,manifest,prefix

    def workspaces(self, doc):
        archive,manifest,prefix=self._archive(doc)
        rows=[]
        base=self.root/'.tools/kicad-workspaces'
        for folder in sorted(base.iterdir()) if base.exists() else []:
            if not re.fullmatch('[0-9a-f]{64}',folder.name):continue
            current=folder.name==doc['archive']['sha256']
            available=False;reason='Older baseline is not bound to this page; open its matching review to capture it.'
            if current:
                try:self._workspace(doc,folder.name);available=True;reason=''
                except (ValueError,OSError,KeyError) as e:reason=str(e)
            rows.append(dict(id=folder.name,current=current,source_id=manifest.get('source_id','') if current else '',available=available,reason=reason))
        common=self.common()
        available=bool(common and common.cfg.get('recipe'))
        reason='' if available else BLOCKER
        if common:
            try:
                _,_,_,assets=common.current()
                if assets['kicad']['sha256']!=doc['archive']['sha256']:raise ValueError('Review package differs from common source')
            except (ValueError,OSError,KeyError) as error:available=False;reason=str(error)
        return dict(workspaces=rows,prepare_available=available,publish_available=available,reason=reason)

    def _workspace(self,doc,identity):
        archive,manifest,prefix=self._archive(doc)
        if identity!=doc['archive']['sha256']:raise ValueError('Workspace is not the currently bound archive')
        base=self.root/'.tools/kicad-workspaces'/identity
        base.resolve().relative_to(self.root)
        if base.is_symlink() or (hasattr(base,'is_junction') and base.is_junction()):raise ValueError('Workspace links are not accepted')
        marker=json.loads((base/'workspace-source.json').read_bytes())
        if marker['archive_sha256']!=identity or marker['project']!=prefix+manifest['project']:raise ValueError('Workspace marker changed')
        folder=(base/prefix).resolve();folder.relative_to(base.resolve())
        if not (folder/manifest['project']).is_file():raise ValueError('Saved project is missing')
        return archive,folder

    def start(self,doc,data):
        if set(data)!={'action','identity','archive_sha256'} or data['archive_sha256']!=doc['archive']['sha256']:raise ValueError('Stale or invalid readback request')
        common=self.common()
        if data['action'] not in ('scan','prepare','publish'):raise ValueError('Unknown readback action')
        if data['action']!='scan' and common is None:raise ValueError(BLOCKER)
        if data['action']=='scan':archive,workspace=self._workspace(doc,data['identity'])
        elif common:common.load(data['identity'])
        with self.lock:
            if any(j['state']=='running' for j in self.jobs.values()):raise ValueError('Readback already running')
            identity=uuid.uuid4().hex
            job=dict(id=identity,identity=data['identity'],action=data['action'],state='running',started=time.time())
            self.jobs[identity]=job
        def run():
            try:
                if common:
                    if data['action']=='scan':
                        item=common.capture('kicad',workspace.relative_to(self.root));result=dict(readback_id=item['id'])
                    else:
                        result=getattr(common,data['action'])(data['identity'])
                        if result.get('exit_code',0)!=0:raise ValueError(result.get('reason','Candidate remains blocked or unverified'))
                    with self.lock:job.update(state='complete',result=result,elapsed_seconds=time.time()-job['started'])
                    return
                folder=self.base/identity
                receipt,report=intake.capture(archive,workspace,folder/'intake')
                target=folder/'edited-kicad-project.zip'
                with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
                    for path in sorted((folder/'intake/saved').rglob('*')):
                        if path.is_file():z.write(path,path.relative_to(folder/'intake/saved').as_posix())
                result=dict(readback_id=identity)
                with self.lock:job.update(state='complete',result=result,elapsed_seconds=time.time()-job['started'])
            except Exception as error:
                with self.lock:job.update(state='failed',error=str(error),elapsed_seconds=time.time()-job['started'])
        threading.Thread(target=run,daemon=True).start()
        return dict(job)

    def job(self,identity):
        with self.lock:
            if identity not in self.jobs:raise ValueError('Job is unavailable after restart; captured intake files are retained')
            return dict(self.jobs[identity])

    def folder(self,identity):
        if not re.fullmatch('[0-9a-f]{32}',identity):raise ValueError('Invalid readback identity')
        folder=(self.base/identity).resolve();folder.relative_to(self.root)
        return folder

    def read(self,doc,identity):
        common=self.common()
        if common and (common.folder(identity)/'intake.json').exists():
            folder,item=common.load(identity,current=False)
            if item['baseline_assets']['kicad']['sha256']!=doc['archive']['sha256']:raise ValueError('Readback belongs to another review')
            report=json.loads((folder/'comparison.json').read_bytes())
            if item['kind']!='kicad':raise ValueError('Fusion intake is available through the scripted workflow')
            files={'edited-kicad-project.zip':{},'readback.json':{},'intake.json':{}}
            out=common.storage/'candidates'/identity
            prepared=json.loads((out/'prepared.json').read_bytes()) if (out/'prepared.json').exists() else None
            if prepared:prepared=dict(prepared,files={})
            blockers=[]
            try:common.load(identity)
            except (ValueError,OSError,KeyError) as error:blockers.append(dict(title='Source conflict',reason=str(error)))
            if not common.cfg.get('recipe'):blockers.append(dict(title='Validation recipe missing',reason=BLOCKER))
            return dict(intake=dict(readback_id=identity,files=files,physical_changes=bool(report['findings']),can_apply=not blockers),report=report,plan=dict(unsupported=blockers),prepared=prepared,published=(out/'published.json').exists())
        folder=self.folder(identity)
        receipt,report,*_=intake.verify_intake(folder/'intake')
        if receipt['archive_sha256']!=doc['archive']['sha256']:raise ValueError('Readback belongs to another review package')
        files={'edited-kicad-project.zip':{},'readback.json':{},'intake.json':{}}
        return dict(intake=dict(readback_id=identity,files=files,physical_changes=bool(report['findings']),can_apply=False),report=report,plan=dict(unsupported=[dict(title='Common-source workflow unavailable',reason=BLOCKER)]),prepared=None,published=False)

    def download(self,doc,identity,role):
        self.read(doc,identity)
        common=self.common()
        if common and (common.folder(identity)/'intake.json').exists():
            folder,item=common.load(identity,current=False)
            roles={'edited-kicad-project.zip':'edited-kicad-project.zip','readback.json':'comparison.json','intake.json':'intake.json'}
            if role not in roles:raise ValueError('Unknown readback download')
            return folder/roles[role]
        paths={'edited-kicad-project.zip':'edited-kicad-project.zip','readback.json':'intake/readback.json','intake.json':'intake/intake.json'}
        if role not in paths:raise ValueError('Unknown readback download')
        folder=self.folder(identity)
        path=folder/paths[role]
        if role=='edited-kicad-project.zip':
            # Verify downloadable saved bytes against the immutable intake.
            receipt=json.loads((folder/'intake/intake.json').read_bytes())
            expected={k[6:]:v for k,v in receipt['files'].items() if k.startswith('saved/')}
            with zipfile.ZipFile(path) as z:
                if set(z.namelist())!=set(expected) or len(z.namelist())!=len(expected):raise ValueError('Saved project ZIP changed')
                for name,pin in expected.items():
                    if hashlib.sha256(z.read(name)).hexdigest()!=pin:raise ValueError('Saved project ZIP changed')
        return path
