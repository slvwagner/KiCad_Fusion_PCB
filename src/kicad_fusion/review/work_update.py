"""Source-bound work outcomes; never overrides findings, ownership or release gates."""
import datetime,hashlib,html,json
from pathlib import Path
STATES={'completed':'Completed','improved_open':'Improved; still open','not_completed':'Not achieved','blocked':'Blocked','pending':'Checks pending','not_started':'Not started'}
def validate(data,source_id,binding):
    if data.get('schema_version')!=1 or data.get('kind')!='review_work_update':raise ValueError('Unsupported work update')
    if data.get('source_id')!=source_id or any(data.get(k)!=binding[k] for k in ('board_sha256','schematic_sha256')):raise ValueError('Work update belongs to different CAD')
    if data.get('manufacturing_approved') is not False:raise ValueError('Work updates cannot approve manufacture')
    if data.get('work_state') not in ('stopped','running','completed'):raise ValueError('Invalid work state')
    if not isinstance(data.get('cad_changed_this_session'),bool):raise ValueError('Explicit CAD change state required')
    stamp=datetime.datetime.fromisoformat(data['recorded_at'].replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('Dated work update needs timezone')
    if not data.get('summary') or not data.get('items'):raise ValueError('Work summary and items required')
    seen=set()
    for item in data['items']:
        if not item.get('id') or item['id'] in seen:raise ValueError('Duplicate or missing work item id')
        seen.add(item['id'])
        if item.get('status') not in STATES:raise ValueError('Invalid work outcome')
        if any(not isinstance(item.get(k),str) or not item[k].strip() for k in ('title','result','remaining','next_step','owner')):raise ValueError('Every work item needs result, remaining work, next step and recorded owner')
        if not isinstance(item.get('references',[]),list) or not isinstance(item.get('finding_ids',[]),list):raise ValueError('Work references must be lists')
    from .component_decisions import validate as validate_decisions
    validate_decisions(data)
    from .work_report import validate as validate_work_report
    validate_work_report(data.get("finding_work"))
    return data

def load(root,path,source_id,binding):
    root=Path(root).resolve();path=Path(path);data=validate(json.loads(path.read_bytes()),source_id,binding)
    for rec in data.get('evidence',[]):
        target=(root/rec['path']).resolve()
        if not target.is_relative_to(root):raise ValueError('Work evidence outside repository')
        if hashlib.sha256(target.read_bytes()).hexdigest()!=rec['sha256']:raise ValueError('Changed work evidence: '+rec['path'])
    return data

def validate_findings(data,report):
    known={row['id'] for row in report['findings']}
    for item in data['items']:
        if set(item.get('finding_ids',[]))-known:raise ValueError('Work item names an absent board finding')

def render(data, components=()):
    if not data:return ''
    from .component_decisions import render as render_decisions
    decisions=render_decisions(data,components)
    from .work_report import render as render_work_report
    work_times=render_work_report(data.get("finding_work"))
    e=lambda s:html.escape(str(s),quote=True)
    rows=[]
    for item in data['items']:
        if item.get('component_decision'):continue
        refs=', '.join(item.get('references',[]))
        reference_html=('<details class="work-references"><summary>'+str(len(item['references']))+' references</summary><small>'+e(refs)+'</small></details>') if len(item.get('references',[]))>6 else '<small>'+e(refs)+'</small>'
        jump=''.join('<button type="button" data-work-finding="'+e(x)+'">Show finding</button>' for x in item.get('finding_ids',[]))
        rows.append('<tr data-work-item="'+e(item['id'])+'"><th scope="row">'+e(item['title'])+reference_html+jump+'</th><td data-label="Result"><strong class="work-status '+e(item['status'])+'">'+STATES[item['status']]+'</strong><p>'+e(item['result'])+'</p></td><td data-label="Still open / next action"><p>'+e(item['remaining'])+'</p><p><b>Next:</b> '+e(item['next_step'])+'</p><small>Recorded owner: '+e(item['owner'])+'</small></td></tr>')
    style='''<style>#work-outcomes{scroll-margin-top:calc(var(--review-header-height,54px) + 12px)}#work-outcomes .work-intro{border-left:4px solid #e8b05c;padding-left:14px}#work-outcomes table{width:100%;border-collapse:collapse}#work-outcomes th,#work-outcomes td{padding:12px;border-bottom:1px solid #36515d;vertical-align:top;text-align:left}#work-outcomes th{width:22%}#work-outcomes td{width:39%}#work-outcomes p{margin:.35rem 0}#work-outcomes small{display:block;color:#b6c9d7}#work-outcomes .work-table{overflow:auto}#work-outcomes .work-status{display:inline-block;padding:3px 8px;border:1px solid currentColor;border-radius:6px}#work-outcomes .completed{color:#afe2c4}#work-outcomes :is(.not_completed,.blocked){color:#ffb9a9}#work-outcomes :is(.pending,.improved_open,.not_started){color:#f8d398}#work-outcomes button{display:block;margin:8px 0}#work-outcomes:target{outline:2px solid #8fd8ef}
#work-outcomes > .work-table{overflow:visible}
#work-outcomes > .work-table table{table-layout:fixed;min-width:0}
#work-outcomes > .work-table th,#work-outcomes > .work-table td{white-space:normal;overflow-wrap:anywhere;line-height:1.55}
#work-outcomes > .work-table th:first-child{width:24%}
#work-outcomes > .work-table td,#work-outcomes > .work-table thead th:not(:first-child){width:38%}
#work-outcomes > .work-table tbody th{position:static;cursor:default;background:transparent}
#work-outcomes > .work-table thead th{position:static;cursor:default;background:var(--panel,#182a33);border-bottom:2px solid var(--line,#36515d)}
#work-outcomes > .work-table tbody tr:nth-child(even){background:color-mix(in srgb,var(--text,#e6eef2) 3%,transparent)}
#work-outcomes .work-references{margin:10px 0 0;font-weight:normal}
#work-outcomes .work-references summary{color:var(--link,#8fd8ef);font-size:13px}
#work-outcomes .work-references small{margin-top:6px}
#work-outcomes small{color:var(--muted,#a7bac4)}
@media(max-width:760px){
#work-outcomes > .work-table table,#work-outcomes > .work-table tbody,#work-outcomes > .work-table tr,#work-outcomes > .work-table th,#work-outcomes > .work-table td{display:block;width:100%!important;min-width:0}
#work-outcomes > .work-table thead{display:none}
#work-outcomes > .work-table tbody tr{border:1px solid var(--line,#36515d);border-radius:8px;margin:14px 0;padding:4px}
#work-outcomes > .work-table tbody th{font-size:16px}
#work-outcomes > .work-table tbody td:last-child{border-bottom:0}
#work-outcomes > .work-table td::before{content:attr(data-label);display:block;font-weight:650;color:var(--muted,#a7bac4);margin-bottom:8px}
}</style>'''
    script='''<script>(()=>{document.querySelectorAll('[data-work-finding]').forEach(button=>button.addEventListener('click',()=>{if(typeof selectFinding!=='function')return;document.getElementById('finding-reset-filters')?.click();selectFinding(button.dataset.workFinding,true);document.getElementById('board').scrollIntoView({block:'start'});}));})();</script>'''
    return style+'<section id="work-outcomes"><h2>Work update — '+e(data['work_state'])+'</h2><p class="work-intro">'+e(data['summary'])+'</p><p><b>Recorded:</b> '+e(data['recorded_at'])+' · <b>CAD:</b> '+e(data['source_id'])+' · '+('CAD changed' if data['cad_changed_this_session'] else 'No CAD changes in this session')+'</p><p>Each row records an outcome, what remains and the next action. Recorded owners are a snapshot; the findings and component lists retain live assignments and Ignore messages. These outcomes do not approve a release or waive findings.</p>'+decisions+work_times+'<div class="work-table"><table><thead><tr><th>Task</th><th>Result</th><th>Still open / next action</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></section>'+script
