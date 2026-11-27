"""Compile current PCB geometry into a retained native Electronics board container.

Supports rectangular/rounded SMDs, round plated pads, ordinary through vias,
straight/arc tracks, polygon pours and supported vector artwork. The original
native stack/rules are retained; cross-engine fill/rule equivalence is reported
separately, never inferred from a copper or terminal comparison.

Rule areas become native restricts, one shape per rule area and layer and never
more: a copper keepout is written on the copper-restrict layer of its face (41
top, 42 bottom) and a via keepout on the via-restrict layer (43). A copper
restrict already keeps vias out, so it gets no via restrict of its own. The
earlier form wrote one for every copper keepout; each came back as a separate
via keepout, and every conversion round added one per copper keepout (measured:
10 real via keepouts read 20, then 30). A rule area the three restrict layers
cannot state is refused, not approximated, and one they state only as several
shapes is written and reported in the build report's ``limitations``
(``restrict_targets`` says which is which, and what a round trip guarantees).

A copper pour is written as one native pour per copper layer it fills. KiCad
states a zone's layers either as ``(layer "F.Cu")`` or as ``(layers ...)``; both
are read (``zone_layers``). A pour rebuilt by a fresh import carries the second
form, and reading only the first failed on it with ``KeyError: 'None'``. A zone
on several layers has no single native pour, so it is written once per layer and
listed in ``limitations``; an outline with an arc is refused, as for a restrict.
What is and is not carried per pour is ``POUR_SETTINGS`` -- the table a
cross-engine fill comparison has to start from.
"""
from collections import Counter
import copy
import math
from xml.etree.ElementTree import Element as ET_element
from ..ir.sexpr import parse,child,children,value
from ..review.schematic_revision import props
from ..roundtrip.merge import matrix
from .fusion_geometry import element,graphic,number,xy,hidden,font_size,text,text_align,text_ratio

LAYERS={'F.Cu':'1','F.SilkS':'21','B.SilkS':'22','F.Mask':'29','B.Mask':'30',
        'F.Paste':'31','B.Paste':'32','F.Adhes':'35','B.Adhes':'36',
        'F.CrtYd':'39','B.CrtYd':'40','F.Fab':'51','B.Fab':'52',
        'Edge.Cuts':'20','Dwgs.User':'97','Cmts.User':'48'}

#: KiCad layers with no Fusion counterpart that get a named Fusion user layer of their own.
#: ``Margin`` went to EAGLE layer 46 before -- Milling, a layer CAM fabricates -- so a keep-in
#: drawing could be milled; KiCad's own EAGLE importer leaves 46 unmapped, so it never came back
#: as Margin either. Named layers take numbers from the top of the user range down, clear of
#: the ``User_N`` numbers (100 + N).
NAMED_USER_LAYERS = {'Margin': 'Margin'}


#: KiCad's numbered user drawing layers ``User.1`` .. ``User.45`` land on Fusion user layers
#: 100 + N (Fusion keeps 100..255 for user layers), named ``User_N``.
USER_LAYER_BASE = 100
USER_LAYER_MAX = 255


def kicad_value(text):
    """A KiCad value field as Fusion holds it: KiCad writes ``~`` for an empty value on boards."""
    return '' if text in ('~', None) else text


def user_layers(document, tree):
    """Add a Fusion user layer for every KiCad ``User.N`` layer (and every layer in
    ``NAMED_USER_LAYERS``) the board draws on.

    Drawings on these layers (documentation artwork) have no fixed Fusion layer; writing them on
    another layer would mix them with that layer's content, dropping them would lose them. The
    new layer copies its colours from the template's document layer (51) and is named User_N.
    ``User.N`` takes number 100 + N; if the template already uses that number for another layer,
    the next free user number (up to 255) is taken instead, so the artwork never lands on a layer
    that means something else. A layer already named ``User_N`` is reused."""
    used = set()
    def walk(node):
        if isinstance(node, list):
            if node and node[0] == 'layer' and len(node) > 1 and (
                    (str(node[1]).startswith('User.') and str(node[1])[5:].isdigit()) or str(node[1]) in NAMED_USER_LAYERS):
                used.add(str(node[1]))
            for n in node[1:]:
                walk(n)
    walk(tree)
    table = document.find('drawing/layers')
    if not used or table is None:
        return {}
    style = next((l for l in table.findall('layer') if l.get('number') == '51'), None)
    have = {l.get('number'): l.get('name') for l in table.findall('layer')}
    mapping = {}
    numbered = sorted((n for n in used if n.startswith('User.')), key=lambda n: int(n[5:]))
    for name in numbered + sorted(used - set(numbered)):
        named = name in NAMED_USER_LAYERS
        label = NAMED_USER_LAYERS[name] if named else 'User_' + name[5:]
        number = next((n for n, l in have.items() if l == label), None)
        if number is None:
            if named:
                order = range(USER_LAYER_MAX, USER_LAYER_BASE - 1, -1)
            else:
                order = [USER_LAYER_BASE + int(name[5:]), *range(USER_LAYER_BASE, USER_LAYER_MAX + 1)]
            number = next((str(n) for n in order
                           if USER_LAYER_BASE <= n <= USER_LAYER_MAX and str(n) not in have), None)
            if number is None:
                raise ValueError('No free Fusion user layer for KiCad layer ' + name)
            attrs = dict(style.attrib) if style is not None else {}
            attrs.update(number=number, name=label, visible='yes', active='yes')
            table.append(ET_element('layer', attrs)); have[number] = label
        mapping[name] = number
    return mapping


