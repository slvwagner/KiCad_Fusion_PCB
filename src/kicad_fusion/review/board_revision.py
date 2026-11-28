"""Apply an explicit schematic-to-board revision in a fresh project copy.

Use the native netlist for pad assignments and reference identity. Retain existing
placements and rules, add declared library footprints, and cut only old-net track
ends touching electrically changed pads. Every cut is recorded. Placement is not
routing completion; native DRC and uncapped connectivity are reported as found.

Optional ``routing_from`` in the plan, ``{"design": path under root, "sha256": ..., "layers":
{"F.Cu": "1", "B.Cu": "304"}, "replace_existing": false}``, copies the routing of a returned Fusion board onto the
revised board (``emit.fusion_routing_return``: same parts and outline required; copper on
unmapped layers and airwires are findings in ``routing-return.json``); zones are refilled
by the DRC run and the refilled board is the reported one.
"""
# No package-relative import at module level: the KiCad worker runs this file as a script
# (``python -I board_revision.py --worker``), where ``..`` has no parent package.
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def save(path, data):
    Path(path).write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def propose_passives(board_path, requests, body_bounds):
    """Find conservative two-pad placements near declared support-pin anchors.

    Pad circumscribed circles clear retained copper and holes. Body envelopes
    are caller-supplied evidence: ``body_bounds`` for retained parts and each
    request's ``body_size`` ``[along the pads, across]`` in mm for the proposed
    part (a fixed 2.0 x 1.2 mm body was assumed before, right for one package
    only). ``side`` is ``top`` (default) or ``bottom``; pads are checked on that
    side's copper. This proposes positions; native DRC is still
    required, and it does not establish routability.
    """
    from ..ir.sexpr import parse, children
    from ..autoroute import maze, campaign
    from .schematic_revision import props
    tree=parse(Path(board_path).read_text(encoding='utf-8-sig'))
    for fp in list(children(tree,'footprint')):
        if props(fp).get('Reference') in requests:tree.remove(fp)
    rules=campaign.project_rules(board_path)
    profile=maze.Profile(track_width=rules['track_width'],clearance=rules['clearance'],
        hole_clearance=rules['hole_clearance'],drill_clearance=rules['hole_to_hole'],
        via_drill=rules['via_drill'],via_diameter=rules['via_diameter'])
    model=maze.BoardModel(tree,{'Default':profile});result={}; occupied=list(body_bounds)
    for ref,request in requests.items():
        x,y=request['anchor'];radius=request.get('radius',4);step=request.get('step',0.2)
        width=math.hypot(*request['pad_size']); spacing=request['pad_spacing']; found=[]
        if 'body_size' not in request:raise ValueError('Request needs body_size [along, across] in mm: '+ref)
        along,across=(float(v)/2 for v in request['body_size'])
        side=request.get('side','top')
        if side not in ('top','bottom'):raise ValueError('side must be top or bottom: '+ref)
        layer='F.Cu' if side=='top' else 'B.Cu'
        count=math.ceil(radius/step)
        for ix in range(-count,count+1):
            for iy in range(-count,count+1):
                cx,cy=x+ix*step,y+iy*step
                for angle in (0,90,180,270):
                    rad=math.radians(angle); dx=spacing/2*math.cos(rad);dy=-spacing/2*math.sin(rad)
                    pads=[(cx-dx,cy-dy),(cx+dx,cy+dy)]
                    if not all(maze._inside_poly_outlines(p,model.outline) for p in pads):continue
                    halfx,halfy=(along,across) if angle%180==0 else (across,along)
                    bounds=[cx-halfx,cy-halfy,cx+halfx,cy+halfy]
                    if any(min(bounds[2],b[2])>max(bounds[0],b[0]) and min(bounds[3],b[3])>max(bounds[1],b[1]) for b in occupied):continue
                    if any(maze._seg_point(a,b,p)<rules['edge_clearance']+width/2 for p in pads for a,b in model.outline):continue
                    if not all(model.point_clear(net,layer,*p,width) for net,p in zip(request['nets'],pads)):continue
                    score=math.dist(pads[0],(x,y))
                    found.append((score,cx,cy,angle,bounds))
        if not found:raise ValueError('No conservative placement near support pin: '+ref)
        score,cx,cy,angle,bounds=min(found)
        result[ref]=dict(x=round(cx,6),y=round(cy,6),angle=angle,side=side,pad_to_owner_mm=round(score,4))
        occupied.append(bounds)
    return result


