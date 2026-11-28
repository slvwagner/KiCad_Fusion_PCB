"""Immutable KiCad-native ground-truth revisions with a checked library catalog.

A revision also carries the Fusion-side inputs of the review's export (``native/``: the owner's
native template with stack, rules and library identities, the library binding registry, the
owner's managed library), so KiCad AND Fusion files can be generated from the revision alone
(``review.truth_regenerate`` checks it).

An accepted project seeds a revision. Its placed symbol/footprint definitions
are authoritative for this revision, including intentional local overrides.
Both CAD exporters consume that same revision. No CAD editor has an independently
advancing library pointer; future edits must enter the accepted intake first.
Native export/load operations after capture must use a generated working copy;
even read-only CLI operations can write project-local view settings.
"""
import copy
import hashlib
import json
from pathlib import Path
import shutil
from .. import env
from ..emit import footprint_library_worker
from ..emit.linked_import import _run
from ..review.kicad_package import PROJECT_SUFFIXES,PROJECT_TABLES,project_models,external_models
from ..review import build as delivery
from ..review.schematic_revision import save,sha,props
from .sexpr import parse,child,children,value,dumps,Node,Q



#: library nickname given to footprints that carry none (imported boards)
UNNAMED_FOOTPRINT_LIBRARY='ProjectFootprints'

def leaf(name):
    if not name or any(v in name for v in ('/','\\',':')) or name in ('.','..'):
        raise ValueError('Library identifier cannot be used as a local filename')
    return name


def symbols(project):
    """Current embedded definitions, keyed by stable library identifier."""
    definitions={};instances=[]
    for path in sorted(Path(project).rglob('*.kicad_sch')):
        tree=parse(path.read_text(encoding='utf-8-sig'))
        used={str(value(s,'lib_id')) for s in children(tree,'symbol')}
        for definition in children(child(tree,'lib_symbols') or [],'symbol'):
            identity=str(definition[1])
            if identity not in used:continue
            if identity in definitions and dumps(definitions[identity])!=dumps(definition):
                raise ValueError('One library identity has conflicting embedded definitions: '+identity)
            definitions[identity]=definition
        for instance in children(tree,'symbol'):
            instances.append(dict(reference=props(instance).get('Reference'),symbol=str(value(instance,'lib_id')),
                                  unit=int(value(instance,'unit',1)),sheet=path.relative_to(project).as_posix()))
    return definitions,instances


def materialize_symbols(project,definitions):
    """Make project-local libraries hold the accepted definitions.

    A library file the project already has (captured with it) is the authority and is kept whole:
    every symbol, used or not, and every property -- writing it from the schematic's embedded
    copies dropped newer properties and unused symbols (LIB-1). Each used definition is compared
    with the library's: ``library_definition`` is ``same``, ``differs`` or ``absent`` (the
    schematic's copy is what the design uses; a difference is recorded, never resolved silently).
    Only a library the project lacks is written, from the embedded copies. The library table keeps
    the entries it has and gains the missing ones."""
    by_library={};records={}
    for identity,definition in definitions.items():
        nick,name=identity.split(':',1);leaf(nick)
        out=copy.deepcopy(definition);out[1]=Q(name)
        for body in children(out,'symbol'):
            body[1]=Q(name+'_'+'_'.join(str(body[1]).rsplit('_',2)[1:]))
        by_library.setdefault(nick,[]).append(out)
        records[identity]=dict(id='symbol-'+hashlib.sha256(identity.encode()).hexdigest()[:20],
                               definition_sha256=hashlib.sha256(dumps(out).encode()).hexdigest(),
                               library=nick+'.kicad_sym',name=name,
                               pins=[dict(number=str(value(p,'number')),name=str(value(p,'name')),electrical_type=str(p[1]))
                                     for b in children(out,'symbol') for p in children(b,'pin')])
    table_path=project/'sym-lib-table'
    table=parse(table_path.read_text(encoding='utf-8')) if table_path.is_file() else Node(['sym_lib_table',Node(['version','7'])])
    listed={str(value(lib,'name')) for lib in children(table,'lib')}
    for nick,entries in sorted(by_library.items()):
        path=project/(nick+'.kicad_sym')
        if path.is_file():
            held={str(d[1]):dumps(d) for d in children(parse(path.read_text(encoding='utf-8')),'symbol')}
            for out in entries:
                identity=nick+':'+str(out[1])
                found=held.get(str(out[1]))
                records[identity]['library_authority']='project library'
                records[identity]['library_definition']='absent' if found is None else 'same' if found==dumps(out) else 'differs'
        else:
            lib=Node(['kicad_symbol_lib',Node(['version','20251024']),Node(['generator',Q('kicad_fusion')]),*entries])
            path.write_text(dumps(lib),encoding='utf-8')
            for out in entries:records[nick+':'+str(out[1])]['library_authority']='written from the schematic'
            # the written file is this nick's library now: an entry pointing elsewhere is replaced
            for old in [lib for lib in children(table,'lib') if str(value(lib,'name'))==nick]:table.remove(old)
            listed.discard(nick)
        if nick not in listed:
            table.append(Node(['lib',Node(['name',Q(nick)]),Node(['type',Q('KiCad')]),Node(['uri',Q('${KIPRJMOD}/'+nick+'.kicad_sym')]),Node(['options',Q('')]),Node(['descr',Q('Ground-truth definitions')])]))
    table_path.write_text(dumps(table),encoding='utf-8')
    return records