def copper_layers(template, tree):
    stack=template.findall('drawing/board/designrules/layerstackup/layerdef')
    native=[n.get('layer') for n in stack if n.get('type') in ('Signal','Plane')]
    current=[str(n[1]) for n in child(tree,'layers')[1:] if isinstance(n,list) and str(n[1]).endswith('.Cu')]
    if len(native)!=len(current):raise ValueError('Native and KiCad copper stack coverage differs')
    return dict(zip(current,native))


# One row per pour setting: (KiCad setting, native setting, how this module carries it).
# ``written`` rows are attributes of the native pour (or pad); ``retained`` rows are
# native design rules kept from the template, so the KiCad value is NOT carried;
# ``not written`` rows have no counterpart in the output at all. Read from the code
# below, not verified in the native application.
POUR_SETTINGS=(
    ('zone net','signal holding the pour','written'),
    ('zone layer(s)','polygonpour layer, one pour per layer','written'),
    ('zone outline (straight vertices)','polygonoutlineobjects vertices','written'),
    ('connect_pads clearance','polygonpour isolate','written'),
    ('min_thickness','polygonpour width','written'),
    ('fill thermal_bridge_width','polygonpour thermalwidth','written'),
    ('priority (higher fills first)','polygonpour rank = 6 - priority (1 fills first)','written'),
    ('fill island_removal_mode 0 / 1','polygonpour orphans no / yes','written'),
    ('fill island_removal_mode 2 (area limit)','none','refused'),
    ('pad zone_connect 2 (solid)','pad or smd thermals no','written'),
    ('pad zone_connect other or absent','pad or smd thermals yes','written'),
    ('fill thermal_gap','design rule slThermalIsolate','retained'),
    ('board copper-to-edge clearance','design rule mdCopperDimension','retained'),
    ('net class clearance','design rules mdWireWire, mdWirePad, mdPadPad and the like','retained'),
    ('board outline line width','layer 20 wire or circle width','written'),
    ('zone connect_pads mode (solid, none, through-hole only)','polygonpour thermals','not written'),
    ('fill mode hatch and its width, gap, orientation','polygonpour pour, hatchspacing','not written'),
    ('fill smoothing and radius','none','not written'),
    ('pad thermal spoke angle, width or gap override','none','not written'),
    ('zone outline arc','none','refused'),
)


def zone_layers(zone,copper):
    """The layer names a zone or rule area is on, compressed scopes expanded.

    KiCad writes ``(layer "F.Cu")`` for one layer and ``(layers "F.Cu" "B.Cu")``
    for several -- and ``(layers "F.Cu")`` for one as well, which is the form a
    rebuilt pour carries. ``copper`` is the board's own copper layer names, top to
    bottom; ``*.Cu`` and ``F&B.Cu`` are expanded against it, never against an
    assumed stack. Each layer once, in the order written.
    """
    if child(zone,'layer') is not None:names=[str(value(zone,'layer'))]
    elif child(zone,'layers') is not None:names=list(map(str,child(zone,'layers')[1:]))
    else:names=[]
    found=[]
    for name in names:
        found.extend(copper if name=='*.Cu' else ('F.Cu','B.Cu') if name=='F&B.Cu' else (name,))
    if not found:raise ValueError('Zone states no layer')
    return list(dict.fromkeys(found))


