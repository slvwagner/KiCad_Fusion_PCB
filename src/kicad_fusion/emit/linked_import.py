"""Build and check a complete linked project from existing board and source schematic.

All choices are input data: source paths, project name, model transforms and
optional circular-import/thickness repairs. The builder preserves routed copper,
drills, placements and project rules, supplies local footprint templates, proves
source-terminal parity, repairs full identities, refills and reports native DRC.
Findings remain findings; this builder never grants manufacturing approval.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from .. import env
from ..evidence import digest
from ..ir.sexpr import parse, children, child, value, dumps, Q, Node
from ..ir.kicad import board_components
from ..review.project_links import repair as repair_links
from ..autoroute.boards import _run_worker
from ..verify.copper import read_copper
from . import legacy_sch
from .repair_geometry import repair as repair_geometry


#: The shape a promoted local label gets; it must not add a direction the label never had.
GLOBAL_LABEL_SHAPE = 'passive'

def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def _run(command, log, timeout=120):
    result = env.run_hidden(list(map(str,command)), timeout=timeout,
                            kicad_config_home=Path(log).parent/'engine-profile', crash_dialogs_suppressed=True)
    Path(log).write_text(result.stdout + result.stderr, encoding='utf-8')
    if result.returncode not in (0,5):
        raise ValueError('Engine failed: ' + str(log))
    return result.returncode


def _copper_signature(path):
    return Counter(json.dumps(v, sort_keys=True) for v in read_copper(path) if v['kind'] != 'fill')


def build(config_path, output):
    config_path, output = Path(config_path).resolve(), Path(output).resolve()
    if output.exists(): raise ValueError('Linked project output must be new')
    cfg = json.loads(config_path.read_bytes())
    permitted = {'board','schematic','name','library','expected_version','repairs','models'}
    if set(cfg)-permitted: raise ValueError('Unknown linked-import configuration fields')
    def source(name):
        return (config_path.parent/cfg[name]).resolve()
    original, schematic = source('board'), source('schematic')
    name = cfg.get('name', original.stem)
    library = cfg.get('library','ProjectFootprints')
    if any(c in name+library for c in '/\\:') or name in ('','..') or library in ('','..'):
        raise ValueError('Unsafe project or library name')
    pins={str(p):digest(p) for p in (original, schematic, config_path)}
    for suffix in ('.kicad_pro','.kicad_dru'):
        p=original.with_suffix(suffix)
        if p.exists():pins[str(p)]=digest(p)
    before = _copper_signature(original)
    output.mkdir(parents=True)
    board = output/(name+'.kicad_pcb')
    tree = parse(original.read_text(encoding='utf-8-sig'))
    changes = repair_geometry(tree, **cfg.get('repairs',{}))
    models = cfg.get('models',{})
    model_files = {}
    for fp in children(tree,'footprint'):
        family=str(fp[1]); spec=models.get(family)
        if spec is None:continue
        if children(fp,'model'):raise ValueError('Refusing to replace an existing model assignment')
        path=(config_path.parent/spec['path']).resolve();pin=digest(path);pins[str(path)]=pin
        dest=output/'models'/(pin[:20]+path.suffix.lower());dest.parent.mkdir(exist_ok=True)
        if not dest.exists():shutil.copyfile(path,dest)
        model_files[family]=dict(path=dest.relative_to(output).as_posix(),sha256=pin)
        fp.append(Node(['model',Q('${KIPRJMOD}/'+dest.relative_to(output).as_posix()),
            Node(['offset',Node(['xyz',*map(str,spec.get('offset',[0,0,0]))])]),
            Node(['rotate',Node(['xyz',*map(str,spec.get('rotate',[0,0,0]))])]),
            Node(['scale',Node(['xyz',*map(str,spec.get('scale',[1,1,1]))])])]))
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    for suffix in ('.kicad_pro','.kicad_dru'):
        p=original.with_suffix(suffix)
        if p.exists():shutil.copyfile(p,board.with_suffix(suffix))
    version=cfg['expected_version']
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__).with_name('footprint_library_worker.py'),
          board,output,library,version,output/'component-map.json'],output/'footprint-library.log')
    mapping=json.loads((output/'component-map.json').read_bytes())
    for fp in children(tree,'footprint'):
        ref=next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference')
        fp[1]=Q(mapping[ref]['footprint'])
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    (output/'fp-lib-table').write_text('(fp_lib_table (version 7) (lib (name '+json.dumps(library)+') (type "KiCad") (uri "${KIPRJMOD}/'+library+'.pretty") (options "") (descr "Project footprints")))\n',encoding='utf-8')
    conversion=legacy_sch.convert_schematic(schematic,output,name)
    legacy_sch.attach_footprints(output,mapping)
    # The schematic wrapper changes only a drawing-sheet path. Preserve the
    # original project bytes and provide that same wrapper name in the copy.
    original_project=original.with_suffix('.kicad_pro')
    if original_project.exists():
        layout=json.loads(original_project.read_bytes()).get('schematic',{}).get('page_layout_descr_file')
        if layout and not Path(layout).is_absolute():
            destination=(output/layout).resolve();destination.relative_to(output)
            emitted=output/(name+'.kicad_wks')
            if emitted.exists() and emitted!=destination:
                destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(emitted,destination)
        shutil.copyfile(original_project,board.with_suffix('.kicad_pro'))
    # Source EAGLE net names are global. Preserve them in the complete linked
    # project, so no PCB/netclass names need to be rewritten after conversion.
    for path in (output/'sheets').glob('*.kicad_sch'):
        sch=parse(path.read_text(encoding='utf-8'))
        for label in children(sch,'label'):
            # a local label states no direction; ``passive`` is the global shape that adds none,
            # so ERC checks the same connections as before (``input`` made every net an input)
            label[0]='global_label';label.append(Node(['shape',GLOBAL_LABEL_SHAPE]))
        path.write_text(dumps(sch)+'\n',encoding='utf-8')
    cli=env.kicad_cli()
    parity=[]
    for truth in legacy_sch.sheet_truth(schematic):
        index=truth['index']; sheet=output/truth['path']; net=sheet.with_suffix('.netlist.xml')
        _run([cli,'sch','export','netlist','--format','kicadxml','-o',net,sheet],output/('sheet-'+str(index)+'.log'))
        verdict=legacy_sch.compare_sheet_netlist(truth['nodes'],net)
        parity.append(dict(sheet=index,terminals=verdict['eagle_pinrefs'],missing=verdict['missing'],extra=verdict['extra']))
    write_json(output/'source-parity.json',dict(inputs=pins,sheets=parity))
    if any(row['missing'] or row['extra'] for row in parity):raise ValueError('Source schematic parity failed; candidate retained')
    root_sch=output/(name+'.kicad_sch');netlist=output/'engine.xml'
    _run([cli,'sch','export','netlist','--format','kicadxml','-o',netlist,root_sch],output/'netlist.log')
    net=ET.parse(netlist).getroot();physical={c.get('ref'):c for c in net.findall('components/comp') if not any(p.get('name')=='exclude_from_board' for p in c.findall('property'))}
    if physical.keys()!=mapping.keys():raise ValueError('Physical schematic/board references differ')
    # Compare every physical terminal, not only net or component totals.
    intended=Counter((n.get('name'),p.get('ref'),p.get('pin')) for n in net.findall('nets/net') for p in n.findall('node') if p.get('ref') in physical)
    actual=Counter((r['net'],r['reference'],r['name']) for r in read_copper(board) if r['kind']=='pad' and r['net'] and r['name'])
    if intended!=actual:raise ValueError('Physical source/board terminal multiset differs')
    metadata=[]
    for fp in children(tree,'footprint'):
        props={str(p[1]):p for p in children(fp,'property')};ref=str(props['Reference'][2]);target=physical[ref].findtext('value','')
        if str(props['Value'][2])!=target:
            metadata.append(dict(reference=ref,before=str(props['Value'][2]),after=target));props['Value'][2]=Q(target)
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    linked=output/'linked-board.tmp';identity=repair_links(board,netlist,output,linked);linked.replace(board)
    refill=_run_worker('verify',board)
    if _copper_signature(board)!=before:raise ValueError('Routed copper/pad geometry changed; candidate retained')
    drc=output/'drc.json';erc=output/'erc.json'
    _run([cli,'pcb','drc','--format','json','--severity-all','--schematic-parity','--exit-code-violations','-o',drc,board],output/'drc.log')
    _run([cli,'sch','erc','--format','json','--severity-all','--exit-code-violations','-o',erc,root_sch],output/'erc.log')
    for path,pin in pins.items():
        if digest(path)!=pin:raise ValueError('Input changed during linked project build')
    for suffix in ('.kicad_pro','.kicad_dru'):
        old=original.with_suffix(suffix)
        if old.exists() and digest(old)!=digest(board.with_suffix(suffix)):raise ValueError('Project rules/settings changed')
    report=dict(schema_version=1,inputs=pins,engine=version,changes=changes,value_metadata=metadata,
                source_terminal_parity=True,physical_terminal_parity=True,copper_and_pads_preserved=True,
                identity=identity,refill=refill,model_files=model_files,manufacturing_approved=False,
                native_editor_update='not_verified',board_sha256=digest(board),schematic_sha256=digest(root_sch),
                drc=json.loads(drc.read_bytes()),erc=json.loads(erc.read_bytes()))
    write_json(output/'repair-report.json',report)
    return report


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__.splitlines()[0]);ap.add_argument('--config',type=Path,required=True);ap.add_argument('--out',type=Path,required=True);args=ap.parse_args(argv)
    try:
        report=build(args.config,args.out)
        drc=report['drc'];violations=len(drc.get('violations',[]))+len(drc.get('unconnected_items',[]))+len(drc.get('schematic_parity',[]))
        erc_count=sum(len(s.get('violations',[])) for s in report['erc'].get('sheets',[]))
        print(json.dumps(dict(output=str(args.out),drc_findings=violations,erc_findings=erc_count,
                             source_parity=True,physical_parity=True,live_update_paths=report['identity']['live_update_paths'])))
        return 5 if violations or erc_count else 6
    except (ValueError,OSError,KeyError,env.ConfigError) as error:
        print(json.dumps({'error':str(error)}));return 2


if __name__=='__main__':raise SystemExit(main())
