"""Repair declared F8 library/pad warnings on a saved project copy.

Use the native footprint writer for local templates, the existing proven
support-pad projection for mechanical lands, and explicit pin data for missing
NC pins. Native netlists verify the terminal delta; complete board comparison
permits only the declared library identities, support labels and NC metadata.
No routed geometry, placement, models or project rules may change.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .. import env
from ..emit import legacy_sch
from ..emit.linked_import import _run
from ..ir.sexpr import parse,dumps,Node,Q,child,children,value
from ..roundtrip.workflow import documents
from ..roundtrip.intake import verify_intake
from . import build as delivery
from .f8_project import repair,put,verify_geometry
from .playground import copy_electronics,project_entrypoints
from .schematic_revision import props,pin_map,uid,terminal_multiset,save,sha


def add_nc_pins(project, declarations):
    """Add explicit NC pins to cached and project-library definitions and instances."""
    project=Path(project);changed=[]
    for spec in declarations:
        number=str(spec['number']);lib_id=spec['library']+':'+spec['symbol'];refs=set(spec['references'])
        definition_pin=Node(['pin','no_connect','line',Node(['at',*map(str,spec['at'])]),
            Node(['length',str(spec['length'])]),
            Node(['name',Q(spec.get('name','NC')),Node(['effects',Node(['font',Node(['size','1.27','1.27'])])])]),
            Node(['number',Q(number),Node(['effects',Node(['font',Node(['size','1.27','1.27'])])])])])
        def extend(definition):
            if any(str(value(p,'number'))==number for b in children(definition,'symbol') for p in children(b,'pin')):
                raise ValueError('Declared new NC pin already exists')
            bodies=[b for b in children(definition,'symbol') if str(b[1]).endswith('_1_1')]
            if len(bodies)!=1:raise ValueError('NC repair requires one declared unit/body')
            bodies[0].append(copy.deepcopy(definition_pin))
        found=set()
        for path in project.rglob('*.kicad_sch'):
            tree=parse(path.read_text(encoding='utf-8-sig'))
            symbols=[s for s in children(tree,'symbol') if value(s,'lib_id')==lib_id]
            if not symbols:continue
            if {props(s)['Reference'] for s in symbols}-refs:raise ValueError('NC repair would affect undeclared instances')
            definition=next(s for s in children(child(tree,'lib_symbols'),'symbol') if s[1]==lib_id)
            extend(definition);anchors=pin_map(tree,refs)
            for symbol in symbols:
                ref=props(symbol)['Reference'];found.add(ref)
                symbol.append(Node(['pin',Q(number),Node(['uuid',Q(uid('f8-nc',value(symbol,'uuid'),number))])]))
                tree.append(Node(['no_connect',Node(['at',*map(str,anchors[ref+'.'+number]['at'])]),
                    Node(['uuid',Q(uid('f8-nc-marker',value(symbol,'uuid'),number))])]))
                changed.append(dict(reference=ref,pin=number))
            path.write_text(dumps(tree)+'\n',encoding='utf-8')
        if found!=refs:raise ValueError('Declared NC references not found')
        table=parse((project/'sym-lib-table').read_text())
        entry=next(x for x in children(table,'lib') if value(x,'name')==spec['library'])
        uri=str(value(entry,'uri'));prefix='${KIPRJMOD}/'
        if not uri.startswith(prefix):raise ValueError('NC repair requires a portable symbol library')
        path=(project/uri[len(prefix):]).resolve();path.relative_to(project.resolve())
        lib=parse(path.read_text(encoding='utf-8-sig'));definition=next(s for s in children(lib,'symbol') if s[1]==spec['symbol'])
        extend(definition);path.write_text(dumps(lib)+'\n',encoding='utf-8')
    return changed


def warning_audit(board,netlist,project):
    """Audit the three reported warning causes against native netlist definitions."""
    from ..autoroute.silk import project_libraries
    libraries=project_libraries(project);xml=ET.parse(netlist).getroot()
    comps={c.get('ref'):c for c in xml.findall('components/comp')}
    definitions={(d.get('lib'),d.get('part')):{p.get('num') for p in d.findall('pins/pin')} for d in xml.findall('libparts/libpart')}
    findings=[]
    for fp in children(parse(Path(board).read_text()),'footprint'):
        ref=props(fp)['Reference'];identity=str(fp[1]);comp=comps[ref];source=comp.find('libsource')
        pins=definitions[(source.get('lib'),source.get('part'))]
        if ':' not in identity:findings.append(dict(reference=ref,kind='unqualified_footprint'))
        else:
            nick,name=identity.split(':',1)
            if nick not in libraries or not (Path(libraries[nick])/(name+'.kicad_mod')).is_file():
                findings.append(dict(reference=ref,kind='missing_library_footprint'))
        if comp.findtext('footprint')!=identity:findings.append(dict(reference=ref,kind='footprint_assignment_mismatch'))
        for pad in children(fp,'pad'):
            if str(pad[1]) and str(pad[1]) not in pins:findings.append(dict(reference=ref,pad=str(pad[1]),kind='pad_absent_from_symbol'))
    return findings


def build(root,plan_path,output):
    from ..fab.gate import run_drc
    root=Path(root).resolve();output=delivery.local(root,str(output));plan=json.loads(Path(plan_path).read_bytes())
    if output.exists():raise ValueError('F8 cleanup output must be new')
    intake=delivery.require_record(root,plan['intake']);verify_intake(intake.parent)
    native=delivery.require_record(root,plan['native'])
    copy_electronics(intake.parent/'saved',output/'project');project=output/'project'
    board,sch,_=project_entrypoints(project);before_board=board.read_text();rules=board.with_suffix('.kicad_pro').read_bytes()
    save(output/'cleanup-plan.json',plan)
    _run([env.kicad_cli(),'sch','export','netlist','--format','kicadxml','-o',output/'before.xml',sch],output/'before.log')
    before_warnings=warning_audit(board,output/'before.xml',project)
    before=parse(before_board);aliases={};library=plan.get('library','ProjectFootprints')
    if not library or any(c in library for c in '/\\:'):raise ValueError('Invalid library name')
    worker=Path(__file__).parents[1]/'emit/footprint_library_worker.py'
    _run([env.kicad_python(),'-I','-X','utf8',worker,board,project,library,env.kicad_version(),output/'component-map.json'],output/'footprints.log')
    mapping=json.loads((output/'component-map.json').read_bytes());selected={}
    for fp in children(before,'footprint'):
        if ':' in str(fp[1]):continue
        ref=props(fp)['Reference'];selected[ref]=mapping[ref]
        aliases[ref]=dict(before=str(fp[1]),after=mapping[ref]['footprint']);fp[1]=Q(mapping[ref]['footprint'])
    board.write_text(dumps(before)+'\n',encoding='utf-8')
    table=parse((project/'fp-lib-table').read_text());table.append(Node(['lib',Node(['name',Q(library)]),
        Node(['type',Q('KiCad')]),Node(['uri',Q('${KIPRJMOD}/'+library+'.pretty')]),Node(['options',Q('')]),Node(['descr',Q('Preserved imported footprints')])]))
    (project/'fp-lib-table').write_text(dumps(table)+'\n',encoding='utf-8')
    legacy_sch.attach_footprints(project,selected)
    projection=repair(project,documents(native),output/'before.xml',references=set(plan['support_references']))
    additions=add_nc_pins(project,plan['nc_pins'])
    _run([env.kicad_cli(),'sch','export','netlist','--format','kicadxml','-o',output/'after.xml',sch],output/'after.log')
    expected=terminal_multiset(output/'before.xml')+Counter((None,row['reference'],row['pin']) for row in additions)
    if expected!=terminal_multiset(output/'after.xml'):raise ValueError('Native terminals changed beyond declared NC additions')
    tree=parse(board.read_text());xml=ET.parse(output/'after.xml').getroot()
    for row in additions:
        ref,pin=row['reference'],row['pin'];fp=next(f for f in children(tree,'footprint') if props(f)['Reference']==ref)
        pad=next(p for p in children(fp,'pad') if str(p[1])==pin)
        if child(pad,'net'):raise ValueError('NC pad was electrically assigned')
        nets=[n for n in xml.findall('nets/net') if any(t.get('ref')==ref and t.get('pin')==pin for t in n.findall('node'))]
        if len(nets)>1 or (nets and not nets[0].get('name','').startswith('unconnected-(')):raise ValueError('NC pin landed on a live net')
        if nets:pad.append(Node(['net',Q(nets[0].get('name'))]))
        put(pad,'pinfunction',Node(['pinfunction',Q('NC')]));put(pad,'pintype',Node(['pintype',Q('no_connect')]))
        units=child(fp,'units')
        if units is not None:
            groups=children(units,'unit')
            if len(groups)!=1:raise ValueError('Unexpected multi-unit footprint')
            pins=child(groups[0],'pins')
            if pin not in map(str,pins[1:]):pins.append(Q(pin))
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    # Reverse only the declared logical edits before the full board comparison.
    proof=copy.deepcopy(tree)
    for fp in children(proof,'footprint'):
        ref=props(fp)['Reference']
        if ref in aliases:fp[1]=Q(aliases[ref]['before'])
        for row in additions:
            if row['reference']!=ref:continue
            pad=next(p for p in children(fp,'pad') if str(p[1])==row['pin'])
            net=child(pad,'net')
            if net is not None:pad.remove(net)
    verify_geometry(before_board,dumps(proof),projection)
    if rules!=board.with_suffix('.kicad_pro').read_bytes():raise ValueError('Project rules changed')
    warnings=warning_audit(board,output/'after.xml',project)
    if warnings:raise ValueError('F8 warning causes remain: '+str(warnings))
    run_drc(board,output/'drc.json',refill_zones=True,schematic_parity=True)
    _run([env.kicad_cli(),'sch','erc','--format','json','--severity-all','--exit-code-violations','-o',output/'erc.json',sch],output/'erc.log')
    report=dict(schema_version=1,inputs=plan,before_board_sha256=sha(intake.parent/'saved'/board.name),
        board_sha256=sha(board),schematic_sha256=sha(sch),footprint_aliases=aliases,
        support_pad_projection=projection,nc_pins_added=additions,physical_geometry_unchanged=True,
        terminal_delta_verified=True,project_rules_unchanged=True,before_warning_causes=before_warnings,
        remaining_warning_causes=warnings,native_gui_f8='not_verified')
    report['outputs']={p.relative_to(project).as_posix():sha(p) for p in project.rglob('*') if p.is_file()}
    verify_intake(intake.parent)
    if sha(native)!=plan['native']['sha256']:raise ValueError('Native support-pad evidence changed')
    save(output/'cleanup-report.json',report);return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('root','plan','out'):parser.add_argument('--'+key,required=True)
    args=parser.parse_args();result=build(args.root,args.plan,args.out)
    print(json.dumps(dict(output=args.out,remaining_warning_causes=result['remaining_warning_causes'],native_gui_f8=result['native_gui_f8'])))
    raise SystemExit(6)
