"""Build a selectable, source-bound 3D review from a supplied STEP assembly.

Requires optional OCP bindings through KFR_OCP_BINDINGS. Component occurrence
names must end in a known PCB reference. All occurrence origins and rotations
are checked against the PCB; no nearest-part matching or substitute models.
STEP geometry and colours are retained. Thickness differences are reported,
never repaired by changing the PCB. This is review evidence, not model qualification.
"""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys

from ..ir.sexpr import parse, child, children
from .glb_optimize import read, arrays
from .derived3d import _write_glb
from .build import require_record


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')


def board_parts(path):
    tree = parse(Path(path).read_text(encoding='utf-8'))
    parts = {}
    for fp in children(tree, 'footprint'):
        props = {str(p[1]):str(p[2]) for p in children(fp, 'property')}
        ref = props.get('Reference'); at = child(fp, 'at')
        if not ref or ref in parts or not at:
            raise ValueError('STEP mapping requires unique placed PCB references')
        parts[ref] = {'reference': ref, 'family': str(fp[1]), 'value': props.get('Value',''),
                      'position': list(map(float,at[1:3])), 'rotation': float(at[3]) if len(at)>3 else 0,
                      'side': 'bottom' if child(fp,'layer')[1]=='B.Cu' else 'top'}
    thickness = child(child(tree,'general') or [], 'thickness')
    return parts, float(thickness[1]) if thickness else None


def placement_error(part, matrix):
    """STEP XY is right-handed; KiCad board Y points down. Bottom adds Rx(pi)."""
    angle = math.radians(part['rotation']); c,s = math.cos(angle),math.sin(angle)
    sign = -1 if part['side']=='bottom' else 1
    expected = [[c,-s*sign,0],[s,c*sign,0],[0,0,sign]]
    dx,dy=matrix[0][3]-part['position'][0],matrix[1][3]+part['position'][1]
    return {'origin_mm': math.hypot(dx,dy), 'delta_step_mm': [dx,dy],
            'rotation': max(abs(matrix[i][j]-expected[i][j]) for i in range(3) for j in range(3))}


def _identity():
    return [1.,0,0,0,0,1.,0,0,0,0,1.,0,0,0,0,1.]


def _multiply(a,b):
    return [sum(a[k*4+r]*b[c*4+k] for k in range(4)) for c in range(4) for r in range(4)]


def _node_matrix(node):
    if 'matrix' in node:
        return node['matrix']
    if node.get('rotation'):
        raise ValueError('STEP GLB writer must use matrix transformations')
    m=_identity()
    for i,v in enumerate(node.get('scale',[1,1,1])):m[i*5]=v
    m[12:15]=node.get('translation',[0,0,0])
    return m


