"""Adopted from the review platform's sibling implementation, verbatim but for
the package-relative import; the provenance record (source path, sha256 and
delta note) lives in vendor/PROVENANCE.md, the one place allowed to name it.
Board display features over the exported GLB: solid substrate naming, open
solder-mask bores over mounting holes, fiducial partition.
"""
"""Source-bound board display features: solid substrate, open mask bores, named fiducials."""
import copy,hashlib,json,math,struct
from collections import Counter,defaultdict
from pathlib import Path
from .glb_optimize import read,arrays,signature

def triangles(doc,data,mesh):
 out=[]
 for p in mesh['primitives']:
  assert p.get('mode',4)==4 and set(p['attributes'])=={'POSITION','NORMAL'}
  _,raw=arrays(doc,data,p['attributes']['POSITION']);v=list(struct.iter_unpack('<fff',raw));_,raw=arrays(doc,data,p['attributes']['NORMAL']);n=list(struct.iter_unpack('<fff',raw));ia,raw=arrays(doc,data,p['indices']);ids=[r[0] for r in struct.iter_unpack('<'+{5123:'H',5125:'I'}[ia['componentType']],raw)]
  for k in range(0,len(ids),3):out.append(dict(points=[tuple(t*1000 for t in v[i]) for i in ids[k:k+3]],normals=[n[i] for i in ids[k:k+3]],material=p['material']))
 return out

def key(t,material=False):
 raw=b''.join(struct.pack('<6f',*(x/1000 for x in p),*n) for p,n in zip(t['points'],t['normals']))
 return (t['material'],raw) if material else raw

def bounds(ts):return [[min(p[k] for t in ts for p in t['points']) for k in range(3)],[max(p[k] for t in ts for p in t['points']) for k in range(3)]]
def manifold(ts):
 edges=Counter()
 for t in ts:
  points=[tuple(round(v,5) for v in p) for p in t['points']]
  for a,b in zip(points,points[1:]+points[:1]):edges[tuple(sorted((a,b)))]+=1
 return dict(edges=len(edges),boundary_edges=sum(v==1 for v in edges.values()),nonmanifold_edges=sum(v!=2 for v in edges.values()))

def hit_y(ts,x,z):
 hits=[]
 for t in ts:
  a,b,c=t['points'];den=(b[2]-c[2])*(a[0]-c[0])+(c[0]-b[0])*(a[2]-c[2])
  if abs(den)<1e-12:continue
  u=((b[2]-c[2])*(x-c[0])+(c[0]-b[0])*(z-c[2]))/den;v=((c[2]-a[2])*(x-c[0])+(a[0]-c[0])*(z-c[2]))/den;w=1-u-v
  if min(u,v,w)>-1e-7:hits.append(u*a[1]+v*b[1]+w*c[1])
 return hits

def clip_mask(ts,holes):
 from shapely.geometry import Polygon
 from shapely.ops import unary_union
 from shapely import constrained_delaunay_triangles
 cut=unary_union([Polygon(h['outline_xz_mm']) for h in holes]);out=[];removed=0.0
 for t in ts:
  p=t['points'];poly=Polygon([(v[0],v[2]) for v in p])
  if poly.area<1e-14 or not poly.intersects(cut):out.append(t);continue
  remain=poly.difference(cut);removed+=poly.area-remain.area
  if poly.equals(remain):out.append(t);continue
  assert max(v[1] for v in p)-min(v[1] for v in p)<1e-5
  pieces=constrained_delaunay_triangles(remain);assert abs(sum(g.area for g in pieces.geoms)-remain.area)<1e-7
  for face in pieces.geoms:
   pts=[(x,p[0][1],z) for x,z in list(face.exterior.coords)[:3]];n=t['normals'][0];assert all(math.dist(n,x)<1e-6 for x in t['normals']);cross_y=(pts[1][2]-pts[0][2])*(pts[2][0]-pts[0][0])-(pts[1][0]-pts[0][0])*(pts[2][2]-pts[0][2])
   if cross_y*n[1]<0:pts.reverse()
   out.append(dict(points=pts,normals=[n]*3,material=t['material']))
 return out,removed

