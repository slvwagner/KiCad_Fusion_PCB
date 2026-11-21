"""Independent OpenCascade readback of the assembled STEP download.

Source and adaptations: vendor/PROVENANCE.md. Requires the OCP bindings, which
``kicad_fusion.ocp`` resolves from the pinned toolchain record (or from the
explicit ``KFR_OCP_BINDINGS`` override) when ``OCP`` is imported."""
from pathlib import Path
import json,sys,hashlib,re
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDF import TDF_LabelSequence,TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

def inspect(path,expected):
    reader=STEPCAFControl_Reader();reader.SetNameMode(True)
    if int(reader.ReadFile(str(path)))!=1:raise ValueError('OpenCascade could not parse STEP')
    doc=TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    if not reader.Transfer(doc):raise ValueError('STEP assembly transfer failed')
    shapes=XCAFDoc_DocumentTool.ShapeTool_s(doc.Main());roots=TDF_LabelSequence();shapes.GetFreeShapes(roots);names=[];references=[];boxes={};other=[];bodies=[]
    def name(label):
        attr=TDataStd_Name();return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(),attr) else ''
    def walk(label,depth=0):
        if depth>20:raise ValueError('Unexpected deeply nested STEP assembly')
        text=name(label);names.append(text);match=re.match(r'^([A-Za-z]+[0-9]+)(?:[_: /-]|$)',text)
        if match and match[1] in expected['component_references']:
            ref=match[1];shape=shapes.GetShape_s(label)
            if shape.IsNull():raise ValueError('STEP component has no geometry: '+ref)
            bounds=Bnd_Box();BRepBndLib.AddOptimal_s(shape,bounds,False,False)
            if bounds.IsVoid():raise ValueError('Empty STEP component: '+ref)
            references.append(ref);boxes[ref]=list(bounds.Get());return
        referred=TDF_Label();base=label
        if shapes.IsReference_s(label) and shapes.GetReferredShape_s(label,referred):base=referred
        if depth>0:
            shape=shapes.GetShape_s(label)
            if not shape.IsNull():
                bounds=Bnd_Box();BRepBndLib.AddOptimal_s(shape,bounds,False,False)
                if not bounds.IsVoid():
                    other.append(dict(name=text,referred_name=name(base),bounds_mm=list(bounds.Get())))
                    if name(base).endswith('_PCB'):bodies.append((shape,list(bounds.Get())))
        children=TDF_LabelSequence()
        if shapes.GetComponents_s(base,children):
            for i in range(1,children.Length()+1):walk(children.Value(i),depth+1)
    for i in range(1,roots.Length()+1):walk(roots.Value(i))
    missing=sorted(set(expected['component_references'])-set(references));duplicates=sorted({r for r in references if references.count(r)>1})
    if len(bodies)!=1:raise ValueError('Expected one solid PCB body in STEP')
    body,bounds=bodies[0];outline=expected.get('board_bounds_xy_mm')
    if outline and max(abs(a-b) for a,b in zip(outline,[bounds[i] for i in (0,1,3,4)]))>.002:
        raise ValueError('STEP board outline/origin differs: expected %r, measured %r' % (outline, [bounds[i] for i in (0,1,3,4)]))
    if bounds[5]-bounds[2]<=0:raise ValueError('STEP board has no thickness')
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_OUT
    from OCP.gp import gp_Pnt
    holes=[]
    for x,y in expected.get('board_cutout_probe_points_mm',[]):
        state=BRepClass3d_SolidClassifier(body,gp_Pnt(x,y,(bounds[2]+bounds[5])/2),1e-6).State()
        if state!=TopAbs_OUT:raise ValueError('STEP board cutout is closed')
        holes.append([x,y])
    result=dict(passed=not missing and not duplicates,board_body_checked=True,board_bounds_mm=bounds,outline_bounds_checked=outline is not None,open_cutouts_checked=len(holes),step_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),component_references=sorted(references),missing=missing,duplicates=duplicates,free_shapes=roots.Length(),component_bounds_mm=boxes,assembly_names=names,other_geometry=other,reader='OpenCascade STEPCAFControl_Reader')
    return result

if __name__=='__main__':
    path,request,out=map(Path,sys.argv[1:]);result=inspect(path,json.loads(request.read_bytes()));out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k not in ('assembly_names','component_bounds_mm','component_references')}));
    if not result['passed']:raise SystemExit(1)
