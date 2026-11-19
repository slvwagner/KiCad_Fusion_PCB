"""Attach portable models from a verified source STEP and stock library parts.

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
    models={};families={};missing=[];origins={};slabs=[]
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
        if ref in parts:
            tr=world.Transformation();matrix=[[tr.Value(i,j) for j in range(1,5)] for i in range(1,4)]
            error=placement_error(parts[ref],matrix)
            if error['origin_mm']>0.002 or error['rotation']>1e-6:raise ValueError('Source model placement differs: '+ref)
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
    report=dict(source_step_sha256=source_sha,models=records,missing_models=sorted(set(parts)-{r['reference'] for r in records}),
        source_board_thickness_mm=slabs[0][5]-slabs[0][2],kicad_board_thickness_mm=board_thickness,
        source_thickness_reconciliation='not_verified; source component standoff retained relative to KiCad board surface',enclosure_clearance='not_verified',board_sha256=hashlib.sha256(board_path.read_bytes()).hexdigest())
    Path(output_report).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');return report