def restrict_targets(zone,copper):
    """The native restrict layers that state one KiCad rule area.

    ``copper`` is the board's own copper layer names, top to bottom; a compressed
    scope (``*.Cu``, ``F&B.Cu``) is expanded against it, never against an assumed
    stack. Returns the layers to draw the outline on: ``41``/``42`` for a copper
    keepout, ``43`` for a via keepout, nothing for a rule area that forbids
    neither.

    The legacy restrict layers are used, not the native ``restrictlayers``
    spelling: the native reader demonstrably accepts 41/42/43 and rewrites them
    itself, while nothing here has shown it reading a hand-written attribute.

    What a round trip (this export, then the import) guarantees, exactly. A
    restrict is an outline on a layer and nothing else, so three classes exist:

    *Returned as the same rule area* -- same outline, layers and five rules: an
    unnamed rule area with one straight-edged outline that is a copper keepout on
    one face, or a via keepout on every copper layer.

    *Returned as the same constraints in more rule areas* -- written, and listed
    in the build report (``restrict``): a copper keepout on both faces comes back
    as one rule area per face, and a rule area with several outlines as one per
    outline. Only the first trip splits; from there on each part is of the first
    class. A rule area that forbids nothing has no restrict to be written as and
    does not come back; that is listed too.

    *Refused*, because the constraint or its identity would change with nothing
    left to show it:

    - a copper keepout that forbids only some of tracks, pads and pours, or one
      on an inner layer -- a copper restrict is all three, on a face;
    - a copper keepout that allows vias -- a copper restrict keeps them out;
    - a via keepout on fewer than all copper layers -- a via restrict binds all;
    - a placement keepout -- it has no restrict layer at all;
    - a named rule area -- a restrict has no name, and a rule that addresses the
      area by name would stop matching without a word;
    - an outline with an arc in it (``restrict``) -- only its straight vertices
      would be written, which is a different outline.
    """
    keepout=child(zone,'keepout')
    faces=set(zone_layers(zone,copper))
    denied={k:value(keepout,k)=='not_allowed' for k in ('tracks','vias','pads','copperpour','footprints')}
    forbidden=[denied[k] for k in ('tracks','pads','copperpour')]
    if any(forbidden) and not all(forbidden):raise ValueError('Native restrict cannot represent partial copper restrictions')
    if denied['footprints']:raise ValueError('Placement keepout needs separate native mapping')
    if str(value(zone,'name','') or ''):raise ValueError('Native restrict carries no name; a named rule area has no native mapping')
    if all(forbidden):
        if any(f not in ('F.Cu','B.Cu') for f in faces):raise ValueError('Inner-layer copper restrict unsupported')
        if not denied['vias']:raise ValueError('Native copper restrict keeps vias out; a copper keepout that allows vias has no native mapping')
        return sorted('41' if f=='F.Cu' else '42' for f in faces)
    if denied['vias']:
        if faces!=set(copper):raise ValueError('Native via restrict binds every copper layer; a via keepout on fewer layers has no native mapping')
        return ['43']
    return []


def restrict(plain,zone,copper,to_native,notes):
    """Draw one rule area as native restrict polygons; outlines are board coordinates.

    A refusal names the rule area -- its uuid and its bounding box in the board's
    own millimetres -- so it can be found and decided on; the reason alone names
    nothing on a board with thirty of them. What is written as more than one
    shape, or not written at all, goes to ``notes`` (the build report's
    ``limitations``) for the same reason: see ``restrict_targets``.
    """
    polygons=children(zone,'polygon');zone_uuid=str(value(zone,'uuid','') or '')
    try:
        targets=restrict_targets(zone,copper)
        for polygon in polygons:
            if any(isinstance(p,list) and p[0]!='xy' for p in child(polygon,'pts')[1:]):
                raise ValueError('Native restrict outline is written from straight vertices; a rule area outline with an arc has no verified native mapping')
    except ValueError as error:
        points=[tuple(map(float,p[1:3])) for polygon in polygons for p in children(child(polygon,'pts'),'xy')]
        box=[round(pick(axis),4) for pick,axis in ((min,[x for x,_ in points]),(min,[y for _,y in points]),(max,[x for x,_ in points]),(max,[y for _,y in points]))] if points else None
        raise ValueError('%s (rule area %s, box_mm %s)'%(error,zone_uuid or 'without uuid',box)) from None
    for polygon in polygons:
        for target in targets:
            out=element(plain,'polygon',width='0',layer=target)
            for p in children(child(polygon,'pts'),'xy'):
                x,y=to_native(tuple(map(float,p[1:3])));element(out,'vertex',x=number(x),y=number(y))
    written=len(targets)*len(polygons)
    if not targets:
        notes.append(dict(kind='rule_area_not_emitted',zone_uuid=zone_uuid,status='not_verified',reason='Rule area forbids neither copper nor vias; it has no native restrict and is retained in source only.'))
    elif written>1:
        notes.append(dict(kind='rule_area_written_as_several_restricts',zone_uuid=zone_uuid,restricts=written,status='not_verified',reason='One rule area on %d restrict layer(s) with %d outline(s) is written as %d native restricts; an import returns %d rule areas with the same constraints, not the one.'%(len(targets),len(polygons),written,written)))