def footprint_definition(definition,name):
    """Separate placed-field/UUID identity from reusable footprint geometry."""
    definition=copy.deepcopy(definition);definition[1]=Q(name)
    definition[:]=[v for v in definition if not isinstance(v,list) or v[0]!='property']
    def strip(node):
        if not isinstance(node,list):return
        node[:]=[v for v in node if not isinstance(v,list) or v[0]!='uuid']
        for v in node:strip(v)
    strip(definition)
    for field,text,y,layer in [('Reference','REF**',-2,'F.SilkS'),('Value',name,2,'F.Fab')]:
        definition.append(Node(['property',Q(field),Q(text),Node(['at','0',str(y),'0']),Node(['layer',Q(layer)]),Node(['effects',Node(['font',Node(['size','1','1'])])])]))
    return definition


#: the Fusion-side inputs a revision carries: the owner's native template (stack, rules, library
#: identities), the library binding registry, and the owner's managed library
NATIVE_ROLES=(('template','template.f3z'),('library_binding_registry','library-bindings.json'),('models3d_library','managed-library.flbr'))


def native_inputs(root,cfg):
    """The Fusion-side inputs of the review's export config, verified by hash; empty without one."""
    if 'fusion_export_config' not in cfg.get('inputs',{}):return {}
    config=json.loads(delivery.require_record(root,cfg['inputs']['fusion_export_config']).read_bytes())
    found={role:dict(path=delivery.require_record(root,config[role]),sha256=config[role]['sha256']) for role,_ in NATIVE_ROLES if config.get(role)}
    if config.get('standalone_library'):found['standalone_library']=config['standalone_library']
    # the export policy itself (layers, rules, output choices) defines the Fusion output too: it is
    # archived with the revision and part of its identity (GT5)
    found['export_config']=dict(path=delivery.require_record(root,cfg['inputs']['fusion_export_config']),
                                sha256=cfg['inputs']['fusion_export_config']['sha256'])
    return found


def store_native(root,folder,native):
    """Copy the Fusion-side inputs into the revision so it alone can regenerate both CAD files."""
    if not native:return None
    out=folder/'native';out.mkdir();record={}
    for role,name in NATIVE_ROLES:
        if role in native:
            shutil.copyfile(native[role]['path'],out/name)
            if sha(out/name)!=native[role]['sha256']:raise ValueError('Native input changed during capture: '+role)
            record[role]='native/'+name
    if 'standalone_library' in native:record['standalone_library']=native['standalone_library']
    if 'export_config' in native:
        shutil.copyfile(native['export_config']['path'],out/'export-config.json')
        if sha(out/'export-config.json')!=native['export_config']['sha256']:raise ValueError('Export config changed during capture')
        record['export_config']='native/export-config.json'
    return record