def propose_escape(board_path, reference_pin, layer, radius=4, step=0.1, width=None, drill=None, diameter=None):
    """Find a legal nearby via with a short checked surface escape from a pad.

    Track width and via sizes default to the project's own rules (``campaign.project_rules``);
    a value given explicitly may only be larger, never below those rules."""
    from ..ir.sexpr import parse
    from ..autoroute import maze,campaign
    from ..autoroute.rule_dimensions import effective_dimensions, check_annulus
    rules=effective_dimensions(board_path,campaign.project_rules(board_path))
    width=rules['track_width'] if width is None else width
    drill=rules['via_drill'] if drill is None else drill
    diameter=max(rules['via_diameter'],drill+2*rules['via_annular_width']) if diameter is None else diameter
    for name,value,floor in (('width',width,rules['track_width']),('drill',drill,rules['via_drill']),('diameter',diameter,rules['via_diameter'])):
        if value<floor-1e-9:raise ValueError('Escape %s %.4g is below the project rule %.4g'%(name,value,floor))
    check_annulus(drill,diameter,rules)
    profile=maze.Profile(track_width=width,clearance=rules['clearance'],hole_clearance=rules['hole_clearance'],
        drill_clearance=rules['hole_to_hole'],via_drill=drill,via_diameter=diameter,edge_clearance=rules['edge_clearance'])
    model=maze.BoardModel(parse(Path(board_path).read_text()),{'Default':profile})
    pads=[p for p in model.pads if p.label==reference_pin and layer in p.layers]
    if not pads:raise ValueError('Escape pad absent from requested layer')
    pad=max(pads,key=lambda p:p.size_x*p.size_y);start=(pad.x,pad.y);count=math.ceil(radius/step)
    offsets=sorted((math.hypot(i,j),i,j) for i in range(-count,count+1) for j in range(-count,count+1) if math.hypot(i,j)*step<=radius)
    clear=lambda a,b:model.segment_clear(pad.net,layer,a,b,width)
    for _,i,j in offsets:
        x,y=pad.x+i*step,pad.y+j*step
        if not maze._inside_poly_outlines((x,y),model.outline):continue
        if any(maze._seg_point(a,b,(x,y))<rules['edge_clearance']+diameter/2 for a,b in model.outline):continue
        if not model.via_clear(pad.net,x,y):continue
        points=maze.octilinear([start,(x,y)],clear)
        if not all(clear(a,b) for a,b in zip(points,points[1:])):continue
        return dict(net=pad.net,drill_mm=drill,diameter_mm=diameter,positions=[[round(x,6),round(y,6)]],
            paths=[dict(layer=layer,width_mm=width,points=points)],source_terminal=reference_pin)
    raise ValueError('No legal short escape near '+reference_pin)


def route_local(board_path, plan_path, output):
    """Route declared critical pairs on their allowed layers with native acceptance."""
    from ..ir.sexpr import parse
    from ..autoroute import maze, boards, campaign
    from ..fab import gate
    from .playground import copy_electronics
    plan=json.loads(Path(plan_path).read_bytes());board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Routing output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    rules=campaign.project_rules(board_path)
    if plan['width_mm']<rules['track_width']:raise ValueError('Route width is below project width')
    profile=maze.Profile(track_width=plan['width_mm'],clearance=rules['clearance'],
        hole_clearance=rules['hole_clearance'],drill_clearance=rules['hole_to_hole'],
        via_drill=plan['via_drill_mm'],via_diameter=plan['via_diameter_mm'])
    model=maze.BoardModel(parse(out.read_text()),{'Default':profile})
    pairs=[]
    for left,right in plan['pairs']:
        endpoints=[];endpoint_nets=[]
        for label in (left,right):
            if isinstance(label,dict):
                x,y=label['at'];net=label['net'];layer=label['layer']
                vias=[v for v in model.vias if v.net==net and math.hypot(v.x-x,v.y-y)<1e-5]
                if not vias or layer not in plan['layers']:raise ValueError('Explicit routing anchor must be an existing same-net via on an allowed layer')
                endpoints.append(maze.Terminal(x,y,layer,radius=vias[0].radius));endpoint_nets.append(net)
                continue
            pads=[p for p in model.pads if p.label==label and any(layer in p.layers for layer in plan['layers'])]
            if not pads:raise ValueError('Routing terminal not found: '+label)
            pad=max(pads,key=lambda p:p.size_x*p.size_y)
            layer=next(layer for layer in plan['layers'] if layer in pad.layers)
            endpoints.append(maze.Terminal(pad.x,pad.y,layer,pad=pad))
            endpoint_nets.append(pad.net)
        if endpoint_nets[0]!=endpoint_nets[1]:raise ValueError('Routing pair has different nets')
        pairs.append(dict(a=endpoints[0],b=endpoints[1],net=endpoint_nets[0]))
    measurements=[]
    def measure(path):
        import shutil
        # The router's temporary candidate must resolve the same portable
        # libraries as the baseline, otherwise missing-library findings judge
        # the test harness instead of the proposed copper.
        if Path(path).parent.resolve()!=out.parent.resolve():
            for source in out.parent.rglob('*'):
                if source.is_file() and (source.suffix in ('.kicad_mod','.kicad_sym') or source.name in ('fp-lib-table','sym-lib-table')):
                    target=Path(path).parent/source.relative_to(out.parent)
                    target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        pro=Path(path).with_suffix('.kicad_pro');original=pro.read_bytes()
        result=boards._run_worker('verify',path)
        pro.write_bytes(original)
        report=Path(path).with_suffix('.drc.json');gate.run_drc(path,report)
        data=json.loads(report.read_bytes());result['drc_objects']=len(data['violations'])
        measurements.append(dict(board_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),**result,violations=data['violations']))
        save(output/'routing-measurements.json',measurements)
        (output/('measurement-%03d.kicad_pcb'%(len(measurements)-1))).write_bytes(Path(path).read_bytes())
        return result
    result=maze.repair(board_path,out,pairs,profiles={'Default':profile},measure=measure,
        layers=plan['layers'],max_seconds_per_pair=plan.get('max_seconds_per_pair',5))
    save(output/'routing-plan.json',plan);save(output/'routing-report.json',result)
    return result


