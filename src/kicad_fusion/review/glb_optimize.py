"""Adopted from the review platform's sibling implementation, verbatim;
the provenance record (source path, sha256 and delta note) lives in
vendor/PROVENANCE.md, the one place allowed to name it.  This is the GLB
primitive merger the board-3D chain runs before the frame mirror
(review.board3d).
"""
"""Combine GLB primitives by mesh/material before browser load; preserve indexed triangles."""
from pathlib import Path
from collections import OrderedDict
import copy,hashlib,json,struct

def read(path):
 raw=Path(path).read_bytes();assert struct.unpack_from('<III',raw)==(0x46546c67,2,len(raw));n,kind=struct.unpack_from('<II',raw,12);assert kind==0x4e4f534a;doc=json.loads(raw[20:20+n]);size,kind=struct.unpack_from('<II',raw,20+n);assert kind==0x004e4942;return doc,raw[28+n:28+n+size]

def arrays(doc,data,ai):
 a=doc['accessors'][ai];v=doc['bufferViews'][a['bufferView']];assert v.get('buffer',0)==0 and 'sparse' not in a and not a.get('normalized',False);size={5121:1,5123:2,5125:4,5126:4}[a['componentType']]*{'SCALAR':1,'VEC3':3}[a['type']];stride=v.get('byteStride',size);start=v.get('byteOffset',0)+a.get('byteOffset',0);end=start+max(a['count']-1,0)*stride+size;assert end<=v.get('byteOffset',0)+v['byteLength'] and end<=len(data)
 return a,(data[start:start+a['count']*size] if stride==size else b''.join(data[start+i*stride:start+i*stride+size] for i in range(a['count'])))

def signature(doc,data,mesh):
 buckets=OrderedDict()
 for p in mesh['primitives']:
  assert p.get('mode',4)==4 and set(p['attributes'])=={'POSITION','NORMAL'} and set(p)<={'attributes','indices','material','mode'}
  pa,pos=arrays(doc,data,p['attributes']['POSITION']);na,norm=arrays(doc,data,p['attributes']['NORMAL']);assert pa['type']==na['type']=='VEC3' and pa['componentType']==na['componentType']==5126 and pa['count']==na['count']
  if 'indices' in p:
   ia,idx=arrays(doc,data,p['indices']);assert ia['type']=='SCALAR';fmt={5121:'B',5123:'H',5125:'I'}[ia['componentType']];ids=[x[0] for x in struct.iter_unpack('<'+fmt,idx)]
  else:ids=range(pa['count'])
  assert len(ids)%3==0;h=buckets.setdefault(p.get('material'),hashlib.sha256())
  for i in ids:assert i<pa['count'];h.update(pos[12*i:12*i+12]);h.update(norm[12*i:12*i+12])
 return {str(k):v.hexdigest() for k,v in buckets.items()}

def optimize(source,target):
 old,data=read(source);doc=copy.deepcopy(old);assert not old.get('animations') and not old.get('skins');binary=bytearray();views=[];accessors=[];meshes=[]
 def append(raw,component,typ,count,target_kind,positions=False):
  while len(binary)%4:binary.append(0)
  view=len(views);views.append(dict(buffer=0,byteOffset=len(binary),byteLength=len(raw),target=target_kind));binary.extend(raw);a=dict(bufferView=view,componentType=component,count=count,type=typ)
  if positions:
   pts=list(struct.iter_unpack('<fff',raw));a.update(min=[min(p[k] for p in pts) for k in range(3)],max=[max(p[k] for p in pts) for k in range(3)])
  index=len(accessors);accessors.append(a);return index
 for mesh in old['meshes']:
  buckets=OrderedDict()
  for p in mesh['primitives']:
   assert p.get('mode',4)==4 and set(p['attributes'])=={'POSITION','NORMAL'} and set(p)<={'attributes','indices','material','mode'}
   bucket=buckets.setdefault(p.get('material'),dict(pos=bytearray(),norm=bytearray(),ids=[],seen={}))
   key=tuple(p['attributes'][k] for k in ('POSITION','NORMAL'))
   if key not in bucket['seen']:
    pa,pos=arrays(old,data,key[0]);na,norm=arrays(old,data,key[1]);assert pa['type']==na['type']=='VEC3' and pa['componentType']==na['componentType']==5126 and pa['count']==na['count'];bucket['seen'][key]=len(bucket['pos'])//12;bucket['pos'].extend(pos);bucket['norm'].extend(norm)
   base=bucket['seen'][key]
   if 'indices' in p:
    a,idx=arrays(old,data,p['indices']);ids=[x[0] for x in struct.iter_unpack('<'+{5121:'B',5123:'H',5125:'I'}[a['componentType']],idx)]
   else:ids=range(old['accessors'][key[0]]['count'])
   assert len(ids)%3==0 and max(ids,default=0)<old['accessors'][key[0]]['count'];bucket['ids'].extend(i+base for i in ids)
  merged=copy.deepcopy(mesh);merged['primitives']=[]
  for material,b in buckets.items():
   n=len(b['pos'])//12;pa=append(b['pos'],5126,'VEC3',n,34962,True);na=append(b['norm'],5126,'VEC3',n,34962);fmt,component=('H',5123) if n<=65536 else ('I',5125);ia=append(struct.pack('<'+fmt*len(b['ids']),*b['ids']),component,'SCALAR',len(b['ids']),34963);prim=dict(attributes=dict(POSITION=pa,NORMAL=na),indices=ia,mode=4)
   if material is not None:prim['material']=material
   merged['primitives'].append(prim)
  meshes.append(merged)
 doc.update(meshes=meshes,accessors=accessors,bufferViews=views,buffers=[dict(byteLength=len(binary))]);js=json.dumps(doc,separators=(',',':')).encode();js+=b' '*((-len(js))%4)
 while len(binary)%4:binary.append(0)
 raw=struct.pack('<III',0x46546c67,2,28+len(js)+len(binary))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(binary),0x004e4942)+binary;Path(target).write_bytes(raw)
 result,rb=read(target);assert result['nodes']==old['nodes'] and result['scenes']==old['scenes'] and result['materials']==old['materials'];proof=[]
 for i,(a,b) in enumerate(zip(old['meshes'],result['meshes'])):
  before=signature(old,data,a);after=signature(result,rb,b);assert before==after,('Triangle/material stream changed',i);proof.append(dict(mesh=i,triangle_streams=before))
 return dict(passed=True,source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),output_sha256=hashlib.sha256(raw).hexdigest(),before=dict(bytes=Path(source).stat().st_size,primitives=sum(len(m['primitives']) for m in old['meshes']),accessors=len(old['accessors'])),after=dict(bytes=len(raw),primitives=sum(len(m['primitives']) for m in meshes),accessors=len(accessors)),nodes_materials_scenes_unchanged=True,per_mesh_triangle_streams=proof,scope='Ordered triangle vertices and normals are bit-identical within each mesh/material bucket; component transforms and identity unchanged.')