def frame(template,tree):
    native=template.findall('drawing/board/plain/wire[@layer="20"]')
    actual=[n for kind in ('gr_line','gr_arc') for n in children(tree,kind) if value(n,'layer')=='Edge.Cuts']
    if not native or len(native)!=len(actual):raise ValueError('Outline change requires a native boardshape mapping')
    dx=min(xy(n,'start')[0] for n in actual)-min(float(n.get('x1')) for n in native)
    dy=min(xy(n,'start')[1] for n in actual)+max(float(n.get('y1')) for n in native)
    def key(a,b):return tuple(sorted(tuple(round(v,5) for v in p) for p in (a,b)))
    left=Counter(key((float(n.get('x1')),float(n.get('y1'))),(float(n.get('x2')),float(n.get('y2')))) for n in native)
    right=Counter(key((xy(n,'start')[0]-dx,dy-xy(n,'start')[1]),(xy(n,'end')[0]-dx,dy-xy(n,'end')[1])) for n in actual)
    if left!=right:raise ValueError('Outline geometry changed; native boardshape regeneration required')
    return dx,dy


def arc_sweep(a,m,b):
    """Centre, radius, start angle and signed sweep (radians) of the arc start a, through m, to b."""
    c=circle_centre(a,m,b);r=math.dist(c,a)
    t0=math.atan2(a[1]-c[1],a[0]-c[0]);tm=math.atan2(m[1]-c[1],m[0]-c[0]);t1=math.atan2(b[1]-c[1],b[0]-c[0])
    sweep=(t1-t0)%(2*math.pi)
    if (tm-t0)%(2*math.pi)>sweep:sweep-=2*math.pi
    return c,r,t0,sweep


def via_extent(template):
    """A through via's extent on the template's own stack (``eagle_compat.through_extent``);
    a template without a readable ``layerSetup`` is refused, never given a guessed extent."""
    from ..ir.eagle_compat import through_extent
    extent=through_extent(template)
    if extent is None:raise ValueError('The template has no layerSetup; the via extent cannot be stated')
    return extent


def circle_centre(a,m,b):
    """Centre of the circle through three points."""
    ax,ay=a;bx,by=m;cx,cy=b;d=2*(ax*(by-cy)+bx*(cy-ay)+cx*(ay-by))
    if abs(d)<1e-12:raise ValueError('Arc points are collinear')
    ux=((ax*ax+ay*ay)*(by-cy)+(bx*bx+by*by)*(cy-ay)+(cx*cx+cy*cy)*(ay-by))/d
    uy=((ax*ax+ay*ay)*(cx-bx)+(bx*bx+by*by)*(ax-cx)+(cx*cx+cy*cy)*(bx-ax))/d
    return ux,uy