def project_files(source):
    """Every file of a KiCad project that defines the design (project files, library tables and
    the 3D models inside the project), the set a revision pins and regeneration compares."""
    source=Path(source)
    files=[p for p in source.rglob('*') if p.is_file() and (p.suffix in PROJECT_SUFFIXES or p.name in PROJECT_TABLES or p.name=='pad-projection.json')]
    for name in project_models(source,[p for p in files if p.suffix in ('.kicad_pcb','.kicad_mod')]):
        model=(source/name).resolve();model.relative_to(source)
        if not model.is_file():raise ValueError('Ground-truth model is missing')
        if model not in files:files.append(model)
    return sorted(files)


def capture(root,cfg):
    root=Path(root).resolve();board=delivery.require_record(root,cfg['inputs']['board']);sch=delivery.require_record(root,cfg['inputs']['schematic'])
    if sch.parent!=board.parent:raise ValueError('Ground truth requires one complete paired project')
    source=board.parent
    files=project_files(source)
    outside=external_models(source,[p for p in files if p.suffix in ('.kicad_pcb','.kicad_mod')])
    pins={p.relative_to(source).as_posix():sha(p) for p in files}
    native_in=native_inputs(root,cfg)
    identity=hashlib.sha256(delivery.encode(dict(files=pins,native={k:v['sha256'] for k,v in native_in.items() if isinstance(v,dict)},
        tool=sha(Path(__file__)),worker=sha(Path(footprint_library_worker.__file__)),engine=env.kicad_version()))).hexdigest()
    folder=root/'ground-truth'/identity;receipt=folder/'ground-truth.json'
    if not folder.exists():
        project=folder/'project';project.mkdir(parents=True)
        for name in pins:
            target=project/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/name,target)
        definitions,instances=symbols(project)
        symbol_catalog=materialize_symbols(project,definitions)
        native=folder/'footprint-export';native.mkdir()
        _run([env.kicad_python(),'-I',str(Path(footprint_library_worker.__file__)),board,native,'TruthFootprints',env.kicad_version(),folder/'footprint-map.json'],folder/'footprint-export.log')
        exported=json.loads((folder/'footprint-map.json').read_bytes())
        tree=parse(board.read_text());fp_catalog={};tables={};written={}
        for fp in children(tree,'footprint'):
            ref=props(fp)['Reference'];identity_fp=str(fp[1])
            # A footprint imported without a library nickname (EAGLE/Fusion import) is
            # captured into a project library of its own instead of being refused.
            if ':' not in identity_fp:identity_fp=UNNAMED_FOOTPRINT_LIBRARY+':'+identity_fp
            nick,name=identity_fp.split(':',1);leaf(nick);leaf(name)
            generated=exported[ref]['footprint'].split(':',1)[1]
            definition=parse((native/'TruthFootprints.pretty'/(generated+'.kicad_mod')).read_text())
            definition=footprint_definition(definition,name)
            # 3D models are per placed part (two parts of one footprint may carry two
            # extracted bodies); the catalog keeps them per instance, the shared library
            # definition carries none, so one footprint identity stays one definition.
            for model in list(children(definition,'model')):definition.remove(model)
            data=dumps(definition)
            if identity_fp in written and written[identity_fp]!=data:
                if nick!=UNNAMED_FOOTPRINT_LIBRARY:
                    raise ValueError('One footprint identity has distinct placed overrides: '+identity_fp)
                # An imported footprint without a library has no shared definition to
                # honour: each distinct placed variant becomes its own named definition.
                name=name+'__'+hashlib.sha256(data.encode()).hexdigest()[:6]
                identity_fp=nick+':'+name
                definition[1]=Q(name);data=dumps(definition)
            written[identity_fp]=data
            target=project/(nick+'.pretty')/(name+'.kicad_mod');target.parent.mkdir(exist_ok=True);target.write_text(data,encoding='utf-8')
            tables[nick]=nick+'.pretty'
            fp_catalog[ref]=dict(id='device-'+hashlib.sha256(ref.encode()).hexdigest()[:20],footprint=identity_fp,
                                 footprint_file=target.relative_to(project).as_posix(),
                                 instance_properties=props(fp),
                                 pins=[dict(number=str(p[1]),net=str(child(p,'net')[-1]) if child(p,'net') else None) for p in children(fp,'pad')],
                                 models=[str(m[1]) for m in children(fp,'model')])
        table=Node(['fp_lib_table',Node(['version','7'])])
        for nick,directory in sorted(tables.items()):
            table.append(Node(['lib',Node(['name',Q(nick)]),Node(['type',Q('KiCad')]),Node(['uri',Q('${KIPRJMOD}/'+directory)]),Node(['options',Q('')]),Node(['descr',Q('Ground-truth footprints')])]))
        (project/'fp-lib-table').write_text(dumps(table),encoding='utf-8')
        catalog=dict(schema_version=1,source_format='KiCad-native',symbols=symbol_catalog,devices=fp_catalog,instances=instances)
        save(folder/'library-catalog.json',catalog)
        validation=[]
        for kind,paths in [('sym',sorted({project/r['library'] for r in symbol_catalog.values()})),
                           ('fp',[project/d for d in sorted(tables.values())])]:
            for library in paths:
                out=folder/'library-validation'/(kind+'-'+library.stem)
                out.mkdir(parents=True)
                _run([env.kicad_cli(),kind,'export','svg','--output',out,library],out/'native-export.log')
                plots=list(out.glob('*.svg'))
                if not plots:raise ValueError('Native engine produced no library validation plots')
                validation.append(dict(kind=kind,library=library.relative_to(project).as_posix(),
                                       native_load='passed',plots={p.name:sha(p) for p in plots}))
        save(folder/'library-validation.json',validation)
        native_record=store_native(root,folder,native_in)
        for name,pin in pins.items():
            if sha(source/name)!=pin:raise ValueError('Accepted source changed during capture')
        if sha(project/board.name)!=sha(board) or sha(project/sch.name)!=sha(sch):raise ValueError('Ground-truth capture changed design geometry')
        save(receipt,dict(schema_version=1,id=identity,source_format='KiCad-native accepted design',native_engine_access='generated_working_copy_only',
             source_files=pins,board='project/'+board.name,schematic='project/'+sch.name,
             project='project/'+board.with_suffix('.kicad_pro').name,library_catalog='library-catalog.json',native=native_record,
             external_models=outside,
             files={p.relative_to(folder).as_posix():sha(p) for p in folder.rglob('*') if p.is_file()}))
    if not receipt.exists():raise ValueError('Incomplete ground-truth revision; inspect diagnostics')
    bound=cfg['inputs'].get('ground_truth')
    if bound and delivery.local(root,bound['path'])==receipt:delivery.require_record(root,bound)
    report=json.loads(receipt.read_bytes())
    if report['source_files']!=pins:raise ValueError('Ground-truth source manifest changed')
    if {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}!=set(report['files'])|{'ground-truth.json'}:
        raise ValueError('Ground-truth file set changed')
    for name,pin in report['files'].items():
        if sha(delivery.local(folder,name))!=pin:raise ValueError('Ground-truth revision changed: '+name)
    return folder,report


