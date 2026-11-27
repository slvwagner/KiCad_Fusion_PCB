"""Export reviewed routing into a matching native Fusion archive.

Uses the existing native container writer and reverse geometry mapping. Requires
identical source component placement/net membership and unchanged source pours.
Schematic/library documents remain exact. Native fill and mechanical refresh are
reported separately; this is not a fabrication approval.
"""
import argparse,json,copy,hashlib,zipfile
from pathlib import Path
import xml.etree.ElementTree as ET
from .workflow import documents
from .readback import semantic_board,child,children,value,atom,props,canonical,encoded
from collections import Counter
from .merge import frame,wire_from,via_from,via_mask,net,to_native
from ..emit.fusion_routing_return import _mm
from .policy import native_canonical
from ..emit.fusion import repack
from ..ir.fusion import FusionArchive


def ring(points):
    p=tuple(tuple(round(float(v),6) for v in xy) for xy in points)
    return min(p[i:]+p[:i] for p in (p,tuple(reversed(p))) for i in range(len(p)))


def _zone_layers(zone,copper):
    """A zone's layers from ``(layer ..)`` or ``(layers ..)``, ``*.Cu``/``F&B.Cu`` expanded against
    the mapped copper (the rule of ``fusion_board.zone_layers``, on readback's quoted atoms)."""
    node=child(zone,'layer') or child(zone,'layers')
    found=[]
    for name in (atom(x) for x in (node[1:] if node else [])):
        found.extend(copper if name=='*.Cu' else ('F.Cu','B.Cu') if name=='F&B.Cu' else (name,))
    return list(dict.fromkeys(found))


def build(source,board,policy,output):
    source,board,output=map(Path,(source,board,output))
    if output.exists():raise ValueError('Bundle output must be new')
    source_pin=hashlib.sha256(source.read_bytes()).hexdigest();board_pin=hashlib.sha256(board.read_bytes()).hexdigest()
    original=documents(source);docs=copy.deepcopy(original)
    current=semantic_board(board.read_text(encoding='utf-8-sig'))
    ctx=frame(current,docs['brd'],policy)
    native=docs['brd'].find('drawing/board')
    # A pour's clearance (``isolate``) and thermal gap (the ``slThermalIsolate`` rule) are compared
    # with the zone's own values -- the import writes them from these sources -- instead of
    # requiring one projection's constants (clearance 0, gap 0.5).
    rules={p.get('name'):p.get('value') for p in native.findall('designrules/param')}
    gap=round(_mm(rules['slThermalIsolate']),6) if rules.get('slThermalIsolate') else .5
    source_pours=[]
    for signal in native.findall('signals/signal'):
        for p in signal.findall('polygonpour'):
            source_pours.append((signal.get('name'),p.get('layer'),ring([(v.get('x'),v.get('y')) for v in p.findall('polygonoutlineobjects/vertex')]),float(p.get('width')),float(p.get('thermalwidth')),round(float(p.get('isolate') or 0),6),gap))
        if signal.findall('polygon'):raise ValueError('Legacy polygons need separate mapping')
    copper=[name for name in ctx['layers'] if name.endswith('.Cu')]
    target_pours=[]
    for item in current['items'].values():
        z=item['node']
        if z[0]!='zone':continue
        if len(children(z,'polygon'))!=1 or child(z,'keepout'):raise ValueError('Unsupported zone topology')
        on=_zone_layers(z,copper)
        if len(on)!=1 or on[0] not in ctx['layers']:raise ValueError('A pour must sit on one mapped copper layer: %s' % ', '.join(on))
        pts=children(child(child(z,'polygon'),'pts'),'xy')
        fill=child(z,'fill')
        target_pours.append((net(z,ctx),ctx['layers'][on[0]],ring([to_native(p[1:3],ctx) for p in pts]),float(value(z,'min_thickness')),float(value(fill,'thermal_bridge_width')),
                             round(float(value(child(z,'connect_pads'),'clearance',0)),6),round(float(value(fill,'thermal_gap',.5)),6)))
    if sorted(source_pours)!=sorted(target_pours):raise ValueError('Source and reviewed pours differ')
    signals={n.get('name'):n for n in native.findall('signals/signal')}
    for signal in signals.values():
        for node in list(signal):
            if node.tag=='via' or (node.tag=='wire' and node.get('layer') in set(policy['layers'].values())|{'19'}):signal.remove(node)
        for pour in signal.findall('polygonpour'):
            for fill in pour.findall('polygonfilldetails'):pour.remove(fill)
    counts=dict(tracks=0,vias=0,pours=len(target_pours))
    for item in current['items'].values():
        node=item['node']
        if node[0] in ('segment','arc'):
            name,attrs=wire_from(node,ctx);ET.SubElement(signals[name],'wire',attrs);counts['tracks']+=1
        elif node[0]=='via':
            name,attrs=via_from(node,ctx);mask=via_mask(node)
            if mask is not None:attrs['solderMask']='auto' if mask=='on' else 'off'
            ET.SubElement(signals[name],'via',attrs);counts['vias']+=1
    output.parent.mkdir(parents=True,exist_ok=True)
    exchange=repack(source,output,board=ET.tostring(docs['brd'],encoding='utf-8',xml_declaration=True))
    actual=documents(output)
    if any(native_canonical(actual[k])!=native_canonical(docs[k]) for k in docs):raise ValueError('Bundle readback differs')
    if hashlib.sha256(source.read_bytes()).hexdigest()!=source_pin or hashlib.sha256(board.read_bytes()).hexdigest()!=board_pin:raise ValueError('Input changed')
    return dict(schema_version=1,source_sha256=source_pin,reviewed_board_sha256=board_pin,
                bundle_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),counts=counts,exchange=exchange,policy=policy,
                schematic_and_libraries_preserved=True,component_placement_and_pad_nets_checked=True,
                original_pour_definitions_preserved=True,native_fill='refresh_required',mechanical_cache='sync_required',
                fusion_application_acceptance='not_verified',manufacturing_approved=False)


