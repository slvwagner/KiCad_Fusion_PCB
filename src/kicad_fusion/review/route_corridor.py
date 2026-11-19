"""Route an explicit same-layer supply corridor, then judge the complete join.

Waypoints express the intended lane and obstacle detours. Exact clearance checks
accept straight/45-degree legs; a bounded maze fills a blocked leg. Native DRC,
uncapped opens and pad-cluster comparisons judge the whole candidate. This does
not change design rules or silently remove existing copper.
"""
import json
from collections import Counter
from pathlib import Path

from ..ir.sexpr import parse,dumps,children,child,value
from ..autoroute import maze,boards,campaign
from ..fab import gate
from .playground import copy_electronics


def copper_signature(tree, profile):
    """Track/via membership, independent of generated UUIDs and net codes."""
    model=maze.BoardModel(tree,{'Default':profile})
    pt=lambda p:tuple(round(v,6) for v in p)
    return Counter([('track',t.net,t.layer,tuple(sorted((pt(t.a),pt(t.b)))),round(t.width,6)) for t in model.tracks]+
                   [('via',v.net,pt((v.x,v.y)),round(v.radius,6),round(v.drill_r,6)) for v in model.vias])


def project_model(tree, profile, edge_clearance):
    """Include footprint-carried cutouts and the actual project edge constraint."""
    class Model(maze.BoardModel):
        def _outline_margin(self):
            # A small construction margin covers polygonized circular edges.
            return max(super()._outline_margin(),edge_clearance+0.01)
    model=Model(tree,{'Default':profile})
    for fp in children(tree,'footprint'):
        at=child(fp,'at');x,y=map(float,at[1:3]);angle=float(at[3]) if len(at)>3 else 0
        for shape in fp:
            if not isinstance(shape,list) or value(shape,'layer')!='Edge.Cuts':continue
            if shape[0]=='fp_line':
                segments=[(tuple(map(float,child(shape,'start')[1:])),tuple(map(float,child(shape,'end')[1:])))]
            elif shape[0] in ('fp_circle','fp_arc','fp_rect','fp_poly'):
                segments=maze._edge_segments('gr_'+shape[0][3:],shape)
            else:raise ValueError('Unsupported footprint outline primitive')
            model.outline.extend((maze.pad_position(x,y,angle,*a),maze.pad_position(x,y,angle,*b)) for a,b in segments)
    return model


def route(board_path, plan_path, output):
    board_path=Path(board_path);output=Path(output);plan=json.loads(Path(plan_path).read_bytes())
    if output.exists():raise ValueError('Corridor output must be new')
    copy_electronics(board_path.parent,output/'project');out=output/'project'/board_path.name
    rules=campaign.project_rules(out);width=plan['width_mm']
    if width<rules['track_width']:raise ValueError('Corridor width below project rule')
    profile=maze.Profile(track_width=width,clearance=rules['clearance'],hole_clearance=rules['hole_clearance'],
        drill_clearance=rules['hole_to_hole'],via_drill=plan['via_drill_mm'],via_diameter=plan['via_diameter_mm'])
    before=boards.net_clusters(out);count_before=boards.unconnected_count(out)
    gate.run_drc(out,output/'before-drc.json',refill_zones=True)
    baseline=json.loads((output/'before-drc.json').read_bytes())
    tree=parse(out.read_text());net=plan['net'];legs=[]
    for x,y in plan.get('via_positions',[]):
        model=project_model(tree,profile,rules['edge_clearance'])
        if not model.via_clear(net,x,y):raise ValueError('Corridor transition via blocked')
        model.write_route(tree,maze.Route(paths=[],vias=[(x,y)]),net,width)
    sections=plan.get('sections') or [dict(layer=plan['layer'],points=plan['points'])]
    segments=[(section['layer'],a,b) for section in sections for a,b in zip(section['points'],section['points'][1:])]
    for layer,a,b in segments:
        model=project_model(tree,profile,rules['edge_clearance']);clear=lambda x,y:model.segment_clear(net,layer,x,y,width)
        points=maze.octilinear([a,b],clear)
        if all(clear(x,y) for x,y in zip(points,points[1:])):
            candidate=maze.Route(paths=[(layer,points)],vias=[]);diagnostic={'result':'exact_clear'}
        else:
            margin=plan.get('corridor_margin_mm',2)
            window=(min(a[0],b[0])-margin,min(a[1],b[1])-margin,max(a[0],b[0])+margin,max(a[1],b[1])+margin)
            candidate,diagnostic=maze.connect(model,net,[maze.Terminal(*a,layer)],[maze.Terminal(*b,layer)],
                step=0.1,max_seconds=plan.get('leg_seconds',5),layers=[layer],window=window)
            if candidate is None:raise ValueError('Corridor leg refused: '+str((a,b,diagnostic)))
        model.write_route(tree,candidate,net,width);legs.append(dict(layer=layer,start=a,end=b,diagnostic=diagnostic))
    out.write_text(dumps(tree)+'\n',encoding='utf-8')
    expected_copper=copper_signature(tree,profile)
    pro=out.with_suffix('.kicad_pro');original=pro.read_bytes();state=boards._run_worker('verify',out);pro.write_bytes(original)
    if copper_signature(parse(out.read_text()),profile)!=expected_copper:
        raise ValueError('Native refill changed track/via net membership or geometry')
    gate.run_drc(out,output/'drc.json',schematic_parity=True);drc=json.loads((output/'drc.json').read_bytes())
    clusters=boards.clusters_differ(before,boards.net_clusters(out))
    clauses=dict(opens_fell=state['unconnected']<count_before,non_silk_held=campaign.non_silk(drc)<=campaign.non_silk(baseline),
                 no_net_opened=not clusters['opened'] and not clusters['only_before'])
    report=dict(plan=plan,legs=legs,before=count_before,after=state['unconnected'],clauses=clauses,accepted=all(clauses.values()),
                cluster_comparison=clusters,input_sha256=campaign.sha(board_path),output_sha256=campaign.sha(out))
    (output/'corridor-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if not report['accepted']:raise ValueError('Corridor candidate refused by native checks: '+str(clauses))
    return report