def prepare_glb(source, target, occurrences, board_label, offset_step_mm=(0.0, 0.0)):
    """Preserve geometry while naming occurrences and reflecting into review coordinates."""
    document, raw = read(source);doc=copy.deepcopy(document);binary=bytearray(raw)
    if doc.get('animations') or doc.get('skins'):
        raise ValueError('Animated STEP geometry is unsupported')
    # Reflect positions AND normals; reverse triangle winding so solids stay outward.
    for acc in doc.get('accessors',[]):
        if acc['type']!='VEC3' or acc['componentType']!=5126:continue
        view=doc['bufferViews'][acc['bufferView']];stride=view.get('byteStride',12)
        start=view.get('byteOffset',0)+acc.get('byteOffset',0)
        for i in range(acc['count']):
            at=start+i*stride+8;struct.pack_into('<f',binary,at,-struct.unpack_from('<f',binary,at)[0])
        if 'min' in acc and 'max' in acc:
            acc['min'][2],acc['max'][2]=-acc['max'][2],-acc['min'][2]
    reversed_indices=set()
    for mesh in doc.get('meshes',[]):
        for primitive in mesh['primitives']:
            if primitive.get('mode',4)!=4 or 'indices' not in primitive:
                raise ValueError('STEP review expects indexed triangle geometry')
            index=primitive['indices']
            if index in reversed_indices:continue
            reversed_indices.add(index);acc=doc['accessors'][index]
            width={5121:1,5123:2,5125:4}[acc['componentType']]
            view=doc['bufferViews'][acc['bufferView']];stride=view.get('byteStride',width)
            start=view.get('byteOffset',0)+acc.get('byteOffset',0)
            if acc['count']%3:raise ValueError('Incomplete STEP triangle')
            for i in range(0,acc['count'],3):
                a=start+i*stride;b=a+stride
                binary[a:a+width],binary[b:b+width]=binary[b:b+width],binary[a:a+width]
    for node in doc['nodes']:
        m=_node_matrix(node)
        # M * transform * M, column-major; M reflects Z.
        node['matrix']=[v*(-1 if r==2 else 1)*(-1 if c==2 else 1) for c in range(4) for r,v in enumerate(m[c*4:c*4+4])]
        for key in ('translation','rotation','scale'):node.pop(key,None)
    nodes=doc['nodes'];selected=[];found={};world={}
    def has_reference(n):
        return nodes[n].get('name') in occurrences or any(has_reference(c) for c in nodes[n].get('children',[]))
    def has_mesh(n):
        return 'mesh' in nodes[n] or any(has_mesh(c) for c in nodes[n].get('children',[]))
    def walk(n,parent):
        node=nodes[n];matrix=_multiply(parent,node['matrix']);world[n]=matrix
        name=node.get('name','');ref=occurrences.get(name)
        if ref or not has_reference(n):
            if not has_mesh(n):return
            node['matrix']=matrix
            if ref:
                if ref in found:raise ValueError('Duplicate STEP GLB reference: '+ref)
                node['name']=ref;found[ref]=n
            elif name==board_label:node.setdefault('extras',{})['reviewRole']='substrate'
            selected.append(n);return
        for c in node.get('children',[]):walk(c,matrix)
    for n in doc['scenes'][doc.get('scene',0)]['nodes']:walk(n,_identity())
    root=len(nodes);nodes.append({'name':'Source STEP assembly','children':selected})
    if any(offset_step_mm):
        # one rigid shift of the whole assembly into the board's frame (see inspect_and_export):
        # STEP x -> GLB x, STEP y -> GLB z after the Y-up conversion and the Z reflection
        m=_identity();m[12]=-offset_step_mm[0]/1000;m[14]=-offset_step_mm[1]/1000
        nodes[root]['matrix']=m
    doc['scenes']=[{'nodes':[root]}];doc['scene']=0
    _write_glb(target,doc,binary)
    return sorted(found)


def glb_component_bounds(path, references):
    """Read actual exported vertices independently of the STEP placement metadata."""
    doc,data=read(path);result={};points={}
    def walk(index,parent,owner=None):
        node=doc['nodes'][index];matrix=_multiply(parent,_node_matrix(node))
        if node.get('name') in references:owner=node['name']
        if owner and 'mesh' in node:
            bounds=result.setdefault(owner,[float('inf')]*3+[-float('inf')]*3)
            for primitive in doc['meshes'][node['mesh']]['primitives']:
                accessor=primitive['attributes']['POSITION']
                if accessor not in points:
                    acc,raw=arrays(doc,data,accessor)
                    if acc['type']!='VEC3' or acc['componentType']!=5126:raise ValueError('Unexpected STEP vertex format')
                    points[accessor]=list(struct.iter_unpack('<fff',raw))
                for p in points[accessor]:
                    transformed=[sum(matrix[k*4+i]*p[k] for k in range(3))+matrix[12+i] for i in range(3)]
                    for i,v in enumerate(transformed):bounds[i]=min(bounds[i],v);bounds[i+3]=max(bounds[i+3],v)
        for c in node.get('children',[]):walk(c,matrix,owner)
    for root in doc['scenes'][doc.get('scene',0)]['nodes']:walk(root,_identity())
    return result


#: Largest origin offset (mm) and rotation-matrix element difference between a STEP occurrence
#: and its PCB footprint before the placement is refused.
PLACEMENT_TOLERANCE_MM = 0.002
ROTATION_TOLERANCE = 1e-6
#: Board thickness agreement between the STEP slab and the KiCad stack (mm).
THICKNESS_TOLERANCE_MM = 0.002
#: Meshing: linear deflection (mm) and angular deflection (rad) for the GLB export.
MESH_DEFLECTION_MM = 0.03
MESH_ANGLE_RAD = 0.25
#: A mesh's bounds may differ from the exact solid's by the deflection on each side.
MESH_BOUNDS_TOLERANCE_MM = 2 * MESH_DEFLECTION_MM
#: The STEP product name of the board slab. ``Board`` is what KiCad's STEP exporter writes;
#: another exporter's name is passed as ``board_product`` (``--board-product``).
DEFAULT_BOARD_PRODUCT = 'Board'


