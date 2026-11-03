"""Explicit component decision groups; presentation never grants CAD approval."""
import html,json
CATEGORIES={'procurement':'BOM and sourcing','electrical':'Electrical suitability','mechanical':'Physical fit'}
STATES={'missing_information':'Information missing','unverified':'Check pending','verified':'Evidence recorded','not_applicable':'No additional check identified','problem_confirmed':'Problem confirmed'}

def validate(data, rows=None):
    known=None if rows is None else {r['reference']:r for r in rows}
    seen=set()
    for item in data['items']:
        d=item.get('component_decision')
        if d is None:continue
        refs=item.get('references',[])
        if not refs or len(set(refs))!=len(refs) or seen.intersection(refs):raise ValueError('Duplicate or empty component decision references')
        seen.update(refs)
        if any(not isinstance(d.get(k),str) or not d[k].strip() for k in ('value','package','candidate')):raise ValueError('Component decision needs value, package and candidate')
        if d.get('selection_status','candidate') not in ('candidate','selected'):raise ValueError('Invalid part selection state')
        checks=d.get('checks',[])
        if len(checks)!=3 or {c.get('category') for c in checks}!=set(CATEGORIES):raise ValueError('Separate procurement, electrical and mechanical checks required')
        for c in checks:
            if c.get('status') not in STATES or any(not isinstance(c.get(k),str) or not c[k].strip() for k in ('missing','why','close_when')):raise ValueError('Every check needs status, missing evidence, reason and closure criterion')
            if c['status']=='verified' and not c.get('evidence'):raise ValueError('Verified checks need evidence')
        if known is not None:
            for ref in refs:
                if ref not in known:raise ValueError('Decision references absent component: '+ref)
                if d.get('selection_status')=='selected' and known[ref].get('mpn')!=d['candidate']:raise ValueError('Selected part differs from actual CAD: '+ref)
                if any(known[ref].get(k)!=d[k] for k in ('value','package')):raise ValueError('Decision mixes or misstates current specifications: '+ref)
    return data

def summary(data):
    items=[i for i in data['items'] if i.get('component_decision')]
    return dict(groups=len(items),components=sum(len(i['references']) for i in items),confirmed_problems=sum(c['status']=='problem_confirmed' for i in items for c in i['component_decision']['checks']))

def render(data, rows):
    validate(data,rows);items=[i for i in data['items'] if i.get('component_decision')]
    if not items:return ''
    e=lambda s:html.escape(str(s),quote=True)
    counts=summary(data);known={r['reference']:r for r in rows};cards=[]
    for item in items:
        d=item['component_decision'];refs=item['references'];checks=[]
        for c in d['checks']:
            checks.append('<div class="decision-check"><h4>'+CATEGORIES[c['category']]+' <span class="decision-state '+e(c['status'])+'">'+STATES[c['status']]+'</span></h4><p>'+e(c['missing'])+'</p><p><b>Why:</b> '+e(c['why'])+'</p><p><b>Close when:</b> '+e(c['close_when'])+'</p></div>')
        members=''.join('<li><b>'+e(ref)+'</b> · '+e(known[ref].get('side',''))+' · '+e(known[ref].get('nets','Not recorded'))+'</li>' for ref in refs)
        cards.append('<article class="decision-card" data-work-item="'+e(item['id'])+'"><h3>'+e(d['value'])+' · '+str(len(refs))+' components</h3><p>'+e(', '.join(refs))+'</p><p>Current footprint: '+e(d['package'])+' · '+('Selected CAD part' if d.get('selection_status')=='selected' else 'Candidate only')+': <code>'+e(d['candidate'])+'</code></p><p>'+e(item['result'])+'</p><div class="decision-checks">'+''.join(checks)+'</div><details><summary>Circuit connections and remaining work</summary><p>'+e(item['remaining'])+'</p><p><b>Next:</b> '+e(item['next_step'])+'</p><ul>'+members+'</ul></details><small>Recorded owner: '+e(item['owner'])+'</small><button type="button" data-work-components="'+e(json.dumps(refs))+'">Select these components</button></article>')
    style='<style>#component-decisions .decision-card{border:1px solid #58717c;border-radius:8px;padding:16px;margin:14px 0}#component-decisions .decision-checks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}#component-decisions h4{margin:.6em 0}#component-decisions .decision-state{display:block;font-size:.9em;color:#f8d398}#component-decisions .problem_confirmed{color:#ffb9a9}#component-decisions .verified{color:#afe2c4}#component-decisions .not_applicable{color:inherit}@media(max-width:900px){#component-decisions .decision-checks{grid-template-columns:1fr}}html[data-theme="light"] #component-decisions .decision-state{color:#79520c}html[data-theme="light"] #component-decisions .problem_confirmed{color:#9e250a}</style>'
    script='<script>document.querySelectorAll("[data-work-components]").forEach(b=>b.addEventListener("click",()=>document.dispatchEvent(new CustomEvent("review-components-focus",{detail:JSON.parse(b.dataset.workComponents)}))));</script>'
    return style+'<section id="component-decisions"><h3>Component decisions — '+str(counts['groups'])+' groups / '+str(counts['components'])+' components</h3><p>Counts describe repeated components, not proven defects. '+str(counts['confirmed_problems'])+' confirmed problems in these decision checks. Missing information and checks pending remain distinct. Shared candidates do not imply identical circuit requirements; inspect the connections below.</p>'+''.join(cards)+'</section>'+script
