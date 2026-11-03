"""Validate and render frozen per-finding measurements in the existing review."""
import html,math

def validate(report):
 if report is None:return
 if report.get('schema_version')!=1:raise ValueError('Unsupported finding work report')
 limit=report.get('limit_seconds')
 if type(limit) not in (int,float) or not math.isfinite(limit) or limit<=0:raise ValueError('Positive finite finding budget required')
 ids=set()
 for r in report['findings']:
  if r['finding'] in ids:raise ValueError('Duplicate timed finding')
  ids.add(r['finding'])
  for key in ('seconds','allocated','remaining_seconds'):
   if type(r[key]) not in (int,float) or not math.isfinite(r[key]) or r[key]<0:raise ValueError('Invalid measured time')
  if r['allocated']>r['seconds']+1e-6 or abs(r['remaining_seconds']-max(0,limit-r['seconds']))>1e-6:raise ValueError('Inconsistent finding budget')
  if r['status'] not in ('pending','completed','blocked','budget_exhausted'):raise ValueError('Invalid timed outcome')
  if not r['reason'].strip() or not r['next_step'].strip() or not r['evidence']:raise ValueError('Every timed finding needs an outcome, next step and evidence')
 if any(r['ended'] is None for r in report['intervals']):raise ValueError('Close finding timers before publishing frozen measurements')
 if abs(report['allocated_effort_seconds']-sum(r['allocated'] for r in report['findings']))>1e-5:raise ValueError('Inconsistent allocated effort')

def duration(seconds):
 total=round(seconds);return f'{total//3600} h {(total%3600)//60:02d} m {total%60:02d} s'

def render(report):
 if report is None:return ''
 validate(report);e=lambda s:html.escape(str(s),quote=True);rows=[]
 labels={'pending':'Improved; open','blocked':'Evidence needed','completed':'Completed','budget_exhausted':'Configured limit reached'}
 for r in report['findings']:
  rows.append('<tr data-timed-finding="'+e(r['finding'])+'"><th>'+e(r['finding'])+'</th><td>'+duration(r['seconds'])+'</td><td>'+duration(r['remaining_seconds'])+'</td><td>'+duration(r['allocated'])+'</td><td><b>'+labels[r['status']]+'</b><p>'+e(r['reason'])+'</p><p>Next: '+e(r['next_step'])+'</p></td></tr>')
 style='<style>#work-outcomes #finding-work-times th,#work-outcomes #finding-work-times td{width:auto}#finding-work-times table{table-layout:fixed;min-width:900px}#finding-work-times td:nth-child(2),#finding-work-times td:nth-child(3),#finding-work-times td:nth-child(4){white-space:nowrap}</style>'
 return style+'<details id="finding-work-times"><summary>Per-finding work — '+str(len(rows))+' records · '+duration(report['limit_seconds'])+' maximum each</summary><p>Measured work since individual timers were introduced. Earlier per-finding time is unknown. Shared work counts toward each member’s configured limit; allocated effort divides that interval equally. Sum allocated effort, not overlapping active times. Final review-publication overhead is recorded separately in the engineering session.</p><p>Allocated finding effort: '+duration(report['allocated_effort_seconds'])+'</p><div class="work-table"><table><colgroup><col style="width:16%"><col style="width:12%"><col style="width:12%"><col style="width:12%"><col style="width:48%"></colgroup><thead><tr><th>Finding</th><th>Active work</th><th>Budget left</th><th>Allocated effort</th><th>Outcome / next step</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></details>'