def board_xy_bounds(board):
    """Exact Edge.Cuts centre-line extents in STEP XY, including footprint graphics.

    This anchors a translation only; matching extents do not qualify outline shape.
    Unsupported outline primitives refuse verification rather than disappearing.
    """
    from ..ir import board_features as features
    from ..ir.inspect_design import _arc_extremes
    from ..emit.fusion_board import arc_sweep
    tree = parse(Path(board).read_text(encoding='utf-8-sig'))
    owners = [tree] + children(tree, 'footprint')
    for owner in owners:
        for node in owner[1:]:
            if not isinstance(node, list) or not node:
                continue
            layer = child(node, 'layer')
            if layer and str(layer[1]) == 'Edge.Cuts' and str(node[0]) not in {
                    prefix + kind for prefix in ('gr_', 'fp_') for kind in features.GRAPHIC_KINDS}:
                raise ValueError('Unsupported board outline primitive: ' + str(node[0]))
    graphics = features.board_graphics(tree)
    graphics += [g for fp in features.footprints(tree) for g in features.graphics(fp)]
    points = []
    for g in graphics:
        if 'Edge.Cuts' not in g['layers']:
            continue
        if g['kind'] == 'circle':
            x, y = g['center']; r = g['radius']
            points.extend([(x-r, y), (x+r, y), (x, y-r), (x, y+r)])
        else:
            pts = g['points']
            if g['kind'] == 'arc':
                if len(pts) != 3:
                    raise ValueError('Board outline arc needs start, mid and end')
                _, _, _, sweep = arc_sweep(*pts)
                points.extend(_arc_extremes(*pts[0], *pts[2], math.degrees(sweep)))
            points.extend(pts)
    if not points or not all(math.isfinite(v) for p in points for v in p):
        raise ValueError('Board outline extents unavailable')
    return [min(x for x,y in points), -max(y for x,y in points),
            max(x for x,y in points), -min(y for x,y in points)]


def verified_frame_offset(board, slab, deltas):
    """Anchor a shared translation to board extents, then check every component."""
    target = board_xy_bounds(board)
    source = [slab[i] for i in (0, 1, 3, 4)]
    if not all(math.isfinite(v) for v in source):
        raise ValueError('STEP board extents unavailable')
    offset = [source[i] - target[i] for i in (0, 1)]
    if any(abs(source[i+2] - target[i+2] - offset[i]) > PLACEMENT_TOLERANCE_MM for i in (0, 1)):
        raise ValueError('STEP board extents differ from PCB')
    if math.hypot(*offset) <= PLACEMENT_TOLERANCE_MM:
        offset = [0.0, 0.0]
    for ref, delta in sorted(deltas.items()):
        if not all(math.isfinite(v) for v in delta) or math.dist(delta, offset) > PLACEMENT_TOLERANCE_MM:
            raise ValueError('STEP placement differs from PCB: ' + ref + ' disagrees with board frame')
    return offset