def add_return_plane(board_path, plan_path, output):
    """Add a scoped return pour using an existing same-net zone's constraints."""
    import copy,uuid
    from ..ir.sexpr import parse,children,child,value,dumps,Node,Q
    from ..autoroute import boards
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output);plan=json.loads(Path(plan_path).read_bytes())
    if output.exists():raise ValueError('Plane output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    tree=parse(out.read_text())
    if plan.get('replace_uuid'):
        previous=[z for z in children(tree,'zone') if str(value(z,'uuid'))==plan['replace_uuid']]
        if len(previous)!=1 or str(value(previous[0],'net'))!=plan['net'] or str(value(previous[0],'layer'))!=plan['layer']:
            raise ValueError('Explicit return-plane replacement does not match')
        tree.remove(previous[0])
    templates=[z for z in children(tree,'zone') if str(value(z,'net'))==plan['net']]
    if not templates:raise ValueError('Return plane requires an existing same-net zone template')
    zone=copy.deepcopy(templates[0]);zone[:]=[n for n in zone if not(isinstance(n,Node) and n[0] in ('filled_polygon','fill_segments','polygon','priority'))]
    if plan.get('solid_connections'):
        connection=child(zone,'connect_pads');connection.insert(1,'yes')
    if plan.get('remove_unconnected_islands'):
        fill=child(zone,'fill');mode=child(fill,'island_removal_mode')
        if mode is None:fill.append(Node(['island_removal_mode','0']))
        else:mode[1]='0'  # pcbnew.ISLAND_REMOVAL_MODE_ALWAYS
    child(zone,'layer')[1]=Q(plan['layer']);child(zone,'uuid')[1]=Q(str(uuid.uuid5(uuid.NAMESPACE_URL,json.dumps(plan,sort_keys=True))))
    zone.append(Node(['priority',str(plan['priority'])]));zone.append(Node(['polygon',Node(['pts',*[Node(['xy',str(x),str(y)]) for x,y in plan['outline']]])]))
    tree.append(zone);out.write_text(dumps(tree)+'\n',encoding='utf-8')
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes()
    state=boards._run_worker('verify',out);pro.write_bytes(original)
    gate.run_drc(out,output/'drc.json',schematic_parity=True)
    save(output/'plane-plan.json',plan);save(output/'plane-report.json',state)
    return state


def add_stitches(board_path, plan_path, output):
    """Place declared return vias/traces only where the full copper model allows them."""
    from ..ir.sexpr import parse,dumps
    from ..autoroute import boards,maze,campaign
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output);plan=json.loads(Path(plan_path).read_bytes())
    if output.exists():raise ValueError('Stitch output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    rules=campaign.project_rules(out)
    profile=maze.Profile(track_width=rules['track_width'],clearance=rules['clearance'],
        hole_clearance=rules['hole_clearance'],drill_clearance=rules['hole_to_hole'],
        via_drill=plan['drill_mm'],via_diameter=plan['diameter_mm'])
    tree=parse(out.read_text());placed=[]
    for path in plan.get('paths',[]):
        model=maze.BoardModel(tree,{'Default':profile});width=path.get('width_mm',rules['track_width'])
        if width<rules['track_width']:raise ValueError('Return trace is below the project width')
        if not all(model.segment_clear(plan['net'],path['layer'],a,b,width) for a,b in zip(path['points'],path['points'][1:])):
            raise ValueError('Return trace blocked')
        model.write_route(tree,maze.Route(paths=[(path['layer'],path['points'])],vias=[]),plan['net'],width)
    for x,y in plan['positions']:
        model=maze.BoardModel(tree,{'Default':profile})
        if not model.via_clear(plan['net'],x,y):
            radius=plan.get('search_radius_mm',0);step=plan.get('search_step_mm',0.1);count=math.floor(radius/step)
            candidates=sorted((math.hypot(i,j),x+i*step,y+j*step) for i in range(-count,count+1) for j in range(-count,count+1) if math.hypot(i,j)*step<=radius)
            found=next(((a,b) for _,a,b in candidates if model.via_clear(plan['net'],a,b)),None)
            if found is None:raise ValueError('Return via blocked: '+str((x,y)))
            x,y=found
        if any(maze._seg_point(a,b,(x,y))<rules['edge_clearance']+profile.via_diameter/2 for a,b in model.outline):raise ValueError('Return via too near board edge')
        model.write_route(tree,maze.Route(paths=[],vias=[(x,y)]),plan['net'],rules['track_width']);placed.append([x,y])
    out.write_text(dumps(tree)+'\n',encoding='utf-8')
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes();state=boards._run_worker('verify',out);pro.write_bytes(original)
    native=maze.BoardModel(parse(out.read_text()),{'Default':profile})
    for x,y in placed:
        matching=[v for v in native.vias if math.hypot(v.x-x,v.y-y)<1e-5]
        if not matching or any(v.net!=plan['net'] for v in matching):
            raise ValueError('Native refill changed a declared via net; connect the via to its intended pad in the same transaction')
    gate.run_drc(out,output/'drc.json',schematic_parity=True)
    save(output/'stitch-plan.json',plan);save(output/'stitch-report.json',dict(state,placed=placed));return state


def clear_generated_tracks(board_path, baseline_board, net, window, output):
    """Remove only generated tracks of one net inside an explicit repair region."""
    from ..ir.sexpr import parse,children,child,value,dumps
    from ..autoroute import boards
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Repair output must be new')
    protected={str(value(n,'uuid')) for n in children(parse(Path(baseline_board).read_text()),'segment')}
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    tree=parse(out.read_text());removed=[]
    for track in list(children(tree,'segment')):
        if str(value(track,'uuid')) in protected or str(value(track,'net'))!=net:continue
        pts=[list(map(float,child(track,key)[1:])) for key in ('start','end')]
        if not all(window[0]<=x<=window[2] and window[1]<=y<=window[3] for x,y in pts):continue
        removed.append(dumps(track));tree.remove(track)
    out.write_text(dumps(tree)+'\n',encoding='utf-8')
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes();state=boards._run_worker('verify',out);pro.write_bytes(original)
    gate.run_drc(out,output/'drc.json',schematic_parity=True)
    save(output/'repair-report.json',dict(state,net=net,window=window,removed_tracks=removed));return state


def worker(config_path):
    import pcbnew
    cfg=json.loads(Path(config_path).read_bytes())
    if pcbnew.Version()!=cfg['version']: raise ValueError('KiCad version differs')
    board=pcbnew.LoadBoard(cfg['board']); nets={str(n.GetNetname()):n for n in board.GetNetsByNetcode().values()}
    def net(name):
        if name not in nets:
            n=pcbnew.NETINFO_ITEM(board,name);board.Add(n);nets[name]=n
        return nets[name]
    if cfg.get('reference_positions'):
        found=set()
        for fp in board.GetFootprints():
            ref=fp.GetReference()
            if ref not in cfg['reference_positions']:continue
            setting=cfg['reference_positions'][ref];field=fp.Reference()
            field.SetPosition(pcbnew.VECTOR2I(*[pcbnew.FromMM(v) for v in setting['position']]))
            field.SetTextAngle(pcbnew.EDA_ANGLE(setting.get('angle',0),pcbnew.DEGREES_T))
            size=pcbnew.FromMM(setting['size_mm'])
            field.SetTextSize(pcbnew.VECTOR2I(size,size))
            field.SetTextThickness(pcbnew.FromMM(setting['thickness_mm']))
            found.add(ref)
        if found!=set(cfg['reference_positions']):raise ValueError('Missing reference in presentation plan')
        pcbnew.SaveBoard(cfg['board'],board)
        save(cfg['result'],dict(references=sorted(found)))
        return
    if cfg.get('move_only'):
        moves=[]
        for fp in board.GetFootprints():
            ref=fp.GetReference()
            if ref not in cfg['moves']:continue
            before={pad.m_Uuid.AsString():(pad.GetPosition(),pad.GetNetname()) for pad in fp.Pads()}
            setting=cfg['moves'][ref]
            old_position=fp.GetPosition();old_angle=fp.GetOrientationDegrees()
            fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(setting['x']),pcbnew.FromMM(setting['y'])))
            fp.SetOrientationDegrees(setting['angle'])
            for pad in fp.Pads():
                old,name=before[pad.m_Uuid.AsString()];new=pad.GetPosition()
                for track in board.GetTracks():
                    if isinstance(track,pcbnew.PCB_VIA) or track.GetNetname()!=name:continue
                    if track.GetStart()==old:track.SetStart(new)
                    if track.GetEnd()==old:track.SetEnd(new)
            moves.append(dict(reference=ref,old=[pcbnew.ToMM(old_position.x),pcbnew.ToMM(old_position.y),old_angle],new=setting))
        if len(moves)!=len(cfg['moves']):raise ValueError('Missing footprint in movement plan')
        board.BuildConnectivity();pcbnew.ZONE_FILLER(board).Fill(board.Zones());pcbnew.SaveBoard(cfg['board'],board)
        save(cfg['result'],dict(moves=moves,unconnected=board.GetConnectivity().GetUnconnectedCount(False)))
        return
    if cfg.get('rename_only'):
        changes=[]
        for item in [*board.GetTracks(),*board.Zones(),*[p for fp in board.GetFootprints() for p in fp.Pads()]]:
            old=item.GetNetname()
            if old in cfg['net_renames']:
                target=cfg['net_renames'][old];item.SetNet(net(target));changes.append(dict(uuid=item.m_Uuid.AsString(),old=old,new=target))
        board.BuildConnectivity();pcbnew.ZONE_FILLER(board).Fill(board.Zones());pcbnew.SaveBoard(cfg['board'],board)
        save(cfg['result'],dict(changes=changes,unconnected=board.GetConnectivity().GetUnconnectedCount(False)))
        return
    aliases=cfg['net_renames']; changed=[]; removed=[]
    for fp in board.GetFootprints():
        ref=fp.GetReference()
        for pad in fp.Pads():
            old=pad.GetNetname(); target=cfg['terminals'].get(ref,{}).get(pad.GetNumber())
            if target is not None and old and aliases.get(old,old)!=target:
                changed.append((pad,old,target,ref,pad.GetNumber()))
    # Preserve unchanged copper. Changed pad endpoints must not carry the old
    # excitation into a new amplifier rail; the native DRC checks the result.
    for item in list(board.GetTracks()):
        matches=[row for row in changed if row[1]==item.GetNetname()
                 and (row[0].HitTest(item.GetStart(),pcbnew.FromMM(cfg.get('cut_margin_mm',0))) or row[0].HitTest(item.GetEnd(),pcbnew.FromMM(cfg.get('cut_margin_mm',0))))]
        if not matches: continue
        if isinstance(item,pcbnew.PCB_VIA):
            targets={r[2] for r in matches}
            if len(targets)!=1: raise ValueError('Via touches pads with different revised nets')
            item.SetNet(net(targets.pop()))
        else:
            removed.append(dict(uuid=str(item.m_Uuid.AsString()),net=item.GetNetname(),
                start=[pcbnew.ToMM(item.GetStart().x),pcbnew.ToMM(item.GetStart().y)],
                end=[pcbnew.ToMM(item.GetEnd().x),pcbnew.ToMM(item.GetEnd().y)],
                layer=item.GetLayerName(),width_mm=pcbnew.ToMM(item.GetWidth())))
            board.Delete(item)
    for item in [*board.GetTracks(),*board.Zones()]:
        name=item.GetNetname()
        if name in aliases: item.SetNet(net(aliases[name]))
    footprints={fp.GetReference():fp for fp in board.GetFootprints()}
    # Declared removals: parts the schematic no longer has. Copper ending on their pads
    # is cut and recorded; the footprint goes with every pad and graphic it owns.
    removed_parts=[]
    for ref in cfg.get('removals',[]):
        if ref not in footprints: raise ValueError('Removed footprint absent from board: '+ref)
        fp=footprints.pop(ref); pads=list(fp.Pads())
        for item in list(board.GetTracks()):
            if any(pad.HitTest(item.GetStart()) or pad.HitTest(item.GetEnd()) for pad in pads):
                removed.append(dict(uuid=str(item.m_Uuid.AsString()),net=item.GetNetname(),reason='ended on removed '+ref,
                    layer=item.GetLayerName()))
                board.Delete(item)
        removed_parts.append(dict(reference=ref,footprint=str(fp.GetFPID().GetUniStringLibItemName()),
            x_mm=pcbnew.ToMM(fp.GetPosition().x),y_mm=pcbnew.ToMM(fp.GetPosition().y),side='bottom' if fp.IsFlipped() else 'top'))
        board.Delete(fp)
    for ref,entry in cfg['additions'].items():
        if ref in footprints: raise ValueError('Added footprint already exists: '+ref)
        path=Path(entry['path']); fp=pcbnew.FootprintLoad(str(path.parent),path.stem)
        if fp is None: raise ValueError('Cannot load footprint: '+str(path))
        board.Add(fp);fp.SetReference(ref)
        nick,bare=cfg['components'][ref]['footprint'].split(':',1)
        fp.SetFPID(pcbnew.LIB_ID(nick,bare))
        fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(entry['x']),pcbnew.FromMM(entry['y'])))
        fp.SetOrientationDegrees(entry.get('angle',0))
        if entry.get('side','top')!='top': raise ValueError('Only top-side additions supported')
        footprints[ref]=fp
    for ref,fp in footprints.items():
        if ref not in cfg['components']: raise ValueError('Board component absent from schematic: '+ref)
        fp.SetValue(cfg['components'][ref]['value'])
        for pad in fp.Pads():
            target=cfg['terminals'].get(ref,{}).get(pad.GetNumber())
            if target is not None: pad.SetNet(net(target))
            elif pad.GetNetname() in aliases: pad.SetNet(net(aliases[pad.GetNetname()]))
    board.BuildConnectivity();pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(cfg['board'],board)
    save(cfg['result'],dict(added=sorted(cfg['additions']),removed_parts=removed_parts,removed_copper=removed,
        pad_net_changes=[dict(reference=r,pin=n,old=old,new=target) for p,old,target,r,n in changed]))


