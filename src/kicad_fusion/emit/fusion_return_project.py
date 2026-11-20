"""Import a prepared native return into an isolated, linked KiCad project.

Native sheets and library definitions govern the import. The previous project's
rules and explicitly retained portable model assignments are carried forward.
Engine findings are evidence, never suppressed or treated as acceptance.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from .. import env
from ..evidence import digest
from ..ir.sexpr import parse, dumps, child, children, value, Q, Node
from ..ir.kicad import board_components
from ..roundtrip.workflow import documents
from ..review.project_links import repair as repair_links
from ..review.f8_project import repair as repair_pads
from ..review.assembly_models import inventory
from ..autoroute.boards import _run_worker
from .linked_import import _run, write_json
from .kicad_pcb import import_board
from . import legacy_sch


def properties(fp):
    return {str(p[1]):str(p[2]) for p in children(fp,'property')}


def align_nets(board,netlist,pcb_netlist=None):
    """Rename complete physical terminal partitions, preserving all drawn labels."""
    tree=parse(board.read_text(encoding='utf-8-sig'));actual={};wanted={};singletons={}
    pcb_names={}
    if pcb_netlist is not None:
        for net in children(child(pcb_netlist,'nets'),'net'):
            key=frozenset((str(value(p,'ref')),str(value(p,'pin'))) for p in children(net,'node'))
            pcb_names[key]=str(value(net,'name'))
    refs={properties(fp)['Reference'] for fp in children(tree,'footprint')}
    for fp in children(tree,'footprint'):
        for pad in children(fp,'pad'):
            n=child(pad,'net')
            if n:actual.setdefault(str(n[-1]),Counter())[(properties(fp)['Reference'],str(pad[1]))]+=1
    for net in netlist.findall('nets/net'):
        key=frozenset((p.get('ref'),p.get('pin')) for p in net.findall('node'))
        name=pcb_names[key] if pcb_netlist is not None else net.get('name')
        if net.get('name').startswith('unconnected-('):
            if len(key)!=1:raise ValueError('Unexpected shared unconnected net')
            singletons.update({p:name for p in key});continue
        pins=Counter((p.get('ref'),p.get('pin')) for p in net.findall('node') if p.get('ref') in refs)
        if pins:wanted[name]=pins
    mapping={}
    for name,pins in actual.items():
        candidates=[n for n,p in wanted.items() if p==pins]
        if len(candidates)!=1:raise ValueError('Source/engine terminal partition mismatch: '+name)
        mapping[name]=candidates[0]
    if set(mapping.values())!=set(wanted) or len(mapping)!=len(wanted):raise ValueError('Source/engine net coverage differs')
    def rename(node):
        if node[0] in ('net','net_name') and str(node[-1]) in mapping:node[-1]=Q(mapping[str(node[-1])])
        for c in node:
            if isinstance(c,list):rename(c)
    rename(tree);board.write_text(dumps(tree)+'\n',encoding='utf-8')
    for fp in children(tree,'footprint'):
        for pad in children(fp,'pad'):
            key=(properties(fp)['Reference'],str(pad[1]))
            if key in singletons:
                if child(pad,'net'):raise ValueError('Unconnected schematic terminal has board copper')
                pad.append(Node(['net',Q(singletons[key])]))
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    return mapping


def build(prepared,previous_board,output):
    prepared,previous_board,output=map(lambda p:Path(p).resolve(),(prepared,previous_board,output))
    if output.exists():raise ValueError('Return project output must be new')
    intake=json.loads((prepared/'intake.json').read_bytes())
    for name,pin in intake.get('outputs',{}).items():
        if digest(prepared/name)!=pin:raise ValueError('Prepared intake output changed')
    for path,pin in intake['inputs'].items():
        if digest(Path(path))!=pin:raise ValueError('Prepared intake source changed')
    if not intake['retain_existing_kicad_models']:raise ValueError('Portable model reuse needs explicit authorization')
    sources=[prepared/'accepted.f3z',prepared/'import.sch',prepared/'import.brd',prepared/'intake.json',previous_board]
    sources.extend(p for suffix in ('.kicad_pro','.kicad_dru') if (p:=previous_board.with_suffix(suffix)).exists())
    pins={str(p):digest(p) for p in sources};models=inventory(previous_board)
    output.mkdir(parents=True);project=output/'project';project.mkdir();name=previous_board.stem
    board=project/previous_board.name
    imported=import_board(prepared/'import.brd',board)
    tree=parse(board.read_text(encoding='utf-8-sig'))
    old=parse(previous_board.read_text(encoding='utf-8-sig'))
    from .import_identity import reconcile
    original_settings=json.loads(previous_board.with_suffix('.kicad_pro').read_bytes())
    native=documents(prepared/'accepted.f3z')
    import_identity=reconcile(tree,old,native['brd'],original_settings)
    oldparts={properties(f)['Reference']:f for f in children(old,'footprint')}
    for fp in children(tree,'footprint'):
        ref=properties(fp)['Reference']
        if ref not in oldparts:raise ValueError('New component requires an explicit model policy: '+ref)
        source=oldparts[ref]
        # Model coordinates are local to the footprint; preserve transforms
        # only for the same local orientation and board face.
        if value(fp,'layer')!=value(source,'layer'):raise ValueError('Model reuse changed board face: '+ref)
        angle=lambda f:float(child(f,'at')[3]) if len(child(f,'at'))>3 else 0
        if abs((angle(fp)-angle(source)+180)%360-180)>1e-6:raise ValueError('Model reuse requires a local frame transform: '+ref)
        for model in children(source,'model'):
            raw=str(model[1]);relative=raw.removeprefix('${KIPRJMOD}/')
            src=(previous_board.parent/relative).resolve();src.relative_to(previous_board.parent)
            target=project/relative;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src,target);pins[str(src)]=digest(src);fp.append(copy.deepcopy(model))
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    library='ProjectFootprints';version=env.run_hidden([str(env.kicad_cli()),'--version']).stdout.strip()
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__).with_name('footprint_library_worker.py'),board,project,library,version,output/'component-map.json'],output/'footprint-library.log')
    mapping=json.loads((output/'component-map.json').read_bytes())
    for fp in children(tree,'footprint'):fp[1]=Q(mapping[properties(fp)['Reference']]['footprint'])
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    (project/'fp-lib-table').write_text('(fp_lib_table (version 7) (lib (name "'+library+'") (type "KiCad") (uri "${KIPRJMOD}/'+library+'.pretty") (options "") (descr "Imported native footprints")))\n',encoding='utf-8')
    conversion=legacy_sch.convert_schematic(prepared/'import.sch',project,name,board_components(board))
    legacy_sch.attach_footprints(project,mapping)
    cli=env.kicad_cli();net=output/'engine.xml';root=project/(name+'.kicad_sch')
    _run([cli,'sch','export','netlist','--format','kicadxml','-o',net,root],output/'netlist.log')
    pcbnet=output/'engine.net'
    _run([cli,'sch','export','netlist','--format','kicadsexpr','-o',pcbnet,root],output/'pcb-netlist.log')
    names=align_nets(board,ET.parse(net).getroot(),parse(pcbnet.read_text(encoding='utf-8-sig')))
    if any(a!=b for a,b in names.items()) and (original_settings.get('net_settings',{}).get('netclass_patterns') or previous_board.with_suffix('.kicad_dru').exists()):
        raise ValueError('Net-specific rule translation requires explicit review')
    linked=output/'linked.tmp';identity=repair_links(board,net,project,linked);linked.replace(board)
    pads=repair_pads(project,documents(prepared/'accepted.f3z'),net)
    # Preserve exact settings and exclusions. A fresh import changes item UUIDs;
    # exclusion applicability is separately reported, never silently discarded.
    for suffix in ('.kicad_pro','.kicad_dru'):
        source=previous_board.with_suffix(suffix)
        if source.exists():shutil.copyfile(source,board.with_suffix(suffix))
    refill=_run_worker('verify',board)
    for suffix in ('.kicad_pro','.kicad_dru'):
        source=previous_board.with_suffix(suffix)
        if source.exists():shutil.copyfile(source,board.with_suffix(suffix))
    for kind,target,options in [('drc',board,['pcb','drc','--schematic-parity']),('erc',root,['sch','erc'])]:
        _run([cli,*options,'--format','json','--severity-all','--exit-code-violations','-o',output/(kind+'.json'),target],output/(kind+'.log'))
    if any(digest(Path(p))!=pin for p,pin in pins.items()):raise ValueError('Source changed during return import')
    report=dict(inputs=pins,imported=imported,conversion=conversion,identity=identity,pad_projection=pads,
                net_names=names,models_retained=models,refill=refill,
                import_identity=import_identity,native_f8='not_verified',
                model_family_aliases={ref:dict(before=str(oldparts[ref][1]),after=data['footprint']) for ref,data in mapping.items()},
                before_board_sha256=pins[str(previous_board)],board_sha256=digest(board),
                drc=json.loads((output/'drc.json').read_bytes()),erc=json.loads((output/'erc.json').read_bytes()))
    from .fusion_bindings import capture
    write_json(output/'native-library-bindings.json',capture(root,documents(prepared/'accepted.f3z')))
    write_json(output/'return-project.json',report);return report


def main():
    ap=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('prepared','previous-board','output'):ap.add_argument('--'+key,type=Path,required=True)
    args=ap.parse_args()
    try:report=build(args.prepared,args.previous_board,args.output)
    except (ValueError,OSError,RuntimeError,KeyError,ET.ParseError) as error:
        print(json.dumps(dict(error=str(error),published=False)));return 2
    counts={k:len(report['drc'].get(k,[])) for k in ('violations','unconnected_items','schematic_parity')}
    print(json.dumps(counts));return 5 if any(counts.values()) else 6


if __name__=='__main__':raise SystemExit(main())
