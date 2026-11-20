"""Keep the prior board frame and rebind only geometrically matching exclusions.

Saved exclusion records are never edited. Native imports assign fresh UUIDs;
matching old object identities are restored only at equal geometry and scope.
Unresolved excluded objects remain explicitly unverified, not silently waived.
"""
from collections import defaultdict
import json
from ..ir.sexpr import child,children,value,Q
from .fusion_board import frame


def props(node):return {str(p[1]):str(p[2]) for p in children(node,'property')}


def reconcile(tree,previous,native,settings):
    oldframe=frame(native,previous);newframe=frame(native,tree)
    dx,dy=(oldframe[i]-newframe[i] for i in (0,1))
    def shift(node):
        if node[0] in ('xy','start','end','mid','center','at') and len(node)>2:
            node[1]=str(round(float(node[1])+dx,6));node[2]=str(round(float(node[2])+dy,6))
        else:
            for n in node:
                if isinstance(n,list):shift(n)
    for n in tree[1:]:
        if not isinstance(n,list):continue
        if n[0]=='footprint':
            shift(child(n,'at'))
            for z in children(n,'zone'):shift(z)
        elif n[0] in ('segment','arc','via','zone','gr_line','gr_arc','gr_circle','gr_rect','gr_poly','gr_text','gr_text_box','dimension'):
            shift(n)
    exclusions=settings.get('board',{}).get('design_settings',{}).get('drc_exclusions',[])
    wanted={uid for row in exclusions for uid in (row[0] if isinstance(row,list) else row).split('|')[3:5] if uid}
    def numeric(node):
        if isinstance(node,list):return [numeric(x) for x in node]
        try:return round(float(node),5)
        except (ValueError,TypeError):return str(node)
    def key(n,scope):
        tag=n[0];layer=str(value(n,'layer',''));points=[]
        for k in ('at','start','mid','end','center','size','drill'):
            if child(n,k) is not None:points.append(numeric(child(n,k)))
        if tag in ('fp_line','gr_line'):
            points=sorted(points,key=str)
        if tag=='pad':
            ls=sorted(str(x) for x in child(n,'layers')[1:] if '.Cu' in str(x))
            return [scope,tag,str(n[2]),str(n[3]),ls,points,float(value(n,'roundrect_rratio',0))]
        if tag=='zone':
            ls=sorted(str(x) for x in child(n,'layers')[1:]) if child(n,'layers') else [layer]
            return [scope,tag,ls,numeric(children(n,'polygon')),child(n,'keepout') is not None]
        if tag in ('fp_line','fp_circle','fp_arc','gr_line','gr_circle','gr_arc'):
            return [scope,tag,layer,points,numeric(child(n,'stroke') or [])]
        return None
    def objects(t):
        result={}
        for n in t[1:]:
            if not isinstance(n,list):continue
            if n[0]=='footprint':
                scope=props(n)['Reference']
                for obj in n[1:]:
                    if isinstance(obj,list) and value(obj,'uuid'):result[str(value(obj,'uuid'))]=(obj,key(obj,scope))
            elif value(n,'uuid'):result[str(value(n,'uuid'))]=(n,key(n,''))
        return result
    old=objects(previous);new=objects(tree);index=defaultdict(list)
    for uid,(node,k) in new.items():
        if k is not None:index[json.dumps(k,sort_keys=True)].append((uid,node))
    restored=[];unresolved=[]
    # Keep outline UUIDs as well: downstream frame/selection evidence is bound
    # to these objects rather than to filename or timestamp guesses.
    outline={uid for uid,(node,k) in old.items() if value(node,'layer')=='Edge.Cuts'}
    for uid in sorted(wanted|outline):
        node,k=old.get(uid,(None,None));candidates=index.get(json.dumps(k,sort_keys=True),[]) if k is not None else []
        if len(candidates)!=1:
            if uid in wanted:unresolved.append(uid)
            continue
        fresh,target=candidates[0];child(target,'uuid')[1]=Q(uid);restored.append(dict(previous_uuid=uid,import_uuid=fresh))
    return dict(frame_translation_mm=[dx,dy],saved_exclusions=len(exclusions),restored_objects=restored,
                unresolved_excluded_objects=unresolved,exclusion_records_unchanged=True,
                exclusion_applicability='not_verified' if unresolved else 'geometry_matched')