def build(root, revision, plan_path, output):
    from .. import env
    from ..ir.sexpr import parse, children, child, dumps, Q, Node
    from ..emit.linked_import import _run
    from ..autoroute import boards
    from .playground import copy_electronics, project_entrypoints
    from .project_links import repair
    from .schematic_revision import sha
    root=Path(root).resolve(); revision=root/revision;output=root/output
    for p in (revision,output):p.resolve().relative_to(root)
    if output.exists():raise ValueError('Output must be new')
    recipe=json.loads(Path(plan_path).read_bytes()); source_report=json.loads((revision/'revision-report.json').read_bytes())
    for name,digest in source_report['outputs'].items():
        if sha(revision/name)!=digest:raise ValueError('Source schematic revision changed')
    output.mkdir(parents=True); project=output/'project';copy_electronics(revision/'project',project)
    board,sch,pro=project_entrypoints(project)
    original_project=pro.read_bytes()
    _run([env.kicad_cli(),'sch','export','netlist','--format','kicadxml','-o',output/'netlist.xml',sch],output/'netlist.log')
    _run([env.kicad_cli(),'sch','export','netlist','--format','kicadsexpr','-o',output/'netlist.net',sch],output/'netlist-native.log')
    xml=ET.fromstring((output/'netlist.xml').read_bytes());components={};terminals={}
    for c in xml.findall('components/comp'):
        if not c.findtext('footprint') or any(p.get('name')=='exclude_from_board' for p in c.findall('property')):continue
        components[c.get('ref')]=dict(value=c.findtext('value'),footprint=c.findtext('footprint'),datasheet=c.findtext('datasheet') or '')
    from ..ir.sexpr import value
    native=parse((output/'netlist.net').read_text(encoding='utf-8'))
    for n in children(child(native,'nets'),'net'):
        for p in children(n,'node'):
            ref=str(value(p,'ref'));pin=str(value(p,'pin'))
            if ref in components:terminals.setdefault(ref,{})[pin]=str(value(n,'name'))
    canonical={n.get('name'):terminals[p.get('ref')][p.get('pin')]
               for n in xml.findall('nets/net') for p in n.findall('node') if p.get('ref') in components}
    tree=parse(board.read_text(encoding='utf-8-sig')); existing={str(p[2]) for fp in children(tree,'footprint') for p in children(fp,'property') if p[1]=='Reference'}
    if set(components)-existing != set(recipe['placements']):raise ValueError('Every added footprint needs a placement')
    removals=list(recipe.get('removals',[]))
    if set(removals)-existing:raise ValueError('Declared removal not on the board: '+', '.join(sorted(set(removals)-existing)))
    if set(removals)&set(components):raise ValueError('Declared removal is still in the schematic: '+', '.join(sorted(set(removals)&set(components))))
    leftover=existing-set(components)-set(removals)-{r for r in existing if not r or r.startswith('U$') or r.startswith('#')}
    # KiCad's EAGLE importer writes a reference with no letter prefix ("4") as "UNK4" on the board
    # (``fusion_bindings.native_name``); such a part is the schematic's, footprint field or not
    schematic_refs={c.get('ref') for c in xml.findall('components/comp')}
    leftover={r for r in leftover if not (r.startswith('UNK') and r[3:] in schematic_refs)}
    if leftover:raise ValueError('Board parts absent from the schematic and not declared as removals: '+', '.join(sorted(leftover)))
    additions={}
    for ref,placement in recipe['placements'].items():
        nick,bare=components[ref]['footprint'].split(':',1)
        if nick!='RevisionFootprints':raise ValueError('Addition needs a portable revision footprint')
        additions[ref]=dict(placement,path=str(project/'RevisionFootprints.pretty'/(bare+'.kicad_mod')))
        changes=recipe.get('plated_pad_overrides',{}).get(ref,{})
        if changes:
            path=Path(additions[ref]['path']);fp=parse(path.read_text())
            for pad in children(fp,'pad'):
                if pad[2]!='thru_hole' or str(pad[1]) not in changes:continue
                settings=changes[str(pad[1])]
                child(pad,'drill')[1]=str(settings['drill_mm'])
                child(pad,'size')[1:]=[str(settings['diameter_mm'])]*2
            path.write_text(dumps(fp)+'\n',encoding='utf-8')
    # the worker sets every board part's value and pad nets from the schematic: an importer-named
    # board part (UNK9 for schematic symbol 9) takes those of its symbol under its board name
    comps={c.get('ref'):c for c in xml.findall('components/comp')}
    for board_ref in sorted(r for r in existing if r.startswith('UNK') and r[3:] in comps and r not in components):
        symbol=board_ref[3:]
        components[board_ref]=dict(value=comps[symbol].findtext('value'),footprint=comps[symbol].findtext('footprint') or '',
                                   datasheet=comps[symbol].findtext('datasheet') or '',schematic_reference=symbol)
        for n in children(child(native,'nets'),'net'):
            for node in children(n,'node'):
                if str(value(node,'ref'))==symbol:terminals.setdefault(board_ref,{})[str(value(node,'pin'))]=str(value(n,'name'))
    cfg=dict(board=str(board),version=env.kicad_version(),components=components,terminals=terminals,
        net_renames={old:canonical.get(new,new) for old,new in recipe['net_renames'].items()},additions=additions,removals=removals,
        cut_margin_mm=recipe.get('cut_margin_mm',0),result=str(output/'mutation.json'))
    save(output/'worker-input.json',cfg);save(output/'board-plan.json',recipe)
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__),'--worker',output/'worker-input.json'],output/'worker.log')
    # Native SaveBoard materializes project defaults. Preserve the source
    # project bytes and run DRC using that exact original rule configuration.
    if pro.read_bytes()!=original_project:
        (output/'engine-materialized-project.json').write_bytes(pro.read_bytes())
        pro.write_bytes(original_project)
    linked=output/'linked.kicad_pcb';repair(board,output/'netlist.xml',project,linked);board.write_bytes(linked.read_bytes())
    tree=parse(board.read_text(encoding='utf-8-sig'))
    # Copy support ownership metadata into the board from its source recipe.
    source_plan=json.loads((revision/'revision-plan.json').read_bytes()); parts={p['ref']:p for p in source_plan['parts']}
    for fp in children(tree,'footprint'):
        ref=next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference')
        if ref not in parts:continue
        fields=dict(parts[ref].get('metadata',{}),Datasheet=components[ref]['datasheet'])
        for key,val in fields.items():
            field=next((p for p in children(fp,'property') if p[1]==key),None)
            if field is not None:field[2]=Q(val);continue
            at=child(fp,'at');fp.append(Node(['property',Q(key),Q(val),Node(['at',at[1],at[2],'0']),Node(['layer',Q('F.Fab')]),Node(['hide','yes']),Node(['effects',Node(['font',Node(['size','1','1']),Node(['thickness','0.15'])])])]))
    board.write_text(dumps(tree)+'\n',encoding='utf-8')
    routing='pending';refill=[]
    if recipe.get('locks'):
        # Declared placement locks ({reference: true|false}): a part fixed by a mechanical
        # constraint is written ``(locked yes)``; the Fusion export carries it as locked="yes".
        from ..ir.sexpr import footprint_reference
        tree=parse(board.read_text(encoding='utf-8'))
        fps={footprint_reference(fp):fp for fp in children(tree,'footprint')}
        unknown=set(recipe['locks'])-set(fps)
        if unknown:raise ValueError('Lock declared for a part not on the board: '+', '.join(sorted(unknown)))
        for ref,lock in recipe['locks'].items():
            fp=fps[ref]
            while 'locked' in fp[1:]:fp.remove('locked')
            for n in list(children(fp,'locked')):fp.remove(n)
            if lock:fp.insert(2,Node(['locked','yes']))
        board.write_text(dumps(tree)+'\n',encoding='utf-8')
    if recipe.get('native_pads'):
        # Declared pad changes that bring footprints in line with the owner's native library
        # packages (emit.native_pad_sync); each pad is checked at its recorded starting position.
        from ..emit.native_pad_sync import apply as apply_pads
        tree=parse(board.read_text(encoding='utf-8'))
        fps={next(str(p[2]) for p in children(fp,'property') if p[1]=='Reference'):fp for fp in children(tree,'footprint')}
        for c in recipe['native_pads']['changes']:
            pad=next((p for p in children(fps[c['reference']],'pad') if str(p[1])==c['pad']),None)
            if pad is None or [round(float(v),6) for v in child(pad,'at')[1:3]]!=[round(v,6) for v in c['before']]:
                raise ValueError('Native pad change does not start where recorded: %s.%s'%(c['reference'],c['pad']))
        board.write_text(dumps(apply_pads(tree,recipe['native_pads']['changes']))+'\n',encoding='utf-8')
        refill=['--refill-zones','--save-board']
    if recipe.get('routing_from'):
        from ..emit.fusion import FusionArchive
        from ..emit.fusion_routing_return import transfer
        spec=recipe['routing_from'];design=root/spec['design'];design.resolve().relative_to(root)
        if sha(design)!=spec['sha256']:raise ValueError('Routing source changed')
        with FusionArchive(design) as archive:native_board=ET.fromstring(archive.board_bytes())
        text,routed=transfer(native_board,board.read_text(encoding='utf-8'),spec['layers'],bool(spec.get('replace_existing')))
        board.write_text(text,encoding='utf-8');routed['design']=dict(path=spec['design'],sha256=spec['sha256'])
        save(output/'routing-return.json',routed)
        routing=dict(source='fusion_return',written=routed['written'],findings=len(routed['findings']))
        refill=['--refill-zones','--save-board']
    _run([env.kicad_cli(),'pcb','drc',*refill,'--schematic-parity','--format','json','--severity-all','--exit-code-violations','-o',output/'drc.json',board],output/'drc.log')
    if refill and pro.read_bytes()!=original_project:pro.write_bytes(original_project)
    report=dict(input_revision=str(revision),board_sha256=sha(board),project_rules_unchanged=sha(pro)==sha((revision/'project')/pro.name),
        added=sorted(additions),removed=sorted(removals),unconnected=boards.unconnected_count(board),routing=routing,fusion='not_verified')
    if not report['project_rules_unchanged']:raise ValueError('Project rules changed')
    from ..fab import gate
    report['drc'] = gate.parse_drc_report(output/'drc.json')
    report['exit_code'] = revision_exit_code(report)
    save(output/'board-revision-report.json',report);return report