def thin_core(doc,parts,minimum=.05):
 """The substrate of a board thinner than 0.5 mm (a flex print): the one thickest non-metallic,
 opaque part, when it is at least ``minimum`` mm thick and no other part is as thick."""
 height=lambda ts:bounds(ts)[1][1]-bounds(ts)[0][1]
 mat=lambda ts:doc['materials'][ts[0]['material']]
 found=sorted(((height(ts),i) for i,ts in parts.items() if height(ts)>minimum and mat(ts)['pbrMetallicRoughness'].get('metallicFactor',1)<.1 and mat(ts).get('alphaMode')!='BLEND'),reverse=True)
 return [found[0][1]] if found and (len(found)==1 or found[1][0]<found[0][0]-1e-6) else []

def enhance(source,target,features):
 old,data=read(source);doc=copy.deepcopy(old);binary=bytearray(data);root=doc['nodes'][doc['scenes'][doc.get('scene',0)]['nodes'][0]];assert not any(k in root for k in ('matrix','translation','rotation','scale'));refs=set(features['component_references']);board_nodes=[i for i in root['children'] if doc['nodes'][i].get('name') not in refs];parts={i:triangles(old,data,old['meshes'][old['nodes'][i]['mesh']]) for i in board_nodes}
 core=[i for i,ts in parts.items() if bounds(ts)[1][1]-bounds(ts)[0][1]>.5 and old['materials'][ts[0]['material']]['pbrMetallicRoughness'].get('metallicFactor',1)<.1]
 if not core:core=thin_core(old,parts)
 assert len(core)==1;core=core[0];core_bounds=bounds(parts[core]);top,bottom=core_bounds[1][1],core_bounds[0][1];closed=manifold(parts[core]);assert closed['nonmanifold_edges']==0
 pads=[i for i,ts in parts.items() if old['materials'][ts[0]['material']]['pbrMetallicRoughness'].get('metallicFactor',0)>.5];assert len(pads)==1;pads=pads[0]
 masks=[i for i,ts in parts.items() if i!=core and old['materials'][ts[0]['material']].get('alphaMode')=='BLEND' and max(old['materials'][ts[0]['material']]['pbrMetallicRoughness']['baseColorFactor'][:3])<.8]
 for h in features['mounting_holes']:
  x,z=h['x_mm'],h['z_mm'];r=h['diameter_mm']/2;points={(p[0],p[2]) for t in parts[core] for p in t['points'] if abs(p[1]-bottom)<1e-4 and abs(math.hypot(p[0]-x,p[2]-z)-r)<.003};assert len(points)>=12
  h['outline_xz_mm']=sorted(points,key=lambda p:math.atan2(p[1]-z,p[0]-x));h['wall_triangles']=sum(max(p[1] for p in t['points'])-min(p[1] for p in t['points'])>.1 and all(abs(math.hypot(p[0]-x,p[2]-z)-r)<.003 for p in t['points']) for t in parts[core]);assert h['wall_triangles']>=24;assert not hit_y(parts[core],x,z)
 def add(raw,typ,count):
  while len(binary)%4:binary.append(0)
  vi=len(doc['bufferViews']);doc['bufferViews'].append(dict(buffer=0,byteOffset=len(binary),byteLength=len(raw)));binary.extend(raw);a=dict(bufferView=vi,componentType=5126 if typ=='VEC3' else 5125,count=count,type=typ)
  if typ=='VEC3':points=list(struct.iter_unpack('<fff',raw));a.update(min=[min(p[k] for p in points) for k in range(3)],max=[max(p[k] for p in points) for k in range(3)])
  ai=len(doc['accessors']);doc['accessors'].append(a);return ai
 def make_mesh(ts,name):
  buckets=defaultdict(list)
  for t in ts:buckets[t['material']].append(t)
  ps=[]
  for material,group in buckets.items():
   pos=bytearray();norm=bytearray();seen={};indices=[]
   for t in group:
    for point,normal in zip(t['points'],t['normals']):
     pb=struct.pack('<fff',*(x/1000 for x in point));nb=struct.pack('<fff',*normal);identity=(pb,nb)
     if identity not in seen:seen[identity]=len(seen);pos.extend(pb);norm.extend(nb)
     indices.append(seen[identity])
   count=len(seen);pa=add(pos,'VEC3',count);na=add(norm,'VEC3',count);ia=add(struct.pack('<'+'I'*len(indices),*indices),'SCALAR',len(indices));ps.append(dict(attributes=dict(POSITION=pa,NORMAL=na),indices=ia,material=material,mode=4))
  return dict(name=name,primitives=ps)
 def material(name,rgb):
  i=len(doc['materials']);doc['materials'].append(dict(name=name,pbrMetallicRoughness=dict(baseColorFactor=[*rgb,1],metallicFactor=0,roughnessFactor=.8),doubleSided=True));return i
 green=material('Board opaque green faces',[.033,.165,.085]);edge=material('Board opaque cut edges',[.28,.23,.105]);core_new=copy.deepcopy(parts[core])
 for t in core_new:t['material']=green if max(p[1] for p in t['points'])-min(p[1] for p in t['points'])<1e-5 else edge
 assert Counter(map(key,core_new))==Counter(map(key,parts[core]));doc['meshes'][doc['nodes'][core]['mesh']]=make_mesh(core_new,'Board solid substrate');doc['nodes'][core]['extras']=dict(reviewRole='substrate');parts[core]=core_new
 mask_removed={}
 for i in masks:
  result,area=clip_mask(parts[i],features['mounting_holes']);mask_removed[doc['nodes'][i]['name']]=area;doc['meshes'][doc['nodes'][i]['mesh']]=make_mesh(result,'Soldermask with open mounting bores');parts[i]=result
 for h in features['mounting_holes']:
  assert not any(hit_y(ts,h['x_mm'],h['z_mm']) for ts in parts.values()),h
 fid_triangles={f['reference']:[] for f in features['fiducials']};remaining=[]
 for t in parts[pads]:
  matched=[]
  for f in features['fiducials']:
   near=all(math.hypot(p[0]-f['x_mm'],p[2]-f['z_mm'])<=f['copper_diameter_mm']/2+.00002 for p in t['points']);side=all(p[1]>=top-.00002 for p in t['points']) if f['side']=='top' else all(p[1]<=bottom+.00002 for p in t['points'])
   if near and side:matched.append(f['reference'])
  assert len(matched)<=1
  (fid_triangles[matched[0]] if matched else remaining).append(t)
 assert Counter(key(t,True) for ts in [remaining,*fid_triangles.values()] for t in ts)==Counter(key(t,True) for t in parts[pads]);doc['meshes'][doc['nodes'][pads]['mesh']]=make_mesh(remaining,'Board pads excluding named fiducials')
 for f in features['fiducials']:
  ts=fid_triangles[f['reference']];assert ts;f['triangles']=len(ts);f['bounds_mm']=bounds(ts);f['surface_y_mm']=f['bounds_mm'][1][1] if f['side']=='top' else f['bounds_mm'][0][1];f['topology']=manifold(ts);assert f['topology']['nonmanifold_edges']==0;assert abs(f['bounds_mm'][1][0]-f['bounds_mm'][0][0]-f['copper_diameter_mm'])<.001
  mi=len(doc['meshes']);doc['meshes'].append(make_mesh(ts,f['reference']+' native copper'));ni=len(doc['nodes']);doc['nodes'].append(dict(name=f['reference'],mesh=mi,extras=dict(reviewFeature='fiducial',assemblySide=f['side'])));root['children'].append(ni)
 doc['buffers']=[dict(byteLength=len(binary))];js=json.dumps(doc,separators=(',',':')).encode();js+=b' '*((-len(js))%4)
 while len(binary)%4:binary.append(0)
 raw=struct.pack('<III',0x46546c67,2,28+len(js)+len(binary))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(binary),0x004e4942)+binary;Path(target).write_bytes(raw);new,nb=read(target)
 # Preserve every old component's mesh/material triangle stream and every old node transform.
 board_meshes={old['nodes'][i]['mesh'] for i in board_nodes}
 for i,(a,b) in enumerate(zip(old['meshes'],new['meshes'])):
  if i not in board_meshes:assert signature(old,data,a)==signature(new,nb,b),i
 for i,n in enumerate(old['nodes']):
  if i not in board_nodes and n is not old['nodes'][old['scenes'][old.get('scene',0)]['nodes'][0]]:assert n==new['nodes'][i]
 return dict(passed=True,source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),output_sha256=hashlib.sha256(raw).hexdigest(),substrate_topology=closed,substrate_geometry_unchanged=True,pad_geometry_preserved_by_partition=True,mask_removed_mm2=mask_removed,substrate_bounds_mm=core_bounds,features=features,scope='Display-only solid materials and mounting-hole mask openings; fiducials partition existing copper triangles. Native CAD unchanged.')