def new_board_template(template,tree,circle_segments=88):
    """A template for a board the template document was not drawn for.

    ``build`` compiles a board into the document it came from: ``frame`` insists
    the outline equals the template's, because the native document caches the
    outline as ``boardshape`` and a kept cache for a moved outline would be
    wrong without a word. A new board has no such document. This derives one:
    the stack, rules, layers and settings stay the template's own, and
    everything that describes the other board goes -- its elements, libraries,
    signals and approved errors, the outline, the outline's link to a 3D sketch
    (``sketches``) and the cached ``boardshape``, which is written again from
    the new outline in the form read from saved documents (a closed boundary,
    counter-clockwise, and one closed ring per cut-out, a circle as
    ``circle_segments`` straight pieces).

    Supported outline: rings of ``gr_line`` and ``gr_arc`` (an arc becomes a wire with a
    ``curve`` sweep, and straight pieces of at most 5 degrees in ``boardshape``) and circular
    ``gr_circle`` cut-outs at board level. Anything else on ``Edge.Cuts`` is refused.

    Not verified in the native application: that it accepts a written
    ``boardshape`` or recomputes it, and what it does with the 3D document and
    the schematic of the archive, which still describe the other board.
    """
    result=copy.deepcopy(template);board=result.find('drawing/board')
    if board is None:raise ValueError('Template holds no board document')
    edge=[n for n in tree[1:] if isinstance(n,list) and str(n[0]).startswith('gr_') and value(n,'layer')=='Edge.Cuts']
    lines=[n for n in edge if n[0] in ('gr_line','gr_arc')];circles=[n for n in edge if n[0]=='gr_circle']
    if len(lines)+len(circles)!=len(edge):raise ValueError('New-board outline supports lines, arcs and circular cut-outs only')
    for fp in children(tree,'footprint'):
        if any(isinstance(n,list) and str(n[0]).startswith('fp_') and value(n,'layer')=='Edge.Cuts' for n in fp[1:]):
            raise ValueError('New-board outline supports board-level outline graphics only')
    key=lambda p:(round(p[0],6),round(p[1],6))
    def points(n,forward=True):
        # the segment's points after its start, an arc as straight pieces of at most 5 degrees
        a,b=xy(n,'start'),xy(n,'end')
        if not forward:a,b=b,a
        if n[0]!='gr_arc':return [b]
        c,r,t0,sweep=arc_sweep(a,xy(n,'mid'),b)
        steps=max(1,int(math.ceil(abs(math.degrees(sweep))/5)))
        return [(c[0]+r*math.cos(t0+sweep*i/steps),c[1]+r*math.sin(t0+sweep*i/steps)) for i in range(1,steps)]+[b]
    pending=list(lines);rings=[]
    while pending:
        n=pending.pop(0);start=xy(n,'start');ring=[start]+points(n)
        while key(ring[-1])!=key(start):
            step=next((i for i,m in enumerate(pending) if key(xy(m,'start'))==key(ring[-1]) or key(xy(m,'end'))==key(ring[-1])),None)
            if step is None:raise ValueError('Board outline is not closed')
            m=pending.pop(step);ring+=points(m,key(xy(m,'start'))==key(ring[-1]))
        rings.append(ring[:-1])
    if not rings:raise ValueError('Board has no outline')
    area=lambda r:sum(x1*y2-x2*y1 for (x1,y1),(x2,y2) in zip(r,r[1:]+r[:1]))/2
    rings.sort(key=lambda r:-abs(area(r)));outer=rings[0]
    x0=min(x for x,_ in outer);y1=max(y for _,y in outer)
    to_native=lambda p:(p[0]-x0,y1-p[1])
    for tag in ('plain','libraries','elements','signals','errors'):
        node=board.find(tag)
        if node is not None:node.clear()
    plain=board.find('plain')
    if plain is None:raise ValueError('Template board has no plain section')
    for n in lines:
        a,b=to_native(xy(n,'start')),to_native(xy(n,'end'))
        attrs=dict(x1=number(a[0]),y1=number(a[1]),x2=number(b[0]),y2=number(b[1]),width=number(float(value(child(n,'stroke'),'width',0)) if child(n,'stroke') else 0),layer='20')
        if n[0]=='gr_arc':
            # Fusion's arc: a wire whose ``curve`` is the signed sweep, counter-clockwise positive
            # in its y-up frame (the y flip of to_native reverses KiCad's sense)
            sweep=arc_sweep(a,to_native(xy(n,'mid')),b)[3]
            attrs['curve']=number(math.degrees(sweep))
        element(plain,'wire',**attrs)
    removed=[]
    for node in board.findall('sketches'):board.remove(node);removed.append('sketches')
    # The cache keeps its place in the document: after the colours, before the errors.
    place=len(board)
    for node in board.findall('boardshape'):
        place=list(board).index(node);board.remove(node);removed.append('boardshape')
    shape=ET_element('boardshape')
    def ccw(ring):
        ring=[to_native(p) for p in ring]
        return ring if area(ring)>0 else ring[::-1]
    def write(parent,tag,ring):
        node=element(parent,tag)
        for x,y in ring+ring[:1]:element(node,'vertex',x=number(x),y=number(y))
    write(shape,'polygonoutlinesegments',ccw(outer))
    holes=element(shape,'polygonholelist')
    for ring in rings[1:]:write(holes,'polygonholesegments',ccw(ring))
    for n in circles:
        cx,cy=to_native(xy(n,'center'));r=math.dist(xy(n,'center'),xy(n,'end'))
        write(holes,'polygonholesegments',[(cx+r*math.cos(2*math.pi*i/circle_segments),cy+r*math.sin(2*math.pi*i/circle_segments)) for i in range(circle_segments)])
    board.insert(place,shape)
    return result,dict(origin_mm=[x0,y1],outline_rings=len(rings),circular_cutouts=len(circles),removed=sorted(set(removed)),
        boardshape='written from the new outline; not verified in the native application',
        retained=['layers','designrules','settings','grid','classes','autorouter','mfgpreviewcolors'])