def reassign_nets(board_path, replacements, output):
    """Apply an explicitly authorized net reassignment without changing geometry."""
    from .. import env
    from ..emit.linked_import import _run
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Reassignment output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes()
    cfg=dict(board=str(out),version=env.kicad_version(),rename_only=True,net_renames=replacements,result=str(output/'net-reassignment.json'))
    save(output/'worker-input.json',cfg)
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__),'--worker',output/'worker-input.json'],output/'worker.log')
    pro.write_bytes(original);gate.run_drc(out,output/'drc.json',schematic_parity=True)
    return json.loads((output/'net-reassignment.json').read_bytes())


def move_parts(board_path, moves, output):
    """Move declared footprints and their pad-centre track endpoints on a copy."""
    from .. import env
    from ..emit.linked_import import _run
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Movement output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes()
    cfg=dict(board=str(out),version=env.kicad_version(),move_only=True,moves=moves,result=str(output/'movement-report.json'))
    save(output/'worker-input.json',cfg)
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__),'--worker',output/'worker-input.json'],output/'worker.log')
    pro.write_bytes(original);gate.run_drc(out,output/'drc.json',schematic_parity=True)
    return json.loads((output/'movement-report.json').read_bytes())


def cleanup_old_stubs(board_path, baseline_board, output):
    """Remove only baseline copper newly reported dangling after the supply cuts."""
    from ..ir.sexpr import parse,children,value
    from ..autoroute import boards
    from ..fab import gate
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Cleanup output must be new')
    baseline=parse(Path(baseline_board).read_text())
    eligible={str(value(n,'uuid')) for kind in ('segment','via') for n in children(baseline,kind)}
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes();rounds=[]
    before=boards.net_clusters(out)
    for iteration in range(20):
        gate.run_drc(out,output/'drc.json',refill_zones=True,schematic_parity=True)
        report=json.loads((output/'drc.json').read_bytes())
        ids={i['uuid'] for v in report['violations'] if v['type'] in ('track_dangling','via_dangling') for i in v['items']} & eligible
        if not ids:break
        save(output/'stub-ids.json',sorted(ids))
        result=boards._run_worker('clean-dangling',out,out,output/'stub-ids.json');pro.write_bytes(original)
        rounds.append(dict(uuids=sorted(ids),result=result))
    boards._run_worker('verify',out);pro.write_bytes(original)
    change=boards.clusters_differ(before,boards.net_clusters(out))
    if change['opened'] or change['only_before']:raise ValueError('Stub cleanup opened a physical net')
    gate.run_drc(out,output/'drc.json',schematic_parity=True)
    result=dict(rounds=rounds,unconnected=boards.unconnected_count(out),cluster_comparison=change)
    save(output/'cleanup-report.json',result);return result


