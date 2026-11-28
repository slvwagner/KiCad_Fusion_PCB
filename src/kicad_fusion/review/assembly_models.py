"""Attach portable models from checked vendor STEP, source assemblies and libraries.

Existing component occurrence origins/rotations must match the PCB. Extract the
unplaced product with its attributes, not a guessed replacement body. Added parts
retain their declared library models. Source board thickness remains a separately
reported discrepancy; this does not certify enclosure fit or manufacturer models.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import math


def inventory(board_path):
    """Verify saved project-relative models without changing assignments or CAD."""
    from ..ir.sexpr import parse,children,child
    from .step3d import board_parts
    board_path=Path(board_path).resolve();parts,thickness=board_parts(board_path)
    records=[]
    for fp in children(parse(board_path.read_text(encoding='utf-8-sig')),'footprint'):
        ref=next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference')
        nodes=children(fp,'model')
        if not nodes:continue
        if len(nodes)!=1:raise ValueError('Saved review requires one model per footprint: '+ref)
        node=nodes[0];raw=str(node[1]);prefix='${KIPRJMOD}/'
        if not raw.startswith(prefix):raise ValueError('Saved review model must be portable: '+ref)
        path=(board_path.parent/raw[len(prefix):]).resolve();path.relative_to(board_path.parent)
        if not path.is_file():raise ValueError('Saved model missing: '+ref)
        transform={}
        for key,default in [('offset',[0,0,0]),('rotate',[0,0,0]),('scale',[1,1,1])]:
            vector=child(child(node,key) or [],'xyz')
            transform[key]=list(map(float,vector[1:])) if vector else default
        records.append(dict(reference=ref,path=path.relative_to(board_path.parent).as_posix(),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),transform=transform,
            origin='Saved KiCad model assignment preserved; qualification separate'))
    return dict(models=records,missing_models=sorted(set(parts)-{row['reference'] for row in records}),
        kicad_board_thickness_mm=thickness,source_thickness_reconciliation='not_verified',
        enclosure_clearance='not_verified',board_sha256=hashlib.sha256(board_path.read_bytes()).hexdigest())


def check_contact_landings(footprint, contact_bounds, offset=(0,0,0), rotation=(0,0,0)):
    """Named STEP contact centres must land on the correspondingly numbered pad.

    This screen currently supports unrotated STEP assignments on rectangular pads.
    STEP is Y-up; the footprint's local Y points down. It is not a solder-joint test.
    """
    from ..ir.sexpr import children,child
    if any(rotation):raise ValueError('Contact verification requires an unrotated model assignment')
    result={}
    for pin,bounds in contact_bounds.items():
        x=(bounds[0]+bounds[3])/2+offset[0];y=-((bounds[1]+bounds[4])/2+offset[1])
        matches=[]
        for pad in children(footprint,'pad'):
            if str(pad[1])!=pin or not any('.Cu' in str(l) for l in child(pad,'layers')[1:]):continue
            if pad[3] not in ('rect','roundrect'):raise ValueError('Contact screen requires rectangular pads')
            at=child(pad,'at');a=math.radians(float(at[3]) if len(at)>3 else 0)
            dx,dy=x-float(at[1]),y-float(at[2]);px=dx*math.cos(a)-dy*math.sin(a);py=dx*math.sin(a)+dy*math.cos(a)
            w,h=map(float,child(pad,'size')[1:3])
            if abs(px)<=w/2 and abs(py)<=h/2:matches.append(math.hypot(dx,dy))
        if not matches:raise ValueError('STEP contact misses its numbered copper pad: '+pin)
        result[pin]=dict(centre_local_board_mm=[x,y],pad_centre_distance_mm=min(matches))
    return result


def check_step_geometry(path, expected_bounds, contact_bounds, tolerance=0.002):
    """Check declared package dimensions and each named contact against STEP solids.

    Contact boxes come from the qualified package drawing in STEP's local frame.
    This is a dimensional/placement screen, not complete manufacturer qualification.
    """
    from ..emit.fab_outlines import _ocp
    _ocp()
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    reader=STEPControl_Reader()
    if int(reader.ReadFile(str(path)))!=1 or not reader.TransferRoots():raise ValueError('Cannot read assigned STEP')
    box=Bnd_Box();BRepBndLib.AddOptimal_s(reader.OneShape(),box,False,False)
    bounds=list(box.Get())
    if len(expected_bounds)!=6 or max(abs(a-b) for a,b in zip(bounds,expected_bounds))>tolerance:
        raise ValueError('Assigned model dimensions differ from declared package')
    solids=[];ex=TopExp_Explorer(reader.OneShape(),TopAbs_SOLID)
    while ex.More():
        box=Bnd_Box();BRepBndLib.AddOptimal_s(ex.Current(),box,False,False);solids.append(list(box.Get()));ex.Next()
    found={};used=set()
    for pin,expected in contact_bounds.items():
        matches=[i for i,b in enumerate(solids) if len(expected)==6 and max(abs(a-c) for a,c in zip(b,expected))<=tolerance]
        if len(matches)!=1 or matches[0] in used:raise ValueError('Assigned model contact absent or ambiguous: '+pin)
        found[pin]=solids[matches[0]];used.add(matches[0])
    return dict(bounds_mm=bounds,contact_solids_mm=found,solid_count=len(solids),
        scope='Declared package bounds and individual contact-solid bounds checked; full shape qualification separate')


def assign_models(root, board_path, assignments, geometry_check=check_step_geometry):
    """Attach explicit hash-bound vendor models to board and portable footprint library."""
    import copy
    from . import build as delivery
    from ..ir.sexpr import parse,children,Node,Q,dumps
    from ..autoroute.silk import project_libraries
    root=Path(root).resolve();board_path=Path(board_path)
    tree=parse(board_path.read_text(encoding='utf-8-sig'));libraries=project_libraries(board_path.parent)
    fps={next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference'):fp for fp in children(tree,'footprint')}
    prepared=[]
    for ref,spec in assignments.items():
        if ref not in fps or str(fps[ref][1])!=spec['footprint']:raise ValueError('Model assignment footprint mismatch: '+ref)
        source=delivery.require_record(root,spec['source'])
        if source.suffix.lower() not in ('.step','.stp'):raise ValueError('Explicit model must be STEP')
        proof=geometry_check(source,spec['bounds_mm'],spec.get('contact_bounds_mm',{}))
        nick,name=spec['footprint'].split(':',1)
        if nick not in libraries:raise ValueError('Model assignment needs a portable footprint library')
        library_path=Path(libraries[nick])/(name+'.kicad_mod')
        library=parse(library_path.read_text(encoding='utf-8-sig'))
        proof['numbered_contact_landings']=check_contact_landings(library,proof['contact_solids_mm'],
            spec.get('offset_mm',[0,0,0]),spec.get('rotate_deg',[0,0,0]))
        relative='models/'+spec['source']['sha256'][:16]+'.step'
        node=Node(['model',Q('${KIPRJMOD}/'+relative),
            Node(['offset',Node(['xyz',*spec.get('offset_mm',[0,0,0])])]),
            Node(['scale',Node(['xyz','1','1','1'])]),
            Node(['rotate',Node(['xyz',*spec.get('rotate_deg',[0,0,0])])])])
        for target in (fps[ref],library):
            for old in list(children(target,'model')):target.remove(old)
            target.append(copy.deepcopy(node))
        prepared.append((ref,spec,source,relative,proof,library_path,library))
    records=[]
    for ref,spec,source,relative,proof,library_path,library in prepared:
        target=board_path.parent/relative;target.parent.mkdir(exist_ok=True)
        if source.resolve()!=target.resolve():shutil.copyfile(source,target)
        if hashlib.sha256(target.read_bytes()).hexdigest()!=spec['source']['sha256']:raise ValueError('Model changed during copy')
        library_path.write_text(dumps(library)+'\n',encoding='utf-8')
        records.append(dict(reference=ref,source=spec['source'],source_url=spec['source_url'],
            path=relative,geometry=proof,offset_mm=spec.get('offset_mm',[0,0,0]),rotate_deg=spec.get('rotate_deg',[0,0,0])))
    if prepared:board_path.write_text(dumps(tree)+'\n',encoding='utf-8')
    return records


def attach(board_path, source_step, output_report, missing_models=(), board_product='Board'):
    from .. import env
    from ..ir.sexpr import parse,children,child,Node,Q,dumps
    from .step3d import board_parts,placement_error
    if os.environ.get('KFR_OCP_BINDINGS'):sys.path.insert(0,os.environ['KFR_OCP_BINDINGS'])
    from OCP.STEPCAFControl import STEPCAFControl_Reader,STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.XCAFDoc import XCAFDoc_DocumentTool,XCAFDoc_Editor
    from OCP.TDF import TDF_Label,TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name
    from OCP.TopLoc import TopLoc_Location
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    board_path=Path(board_path);source_step=Path(source_step)
    source_sha=hashlib.sha256(source_step.read_bytes()).hexdigest()
    parts,board_thickness=board_parts(board_path);folder=board_path.parent/'models';folder.mkdir(exist_ok=True)
    reader=STEPCAFControl_Reader();reader.SetNameMode(True);reader.SetColorMode(True)
    if int(reader.ReadFile(str(source_step)))!=1:raise ValueError('Cannot read source assembly')
    doc=TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    if not reader.Transfer(doc):raise ValueError('Cannot transfer source assembly')
    shapes=XCAFDoc_DocumentTool.ShapeTool_s(doc.Main());roots=TDF_LabelSequence();shapes.GetFreeShapes(roots)
    models={};families={};missing=[];origins={};slabs=[];deltas={}
    def name(label):
        attr=TDataStd_Name();return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(),attr) else ''
    def walk(label,parent):
        world=parent.Multiplied(shapes.GetLocation_s(label));base=TDF_Label()
        if not(shapes.IsReference_s(label) and shapes.GetReferredShape_s(label,base)):base=label
        if name(base)==board_product:
            shape=shapes.GetShape_s(base).Moved(world);box=Bnd_Box()
            if not shape.IsNull():BRepBndLib.AddOptimal_s(shape,box,False,False)
            if not box.IsVoid():slabs.append(list(box.Get()))
        ref=name(label).rsplit(':',1)[-1]
        if ref not in parts and 'UNK'+ref in parts and name(base)==parts['UNK'+ref]['family'].split(':')[-1]:
            ref='UNK'+ref      # KiCad's EAGLE importer names part 9 UNK9; the package must match too
        if ref in parts:
            tr=world.Transformation();matrix=[[tr.Value(i,j) for j in range(1,5)] for i in range(1,4)]
            error=placement_error(parts[ref],matrix)
            if error['rotation']>1e-6:raise ValueError('Source model placement differs: '+ref)
            deltas[ref]=error['delta_step_mm']
            shape=shapes.GetShape_s(base)
            if shape.IsNull():missing.append(ref);return
            box=Bnd_Box();BRepBndLib.AddOptimal_s(shape,box,False,False)
            if box.IsVoid():missing.append(ref);return
            family=ref;key=hashlib.sha256(ref.encode()).hexdigest()[:16]
            path=folder/(key+'.step')
            if family in families:
                if not shape.IsSame(families[family]):raise ValueError('One footprint family has different source models: '+family)
            else:
                extracted=TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
                if not XCAFDoc_Editor.Extract_s(base,extracted.Main()):raise ValueError('Cannot extract model: '+ref)
                writer=STEPCAFControl_Writer();writer.SetNameMode(True);writer.SetColorMode(True)
                if not writer.Transfer(extracted,STEPControl_AsIs):raise ValueError('Cannot transfer extracted model')
                if int(writer.Write(str(path)))!=1:raise ValueError('Cannot write extracted model')
                families[family]=shape
            models[ref]=path
            origins[ref]=matrix[2][3]
            return
        sequence=TDF_LabelSequence()
        if shapes.GetComponents_s(base,sequence):
            for i in range(1,sequence.Length()+1):walk(sequence.Value(i),world)
    for i in range(1,roots.Length()+1):walk(roots.Value(i),TopLoc_Location())
    if len(slabs)!=1:raise ValueError('Expected one source board solid')
    # every part where the board puts it, up to one rigid shift of the whole board shared by all
    # (review.step3d: a board moved as a whole after the export); anything else is refused
    if deltas:
        first=sorted(deltas)[0];shared=deltas[first]
        for ref,(dx,dy) in sorted(deltas.items()):
            if math.hypot(dx-shared[0],dy-shared[1])>0.002:
                raise ValueError('Source model placement differs: %s is off by (%.4f, %.4f) mm, %s by (%.4f, %.4f) mm'
                                 % (ref,dx,dy,first,shared[0],shared[1]))
    else:
        shared=[0.0,0.0]
    tree=parse(board_path.read_text(encoding='utf-8-sig'));records=[]
    for fp in children(tree,'footprint'):
        ref=next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference')
        assigned=children(fp,'model')
        if ref in models:
            if assigned:raise ValueError('Source model would replace an existing assignment: '+ref)
            path=models[ref]
            offset_z=(origins[ref]-slabs[0][5]) if parts[ref]['side']=='top' else (slabs[0][2]-origins[ref])
            fp.append(Node(['model',Q('${KIPRJMOD}/'+path.relative_to(board_path.parent).as_posix()),
                Node(['offset',Node(['xyz','0','0',str(offset_z)])]),Node(['scale',Node(['xyz','1','1','1'])]),Node(['rotate',Node(['xyz','0','0','0'])])]))
            origin='supplied STEP product, original attributes'
        elif assigned:
            if len(assigned)!=1:raise ValueError('Multiple assigned models unsupported')
            node=assigned[0];raw=str(node[1])
            raw=raw.replace('${KICAD10_3DMODEL_DIR}',str(env.kicad_root()/'share/kicad/3dmodels')).replace('${KIPRJMOD}',str(board_path.parent))
            source=Path(raw)
            if not source.is_file():
                if ref not in missing_models:raise ValueError('Missing assigned library model: '+raw)
                fp.remove(node)
                missing.append(ref)
                continue
            digest=hashlib.sha256(source.read_bytes()).hexdigest();path=folder/(digest[:16]+source.suffix)
            if path!=source:shutil.copyfile(source,path)
            node[1]=Q('${KIPRJMOD}/'+path.relative_to(board_path.parent).as_posix());origin='declared library model; manufacturer qualification not_verified'
        else:continue
        records.append(dict(reference=ref,path=path.relative_to(board_path.parent).as_posix(),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),origin=origin))
    if hashlib.sha256(source_step.read_bytes()).hexdigest()!=source_sha:raise ValueError('Source STEP changed')
    board_path.write_text(dumps(tree)+'\n',encoding='utf-8')
    report=dict(source_step_sha256=source_sha,frame_offset_step_mm=shared if math.hypot(*shared)>0.002 else [0.0,0.0],models=records,missing_models=sorted(set(parts)-{r['reference'] for r in records}),
        source_board_thickness_mm=slabs[0][5]-slabs[0][2],kicad_board_thickness_mm=board_thickness,
        source_thickness_reconciliation='not_verified; source component standoff retained relative to KiCad board surface',enclosure_clearance='not_verified',board_sha256=hashlib.sha256(board_path.read_bytes()).hexdigest())
    Path(output_report).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');return report