def aperture(parent,at,size,radius,angle,layer):
    x,y=at;w,h=size;r=max(0,min(radius,w/2,h/2));a=math.radians(angle);c,s=math.cos(a),math.sin(a)
    poly=element(parent,'polygon',width='0',layer=layer)
    pts=[(-w/2+r,-h/2),(w/2-r,-h/2),(w/2,-h/2+r),(w/2,h/2-r),(w/2-r,h/2),(-w/2+r,h/2),(-w/2,h/2-r),(-w/2,-h/2+r)] if r else [(-w/2,-h/2),(w/2,-h/2),(w/2,h/2),(-w/2,h/2)]
    for i,(u,v) in enumerate(pts):
        attrs={'curve':'90'} if r and i%2 else {}
        element(poly,'vertex',x=number(x+c*u-s*v),y=number(y+s*u+c*v),**attrs)


def build(template, board_path, net_names, project_settings):
    tree=parse(board_path.read_text(encoding='utf-8-sig'));result=copy.deepcopy(template)
    board=result.find('drawing/board');layers=dict(LAYERS,**copper_layers(template,tree));dx,dy=frame(template,tree)
    layers.update(user_layers(result,tree))
    to_native=lambda p:(p[0]-dx,dy-p[1])
    stack=[str(n[1]) for n in child(tree,'layers')[1:] if isinstance(n,list) and str(n[1]).endswith('.Cu')]
    source_rules=copy.deepcopy(board.find('designrules'))
    for tag in ('plain','libraries','elements','signals'):
        old=board.find(tag)
        if old is None:element(board,tag)
        else:old.clear()
    if board.find('errors') is not None:board.find('errors').clear()
    lib=element(board.find('libraries'),'library',name='CurrentDesign');pkgs=element(lib,'packages')
    packages={};signals={};aliases=[];model_refs=[];notes=[];expected=[];hole_circles=[];paste_only=[]
    def signal(name):
        if name not in signals:signals[name]=element(board.find('signals'),'signal',name=name,**{'class':'0'})
        return signals[name]
    settings=project_settings.get('board',{}).get('design_settings',{})
    for fp in children(tree,'footprint'):
        ref=props(fp).get('Reference')
        if not ref or ref in packages:raise ValueError('Missing or duplicate footprint reference')
        bottom=value(fp,'layer')=='B.Cu';at=child(fp,'at');ox,oy=map(float,at[1:3]);angle=float(at[3]) if len(at)>3 else 0
        rot=('MR'+number((180-angle)%360)) if bottom else 'R'+number(angle%360)
        m=matrix(rot);origin=to_native((ox,oy));c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
        world=lambda p:(ox+c*p[0]+s*p[1],oy-s*p[0]+c*p[1])
        def local(p):
            x,y=to_native(world(p));x-=origin[0];y-=origin[1]
            return m[0][0]*x+m[1][0]*y,m[0][1]*x+m[1][1]*y
        def layer(name):
            if bottom and name.startswith(('F.','B.')):name=('B.' if name.startswith('F.') else 'F.')+name[2:]
            if name not in layers:raise ValueError('Unmapped footprint layer: '+name)
            return layers[name]
        package=element(pkgs,'package',name=ref);packages[ref]=package
        e=element(board.find('elements'),'element',name=ref,library='CurrentDesign',package=ref,value=kicad_value(props(fp).get('Value','')),x=number(origin[0]),y=number(origin[1]),rot=rot,smashed='yes')
        # A placement fixed in KiCad (mechanical constraint) stays fixed in Fusion: KiCad writes
        # ``(locked yes)`` (older files: a bare ``locked`` token), Fusion ``locked="yes"``.
        if 'locked' in fp[1:] or str(value(fp,'locked','no'))=='yes':e.set('locked','yes')
        used=set()
        for ordinal,pad in enumerate(children(fp,'pad')):
            name=str(pad[1])
            if not name:name='MECHANICAL_'+str(ordinal)
            if name in used:name=name+'_'+str(ordinal)
            if name!=str(pad[1]):aliases.append(dict(reference=ref,native_pad=name,kicad_pad=str(pad[1]),uuid=str(value(pad,'uuid'))))
            used.add(name)
            atp=child(pad,'at');pos=local(tuple(map(float,atp[1:3])));w,h=map(float,child(pad,'size')[1:3]);a=float(atp[3]) if len(atp)>3 else 0
            v=(math.cos(math.radians(a)),math.sin(math.radians(a)))
            pa=math.degrees(math.atan2(m[0][1]*v[0]+m[1][1]*v[1],m[0][0]*v[0]+m[1][0]*v[1]))
            ls=list(map(str,child(pad,'layers')[1:]));attrs=dict(name=name,x=number(pos[0]),y=number(pos[1]),rot='R'+number(pa%360),stop='no',thermals='no' if str(value(pad,'zone_connect'))=='2' else 'yes')
            if ls and all(n.endswith('.Paste') for n in ls) and not str(pad[1]) and child(pad,'net') is None:
                for face in ls:aperture(package,pos,(w,h),0,pa,layer(face))
                paste_only.append(dict(reference=ref,pad_uuid=str(value(pad,'uuid')),position=list(pos),size=[w,h]))
                aliases.pop()
                continue
            radius=0
            if pad[2]=='smd' and pad[3] in ('rect','roundrect'):
                radius=min(w,h)*float(value(pad,'roundrect_rratio',0))
                copper=[n for n in ls if n.endswith('.Cu')]
                if len(copper)!=1:raise ValueError('SMD pad requires one copper layer')
                element(package,'smd',**attrs,dx=number(w),dy=number(h),layer=layer(copper[0]),roundness=number(200*radius/min(w,h)),cream='no')
            elif pad[2]=='thru_hole' and pad[3]=='circle' and abs(w-h)<1e-8:
                drill=child(pad,'drill')
                if len(drill)!=2:raise ValueError('Slotted plated pad mapping unsupported')
                element(package,'pad',**attrs,drill=number(drill[1]),diameter=number(w),shape='round');radius=w/2
            else:raise ValueError('Unsupported native pad shape/type: '+ref+'.'+name)
            for family,margin_key,default_key in (('Mask','solder_mask_margin','solder_mask_clearance'),('Paste','solder_paste_margin','solder_paste_clearance')):
                margin=float(value(pad,margin_key,value(fp,margin_key,settings.get(default_key,0))))
                for face in ('F.','B.'):
                    if face+family in ls or '*.'+family in ls:
                        aperture(package,pos,(w+2*margin,h+2*margin),radius+margin if radius else 0,pa,layer(face+family))
            n=child(pad,'net');kn=str(n[-1]) if n else ''
            if kn and not kn.startswith('unconnected-('):
                if kn not in net_names:raise ValueError('PCB pad has no schematic net: '+ref+'.'+name)
                element(signal(net_names[kn]),'contactref',element=ref,pad=name)
            expected.append(dict(reference=ref,kicad_pad=str(pad[1]),native_pad=name,xy=world(tuple(map(float,atp[1:3]))),angle=a,size=[w,h],net=net_names.get(kn)))
        for item in fp[1:]:
            if not isinstance(item,list):continue
            if item[0]=='property' and item[1] in ('Reference','Value'):
                if hidden(item):continue
                position=to_native(world(xy(item,'at')));field_at=child(item,'at');field_angle=float(field_at[3]) if len(field_at)>3 else 0
                effects=child(item,'effects');just=child(effects,'justify') if effects else None
                mirrored=just is not None and 'mirror' in just
                element(e,'attribute',name='NAME' if item[1]=='Reference' else 'VALUE',x=number(position[0]),y=number(position[1]),size=number(font_size(item)),layer=layers[str(value(item,'layer'))],rot=('MR' if mirrored else 'R')+number(field_angle%360),align=text_align(item),
                        **({'ratio':str(text_ratio(item))} if text_ratio(item) is not None else {}))
            elif item[0]=='fp_text':
                if hidden(item):continue
                at_text=child(item,'at');position=to_native(world(tuple(map(float,at_text[1:3]))))
                content=str(item[2]).replace('${REFERENCE}',ref).replace('${VALUE}',props(fp).get('Value',''))
                effects=child(item,'effects');just=child(effects,'justify') if effects else None
                text(board.find('plain'),content,position,font_size(item),layers[str(value(item,'layer'))],float(at_text[3]) if len(at_text)>3 else 0,
                     align=text_align(item),mirror=just is not None and 'mirror' in just,ratio=text_ratio(item))
            elif str(item[0]).startswith('fp_'):
                graphic(package,item,local,layer(str(value(item,'layer'))))
                if item[0]=='fp_circle' and value(item,'layer')=='Edge.Cuts':
                    center=to_native(world(xy(item,'center')));hole_circles.append((*center,math.dist(xy(item,'center'),xy(item,'end'))))
            elif item[0]=='model':model_refs.append(ref)
            elif item[0]=='zone':
                if child(item,'keepout') is None:raise ValueError('Footprint copper zone requires separate mapping')
                # A footprint's rule area is written at board level: its outline is
                # in board coordinates already, on the layers it actually binds.
                restrict(board.find('plain'),item,stack,to_native,notes)
    # Native boardshape is a cached outline: preserve only with independently
    # matched outer contour and circular cutout centres/radii.
    native_holes=[]
    for e in template.findall('drawing/board/elements/element'):
        lib=next(l for l in template.findall('drawing/board/libraries/library') if l.get('name')==e.get('library'))
        pkg=lib.find("packages/package[@name='%s']"%e.get('package'));mat=matrix(e.get('rot','R0'))
        for circ in pkg.findall("circle[@layer='20']"):
            x,y=float(circ.get('x')),float(circ.get('y'))
            native_holes.append((float(e.get('x'))+mat[0][0]*x+mat[0][1]*y,float(e.get('y'))+mat[1][0]*x+mat[1][1]*y,float(circ.get('radius'))))
    if Counter(tuple(round(v,5) for v in p) for p in native_holes)!=Counter(tuple(round(v,5) for v in p) for p in hole_circles):raise ValueError('Board cutouts changed; native boardshape regeneration required')
    for item in tree[1:]:
        if not isinstance(item,list):continue
        if str(item[0]).startswith('gr_'):graphic(board.find('plain'),item,to_native,layers[str(value(item,'layer'))])
        elif item[0] in ('segment','arc'):
            name=net_names[str(child(item,'net')[-1])];graphic(signal(name),item if item[0]=='arc' else ['gr_line',*item[1:]],to_native,layers[str(value(item,'layer'))])
        elif item[0]=='via':
            if list(map(str,child(item,'layers')[1:]))!=['F.Cu','B.Cu'] or 'blind' in item or 'micro' in item:raise ValueError('Unsupported via extent')
            x,y=to_native(xy(item,'at'));n=net_names[str(child(item,'net')[-1])]
            element(signal(n),'via',x=number(x),y=number(y),drill=number(value(item,'drill')),diameter=number(value(item,'size')),extent=via_extent(template),shape='round')
        elif item[0]=='zone':
            if child(item,'keepout') is not None:
                restrict(board.find('plain'),item,stack,to_native,notes)
                continue
            polys=children(item,'polygon')
            if len(polys)!=1:raise ValueError('Zone with holes/disjoint outlines unsupported')
            n=net_names[str(child(item,'net')[-1])];fill=child(item,'fill');connect=child(item,'connect_pads')
            islands=int(value(fill,'island_removal_mode',0));priority=int(value(item,'priority',0))
            if islands not in (0,1):raise ValueError('Area-threshold island removal needs native mapping')
            if priority not in range(6):raise ValueError('Native pour rank has only six levels')
            zone_uuid=str(value(item,'uuid','') or '')
            if any(isinstance(p,list) and p[0]!='xy' for p in child(polys[0],'pts')[1:]):
                raise ValueError('Native pour outline is written from straight vertices; a zone outline with an arc has no verified native mapping (zone %s)'%(zone_uuid or 'without uuid'))
            on=zone_layers(item,stack)
            unmapped=[name for name in on if name not in stack]
            if unmapped:raise ValueError('Copper pour on a layer outside the copper stack: %s (zone %s)'%(', '.join(unmapped),zone_uuid or 'without uuid'))
            for name in on:
                pour=element(signal(n),'polygonpour',layer=layers[name],width=number(value(item,'min_thickness')),thermalwidth=number(value(fill,'thermal_bridge_width')),isolate=number(value(connect,'clearance',0)),rank=str(6-priority),orphans='yes' if islands==1 else 'no')
                outline=element(pour,'polygonoutlineobjects')
                for p in children(child(polys[0],'pts'),'xy'):
                    x,y=to_native(tuple(map(float,p[1:3])));element(outline,'vertex',x=number(x),y=number(y))
            if len(on)>1:
                notes.append(dict(kind='pour_written_as_several_pours',zone_uuid=zone_uuid,pours=len(on),status='not_verified',reason='One zone on %d copper layers is written as %d native pours with the same outline and settings; an import returns %d zones, not the one.'%(len(on),len(on),len(on))))
            notes.append(dict(kind='native_thermal_gap_mapping',zone_uuid=str(value(item,'uuid')),kicad_gap_mm=float(value(fill,'thermal_gap')),status='not_verified',reason='Native global thermal rules retained; per-zone KiCad gap has no verified native mapping.'))
        elif item[0]=='dimension':notes.append(dict(kind='dimension_annotation',status='not_verified',reason='KiCad dimension annotation retained in source, not emitted in native board.'))
    if __import__('xml.etree.ElementTree',fromlist=['']).tostring(board.find('designrules'))!=__import__('xml.etree.ElementTree',fromlist=['']).tostring(source_rules):raise ValueError('Native rules changed')
    return result,packages,dict(frame_mm=[dx,dy],layers=layers,pads=expected,mechanical_pad_aliases=aliases,paste_only_apertures=paste_only,model_references=sorted(set(model_refs)),limitations=notes,source_stack_and_rules_preserved=True,outline_and_cutouts_preserved=True)