def inspect_and_export(step, board, output, board_product=DEFAULT_BOARD_PRODUCT):
    from ..emit.fab_outlines import classify_solids, silhouette
    bindings=os.environ.get('KFR_OCP_BINDINGS')
    if bindings:sys.path.insert(0,bindings)
    try:
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        from OCP.TDocStd import TDocStd_Document
        from OCP.TCollection import TCollection_ExtendedString,TCollection_AsciiString
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDF import TDF_LabelSequence,TDF_Label
        from OCP.TopLoc import TopLoc_Location
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.RWGltf import RWGltf_CafWriter,RWGltf_WriterTrsfFormat_Mat4
        from OCP.RWMesh import RWMesh_NameFormat_InstanceOrProduct,RWMesh_CoordinateSystem_Zup,RWMesh_CoordinateSystem_Yup
        from OCP.TColStd import TColStd_IndexedDataMapOfStringString
        from OCP.Message import Message_ProgressRange
    except ImportError as error:
        raise ValueError('STEP review requires OCP through KFR_OCP_BINDINGS') from error
    parts,thickness=board_parts(board)
    reader=STEPCAFControl_Reader();reader.SetNameMode(True);reader.SetColorMode(True)
    if int(reader.ReadFile(str(step)))!=1:raise ValueError('Cannot read STEP assembly')
    doc=TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    if not reader.Transfer(doc):raise ValueError('Cannot transfer STEP assembly')
    shapes=XCAFDoc_DocumentTool.ShapeTool_s(doc.Main());roots=TDF_LabelSequence();shapes.GetFreeShapes(roots)
    occurrences={};rows={};slabs=[]
    def name(label):
        attr=TDataStd_Name();return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(),attr) else ''
    def walk(label,parent,depth):
        if depth>30:raise ValueError('Unexpected deeply nested STEP assembly')
        world=parent.Multiplied(shapes.GetLocation_s(label));base=TDF_Label()
        if not(shapes.IsReference_s(label) and shapes.GetReferredShape_s(label,base)):base=label
        label_name,product=name(label),name(base)
        shape=shapes.GetShape_s(base).Moved(world);bounds=Bnd_Box()
        if not shape.IsNull():BRepBndLib.AddOptimal_s(shape,bounds,False,False)
        box=None if bounds.IsVoid() else list(bounds.Get())
        if product==board_product and box:slabs.append({'name':label_name,'bounds':box})
        ref=label_name.rsplit(':',1)[-1]
        if ref not in parts and 'UNK'+ref in parts and product==parts['UNK'+ref]['family'].split(':')[-1]:
            # KiCad's EAGLE importer names part 9 UNK9 on the board; the occurrence must also be
            # that part's package (the board's own layers, e.g. 1-copper:1, end in :1 as well)
            ref='UNK'+ref
        if ref in parts:
            if ref in rows:raise ValueError('Ambiguous STEP occurrence: '+ref)
            t=world.Transformation();matrix=[[t.Value(i,j) for j in range(1,5)] for i in range(1,4)]
            error=placement_error(parts[ref],matrix)
            if error['rotation']>ROTATION_TOLERANCE:
                raise ValueError('STEP placement differs from PCB: '+ref+' '+json.dumps(error))
            occurrences[label_name]=ref
            rows[ref]=dict(parts[ref],step_occurrence=label_name,step_product=product,bounds_step_mm=box,
                           transform_step=matrix,placement_error=error,status='modelled' if box else 'missing model',
                           quality='Supplied STEP geometry' if box else 'No solid in STEP occurrence',
                           pads_pivot_glb=None,
                           footprint_pivot_glb=[matrix[0][3]/1000,matrix[2][3]/1000,matrix[1][3]/1000])
            if box:
                bodies,_=classify_solids(shape)
                if bodies:
                    rows[ref]['body_outline_step_mm']=silhouette(bodies)
                    rows[ref]['body_outline_source']='Projected STEP body triangles; 0.02 mm simplification, exterior rings'
            return
        children_=TDF_LabelSequence()
        if shapes.GetComponents_s(base,children_):
            for i in range(1,children_.Length()+1):walk(children_.Value(i),world,depth+1)
    for i in range(1,roots.Length()+1):walk(roots.Value(i),TopLoc_Location(),0)
    if set(rows)!=set(parts):raise ValueError('STEP references differ from PCB: '+str(sorted(set(parts)-set(rows))))
    if len(slabs)!=1:raise ValueError('Expected one STEP board product: '+board_product)
    deltas={ref:row['placement_error']['delta_step_mm'] for ref,row in rows.items()}
    offset=verified_frame_offset(board, slabs[0]['bounds'], deltas)
    for row in rows.values():
        row['placement_error']['origin_mm']=math.hypot(row['placement_error']['delta_step_mm'][0]-offset[0],
                                                       row['placement_error']['delta_step_mm'][1]-offset[1])
        row['footprint_pivot_glb']=[row['footprint_pivot_glb'][0]-offset[0]/1000,row['footprint_pivot_glb'][1],
                                    row['footprint_pivot_glb'][2]-offset[1]/1000]
        # everything a row states in STEP coordinates moves into the board's frame with it, so the
        # page reads bounds and body outlines where the board has the part
        if any(offset):
            row['transform_step'][0][3]-=offset[0];row['transform_step'][1][3]-=offset[1]
            if row['bounds_step_mm']:
                b=row['bounds_step_mm'];row['bounds_step_mm']=[b[0]-offset[0],b[1]-offset[1],b[2],b[3]-offset[0],b[4]-offset[1],b[5]]
            if row.get('body_outline_step_mm'):
                row['body_outline_step_mm']=[[[x-offset[0],y-offset[1]] for x,y in ring] for ring in row['body_outline_step_mm']]
    if any(offset):
        b=slabs[0]['bounds'];slabs[0]['bounds']=[b[0]-offset[0],b[1]-offset[1],b[2],b[3]-offset[0],b[4]-offset[1],b[5]]
    if len(slabs)!=1:raise ValueError('Expected one STEP board product: '+board_product)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    for i in range(1,roots.Length()+1):
        BRepMesh_IncrementalMesh(shapes.GetShape_s(roots.Value(i)),MESH_DEFLECTION_MM,False,MESH_ANGLE_RAD,True).Perform()
    raw=output/'source.glb';writer=RWGltf_CafWriter(TCollection_AsciiString(str(raw)),True)
    writer.SetNodeNameFormat(RWMesh_NameFormat_InstanceOrProduct);writer.SetTransformationFormat(RWGltf_WriterTrsfFormat_Mat4)
    converter=writer.ChangeCoordinateSystemConverter();converter.SetInputCoordinateSystem(RWMesh_CoordinateSystem_Zup)
    converter.SetOutputCoordinateSystem(RWMesh_CoordinateSystem_Yup);converter.SetInputLengthUnit(0.001);converter.SetOutputLengthUnit(1.)
    if not writer.Perform(doc,TColStd_IndexedDataMapOfStringString(),Message_ProgressRange()):raise ValueError('STEP GLB export failed')
    rendered=prepare_glb(raw,output/'assembly.glb',occurrences,slabs[0]['name'],offset)
    expected={r for r,p in rows.items() if p['bounds_step_mm']}
    if set(rendered)!=expected:raise ValueError('STEP GLB component coverage differs from the assembly')
    mesh_bounds=glb_component_bounds(output/'assembly.glb',expected)
    for ref in expected:
        bounds=rows[ref]['bounds_step_mm'];wanted=[bounds[i]/1000 for i in (0,2,1,3,5,4)]
        error=max(abs(a-b)*1000 for a,b in zip(mesh_bounds[ref],wanted))
        if error>MESH_BOUNDS_TOLERANCE_MM:raise ValueError('STEP mesh bounds differ from source: '+ref+' '+str(error)+' mm')
        rows[ref]['bounds_glb']=mesh_bounds[ref];rows[ref]['mesh_bounds_error_mm']=error
    source_thickness=slabs[0]['bounds'][5]-slabs[0]['bounds'][2]
    # The STEP board slab is the body between the outer copper layers (Fusion writes copper and
    # mask as separate products); KiCad's thickness counts outer copper and mask too. So the slab
    # is compared with KiCad's body, not its total (board_thickness.engine_outer_allowance_mm).
    from .. import board_thickness
    allowance=board_thickness.engine_outer_allowance_mm(board_thickness.read(board)) if thickness is not None else None
    body=thickness-allowance if allowance is not None else None
    return {'rows':list(rows.values()),'board_bounds_step_mm':slabs[0]['bounds'],
            'step_thickness_mm':source_thickness,'kicad_thickness_mm':thickness,
            'kicad_body_mm':body,'kicad_outer_allowance_mm':allowance,
            'thickness_matches':body is not None and abs(body-source_thickness)<THICKNESS_TOLERANCE_MM,
            'rendered_references':rendered,'frame_offset_step_mm':offset,
            'scope':'Source STEP geometry; PCB reference origins and rotations verified against a frame offset anchored to board XY extents. Full outline equivalence, model qualification and electrical checks remain separate.'}