def verify_pad_projection(before,after,projection=None):
    aliases={(r['reference'],r['native_pad']) for r in (projection or {}).get('pads',[])}
    def pads(text):
        board=semantic_board(text);out={}
        for item in board['items'].values():
            fp=item['node']
            if fp[0]!='footprint':continue
            ref=props(fp).get('Reference');rows=[]
            for p in children(fp,'pad'):
                p=copy.deepcopy(p)
                if (ref,atom(p[1])) in aliases:
                    if child(p,'net'):raise ValueError('Pad projection cannot erase an electrical net')
                    p[1]='""'
                rows.append(encoded(canonical(['pad',*p[1:4],*[c for c in p[4:] if isinstance(c,list) and c[0] in {'at','size','drill','layers','net','roundrect_rratio'}]])))
            out[ref]=Counter(rows)
        return out
    left,right=pads(before),pads(after)
    if left!=right:raise ValueError('Forward conversion differs in component pads, sizes, holes, layers or net membership')
    return dict(passed=True,components=len(left),pads=sum(sum(p.values()) for p in left.values()),declared_support_pad_aliases=len(aliases))


def publish_review_bundle(root,output,report_path):
    """Publish only after a fresh native forward comparison against reviewed bytes."""
    from ..review import build as delivery
    from ..emit.kicad_pcb import import_board
    from .merge import verify_copper_projection
    root=Path(root).resolve();output=Path(output).resolve();directory=output.parent
    output.relative_to(root)
    pointer_path=root/'releases/current-review.json';prior=pointer_path.read_bytes();pointer=json.loads(prior)
    cfg=json.loads(delivery.require_record(root,pointer['source']).read_bytes())
    report=json.loads(Path(report_path).read_bytes())
    reviewed=delivery.require_record(root,cfg['inputs']['board'])
    if delivery.sha(reviewed)!=report['reviewed_board_sha256'] or delivery.sha(output)!=report['bundle_sha256']:raise ValueError('Review/bundle changed')
    docs=documents(output)
    schematic=delivery.require_record(root,cfg['inputs']['schematic'])
    if native_canonical(ET.fromstring(schematic.read_bytes()))!=native_canonical(docs['sch']):raise ValueError('Bundle schematic differs from current review source')
    native=directory/'current.brd';native.write_bytes(ET.tostring(docs['brd'],encoding='utf-8',xml_declaration=True))
    forward=directory/'verification/current.kicad_pcb'
    import_report=import_board(native,forward)
    proof=verify_copper_projection(reviewed.read_text(encoding='utf-8-sig'),forward.read_text(encoding='utf-8-sig'),docs['brd'],report['policy'])
    projection=json.loads(delivery.require_record(root,cfg['inputs']['pad_projection']).read_bytes()) if 'pad_projection' in cfg['inputs'] else None
    proof['pad_geometry']=verify_pad_projection(reviewed.read_text(encoding='utf-8-sig'),forward.read_text(encoding='utf-8-sig'),projection)
    proof.update(reviewed_board_sha256=delivery.sha(reviewed),bundle_sha256=delivery.sha(output),forward_board_sha256=delivery.sha(forward),schematic_canonical_match=True)
    proof_path=directory/'verified-routing.json';proof_path.write_text(json.dumps(proof,indent=2)+'\n')
    # Keep every saved KiCad byte; only the ancestry manifest is enriched.
    package=delivery.require_record(root,cfg['inputs']['kicad_package']);new_package=directory/'Current-KiCad-project.zip'
    old_doc=json.loads(delivery.require_record(root,cfg['inputs']['kicad_review']).read_bytes())
    with FusionArchive(output) as native_archive:
        native_hashes=dict(fusion_board_sha256=hashlib.sha256(native_archive.board_bytes()).hexdigest(),fusion_schematic_sha256=hashlib.sha256(native_archive.schematic_bytes()).hexdigest())
    with zipfile.ZipFile(package) as source,zipfile.ZipFile(new_package,'w',zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data=source.read(info.filename)
            if info.filename.endswith('/project-manifest.json'):
                manifest=json.loads(data);manifest.update(native_hashes);data=(json.dumps(manifest,indent=1,sort_keys=True)+'\n').encode()
            target.writestr(info,data)
    old_doc['archive']=delivery.record(root,new_package)
    new_doc=directory/'kicad-review.json';new_doc.write_text(json.dumps(old_doc,indent=2)+'\n')
    cfg['inputs']['kicad_package']=delivery.record(root,new_package);cfg['inputs']['kicad_review']=delivery.record(root,new_doc)
    for key in list(cfg['inputs']):
        if key.startswith('fusion_source_'):del cfg['inputs'][key]
    cfg['inputs']['fusion_bundle']=delivery.record(root,output);cfg['inputs']['fusion_routing_verification']=delivery.record(root,proof_path)
    cfg['scope']='Current Fusion routing bundle and paired KiCad project: native forward comparison verifies every routed track/via and original pours are preserved. Native schematic and library caches are retained. Fusion refill and 3D synchronization are required; manufacturing approval is not issued.'
    cfg['missing_inputs']=list(cfg.get('missing_inputs',[]))+['Current F3Z requires Fusion refill and 3D synchronization; mechanical cache is retained from the native template.']
    policy=json.loads(delivery.require_record(root,cfg['policy']).read_bytes())
    policy['downloads']=[k for k in policy['downloads'] if not k.startswith('fusion_source_')]
    policy['downloads']+=['fusion_bundle','fusion_routing_verification']
    policy_path=directory/'review-policy.json';policy_path.write_text(json.dumps(policy,indent=2)+'\n');cfg['policy']=delivery.record(root,policy_path)
    source_path=directory/'review-source.json';source_path.write_text(json.dumps(cfg,indent=2)+'\n')
    result=delivery.build(root,source_path.relative_to(root),publish=False)
    with delivery.build_lock(root):
        if pointer_path.read_bytes()!=prior:raise ValueError('Common review advanced during bundle generation')
        delivery.verify_delivery(root,result);delivery.publish_review(root,pointer_path,result,prior)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('source','board','policy','output','report'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--review-root',type=Path,help='Publish matching current review after native verification')
    a=p.parse_args();result=build(a.source,a.board,json.loads(a.policy.read_bytes()),a.output)
    a.report.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result['counts']))
    if a.review_root:print(publish_review_bundle(a.review_root,a.output,a.report)['review_page'])
if __name__=='__main__':main()
