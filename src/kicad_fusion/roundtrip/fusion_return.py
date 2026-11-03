"""Scoped Fusion return comparison, adopted from the reference workflow.

Circuit, library, rules and printed graphics must remain unchanged. Supported
routing and placement differences are fully inventoried; connectivity is not
inferred from geometric counts. See vendor/PROVENANCE.md for source identity.
"""
import copy, collections, math
from .policy import native_canonical as canonical
from .readback import encoded
GEOMETRY={'wire','via','polygon','polygonpour'}

def inspect(before,after):
    if canonical(before['sch'])!=canonical(after['sch']):raise ValueError('Schematic changed; reconcile circuit changes before routing intake')
    a=before['brd'].find('drawing/board');b=after['brd'].find('drawing/board')
    visibility=[]
    old_layers={n.get('number'):n for n in before['brd'].findall('drawing/layers/layer')}
    for n in after['brd'].findall('drawing/layers/layer'):
        old=old_layers.get(n.get('number'))
        if old is not None and old.get('visible')!=n.get('visible'):visibility.append(dict(layer=n.get('number'),name=n.get('name'),before=old.get('visible'),after=n.get('visible')))
    aa=copy.deepcopy(before['brd']);bb=copy.deepcopy(after['brd'])
    for tree in (aa,bb):
        for layer in tree.findall('drawing/layers/layer'):
            if layer.get('visible') not in ('yes','no'):raise ValueError('Invalid layer visibility')
            layer.attrib.pop('visible')
        board=tree.find('drawing/board')
        for tag in ('signals','elements','errors'):
            for n in board.findall(tag):board.remove(n)
    if canonical(aa)!=canonical(bb):raise ValueError('Board libraries, rules, outline, layers or silkscreen changed; explicit reconciliation required')
    old={e.get('name'):e for e in a.findall('elements/element')};new={e.get('name'):e for e in b.findall('elements/element')}
    if len(old)!=len(a.findall('elements/element')) or len(new)!=len(b.findall('elements/element')):raise ValueError('Duplicate component identity')
    if set(old)!=set(new):raise ValueError('Component population changed')
    poses=[]
    for ref,x in old.items():
        y=new[ref];left=copy.deepcopy(x);right=copy.deepcopy(y)
        delta=[float(y.get(k))-float(x.get(k)) for k in ('x','y')]
        if not all(math.isfinite(v) for v in delta):raise ValueError('Nonfinite placement')
        ax=x.findall('attribute');ay=y.findall('attribute')
        if len(ax)!=len(ay):raise ValueError('Component attributes changed: '+ref)
        for old_attr,new_attr in zip(ax,ay):
            for i,key in enumerate(('x','y')):
                before,after=old_attr.get(key),new_attr.get(key)
                if (before is None)!=(after is None):raise ValueError('Attribute coordinate changed: '+ref)
                if before is not None:
                    difference=float(after)-float(before)-delta[i]
                    if not math.isfinite(difference) or abs(difference)>2.1e-6:raise ValueError('Attribute moved independently of component: '+ref)
        for e in (left,right):
            for k in ('x','y'):e.attrib.pop(k,None)
            for n in e.findall('attribute'):
                for k in ('x','y'):n.attrib.pop(k,None)
        if canonical(left)!=canonical(right):raise ValueError('Component definition or rotation changed: '+ref)
        if (x.get('x'),x.get('y'))!=(y.get('x'),y.get('y')):
            delta=[float(y.get(k))-float(x.get(k)) for k in ('x','y')]
            poses.append(dict(reference=ref,before=[x.get(k) for k in ('x','y')],after=[y.get(k) for k in ('x','y')],delta_mm=delta,within_conversion_rounding=max(map(abs,delta))<=2.1e-6))
    oldnets={s.get('name'):s for s in a.findall('signals/signal')};newnets={s.get('name'):s for s in b.findall('signals/signal')}
    if len(oldnets)!=len(a.findall('signals/signal')) or len(newnets)!=len(b.findall('signals/signal')):raise ValueError('Duplicate net identity')
    if set(oldnets)!=set(newnets):raise ValueError('Net names changed')
    nets=[]
    for name,x in oldnets.items():
        y=newnets[name]
        def circuit(sig):return (dict(sig.attrib),sorted(encoded(canonical(c)) for c in sig if c.tag not in GEOMETRY))
        if circuit(x)!=circuit(y):raise ValueError('Terminal membership or net attributes changed: '+name)
        changes={}
        for tag in sorted(GEOMETRY):
            left=collections.Counter(encoded(canonical(n)) for n in x.findall(tag));right=collections.Counter(encoded(canonical(n)) for n in y.findall(tag))
            if left!=right:changes[tag]=dict(removed=sum((left-right).values()),added=sum((right-left).values()))
        if changes:nets.append(dict(net=name,changes=changes))
    return dict(schematic_unchanged=True,library_rules_outline_ink_unchanged=True,terminal_membership_unchanged=True,
        component_poses=poses,layer_visibility_changes=visibility,serialized_net_changes=nets,counts={side:{tag:len(board.findall('signals/signal/'+tag)) for tag in sorted(GEOMETRY)} for side,board in [('before',a),('returned',b)]},connectivity_verified=False)