def build(root, step, out, board_product=DEFAULT_BOARD_PRODUCT):
    root=Path(root).resolve();step=Path(step).resolve();out=(root/out).resolve();out.relative_to(root)
    if out.exists():raise ValueError('STEP review output directory must be new')
    source_path=root/'review-source.json';source=json.loads(source_path.read_bytes())
    source_pin=sha(source_path);board=require_record(root,source['inputs']['board']);board_pin=source['inputs']['board']['sha256']
    policy_path=require_record(root,source['policy']);policy=json.loads(policy_path.read_bytes())
    step_pin=sha(step);proof=inspect_and_export(step,board,out,board_product)
    if sha(step)!=step_pin or sha(board)!=board_pin or sha(source_path)!=source_pin:raise ValueError('STEP review input changed')
    copied=out/'source.step';shutil.copyfile(step,copied)
    if sha(copied)!=step_pin:raise ValueError('STEP changed during copy')
    model=out/'assembly.glb';families=out/'families.json'
    mapping={r['reference']:r['family'] for r in proof['rows'] if r['status']=='modelled'}
    save(families,{'schema_version':1,'model_sha256':sha(model),'families':mapping,'board_pivots':{},'board_origins':{}})
    proof.update(schema_version=1,board_sha256=board_pin,step_sha256=step_pin,model_sha256=sha(model),
                 status=('not_verified' if proof['kicad_thickness_mm'] is None else
                         'passed' if proof['thickness_matches'] else 'findings'),model_qualification='not_verified')
    save(out/'alignment.json',proof)
    rec=lambda p:{'path':p.relative_to(root).as_posix(),'sha256':sha(p)}
    warning='' if proof['thickness_matches'] else ' STEP board body %.4g mm differs from the KiCad board body %.4g mm (thickness %.4g mm less outer copper and mask).'%(proof['step_thickness_mm'],proof['kicad_body_mm'] or 0,proof['kicad_thickness_mm'] or 0)
    if proof['kicad_thickness_mm'] is None:warning=' KiCad board thickness is unavailable; thickness comparison is not_verified.'
    document={'schema_version':1,'board_sha256':board_pin,'source_kind':'step_assembly','source_step':rec(copied),
              'engine':'OpenCascade STEPCAFControl / RWGltf','rows':proof['rows'],'views':[],
              'model':dict(rec(model),note='Supplied STEP assembly; all component XY origins and rotations match the PCB.'+warning),
              'families':rec(families),'coverage':{'placements_with_model':len(mapping),'placements_total':len(proof['rows'])},
              'status':proof['status'],'alignment':rec(out/'alignment.json')}
    if 'views3d' in source['inputs']:
        previous=json.loads(require_record(root,source['inputs']['views3d']).read_bytes())
        if previous.get('board_sha256')==board_pin and previous.get('source_step',{}).get('sha256')==step_pin                 and previous.get('status')==document['status']:
            # Same source and board: retain explicit scope notes such as copper
            # predating an electrical repair when refreshing display geometry.
            note=previous.get('model',{}).get('note')
            if note:document['model']['note']=note
    record=out/'views3d.json';save(record,document)
    if sha(source_path)!=source_pin:raise ValueError('Review source changed during STEP build')
    if sha(policy_path)!=source['policy']['sha256']:raise ValueError('Review policy changed')
    policy.setdefault('page',{})['views3d_role']='views3d'
    if 'fusion_source_step' not in policy.setdefault('downloads',[]):policy['downloads'].append('fusion_source_step')
    save(policy_path,policy);source['policy']=rec(policy_path)
    source['inputs'].update(views3d=rec(record),fusion_source_step=rec(copied));save(source_path,source)
    return document


def main():
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0]);p.add_argument('--root',type=Path,required=True)
    p.add_argument('--step',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--board-product',default=DEFAULT_BOARD_PRODUCT)
    a=p.parse_args()
    try:
        result=build(a.root,a.step,a.out,a.board_product);print(json.dumps({'status':result['status'],'coverage':result['coverage'],'note':result['model']['note']}));return {'findings':5,'not_verified':6,'passed':0}[result['status']]
    except (ValueError,OSError) as error:print(json.dumps({'error':str(error)}));return 2


if __name__=='__main__':raise SystemExit(main())