def bind(root):
    """Capture the review's current project as a ground-truth revision and record it in the
    review (``ground_truth`` and ``library_catalog`` inputs), as the native export does after its
    own capture. For a review that has no native export yet (a playground made from a Fusion
    design): its revision then exists, and carries every model inside the project."""
    root=Path(root).resolve();source=root/'review-source.json'
    before=source.read_bytes();cfg=json.loads(before)
    folder,report=capture(root,cfg)
    if source.read_bytes()!=before:raise ValueError('Review source changed during capture')
    cfg['inputs']['ground_truth']=delivery.record(root,folder/'ground-truth.json')
    cfg['inputs']['library_catalog']=delivery.record(root,folder/'library-catalog.json')
    delivery.atomic_json(source,cfg,expected=before)
    models=[name for name in report['source_files'] if name.lower().endswith(('.step','.stp','.wrl'))]
    return dict(id=report['id'],path=folder.relative_to(root).as_posix(),files=len(report['source_files']),
                models=sorted(models),external_models=report.get('external_models',[]))


def main(argv=None):
    import argparse,sys
    ap=argparse.ArgumentParser(description='Capture the review project as a ground-truth revision and bind it')
    ap.add_argument('--root',required=True)
    a=ap.parse_args(argv)
    try:
        print(json.dumps(bind(a.root),indent=2));return 0
    except (ValueError,OSError,KeyError) as error:
        print(json.dumps({'error':str(error)}),file=sys.stderr);return 2


if __name__=='__main__':
    raise SystemExit(main())