def present_references(board_path, positions, output):
    """Move only declared reference text, retaining project rules and connectivity."""
    from .. import env
    from ..emit.linked_import import _run
    from ..fab import gate
    from ..autoroute import boards
    from .playground import copy_electronics
    board_path=Path(board_path);output=Path(output)
    if output.exists():raise ValueError('Presentation output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes()
    before=boards.net_clusters(out)
    cfg=dict(board=str(out),version=env.kicad_version(),reference_positions=positions,result=str(output/'references.json'))
    save(output/'worker-input.json',cfg)
    _run([env.kicad_python(),'-I','-X','utf8',Path(__file__),'--worker',output/'worker-input.json'],output/'worker.log')
    pro.write_bytes(original)
    change=boards.clusters_differ(before,boards.net_clusters(out))
    if change['opened'] or change['closed'] or change['only_before'] or change['only_after']:
        raise ValueError('Reference presentation changed connectivity')
    gate.run_drc(out,output/'drc.json',schematic_parity=True)
    return out


def revision_exit_code(report):
    """Board revision checks: findings stay 5, missing verification stays 6.

    Fusion application acceptance is outside this board-edit command's scope;
    the report keeps it separate from native DRC and physical connectivity.
    """
    drc = report.get('drc') or {}
    routing = report.get('routing') or {}
    if (report.get('unconnected', 0) > 0 or routing.get('findings', 0) > 0
            or report.get('project_rules_unchanged') is False or drc.get('ok') is False):
        return 5
    if (report.get('unconnected') != 0 or report.get('project_rules_unchanged') is not True
            or drc.get('ok') is not True or drc.get('counts_reliable') is not True):
        return 6
    return 0


def main():
    if len(sys.argv)==3 and sys.argv[1]=='--worker':worker(sys.argv[2]);return 0
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('root','revision','plan','out'):p.add_argument('--'+key,required=True)
    a=p.parse_args()
    try:report=build(a.root,a.revision,a.plan,a.out)
    except (ValueError,OSError,KeyError,RuntimeError) as error:print(json.dumps({'error':str(error)}));return 2
    print(json.dumps(report));return revision_exit_code(report)


if __name__=='__main__':raise SystemExit(main())
