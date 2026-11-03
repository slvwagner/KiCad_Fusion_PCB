"""Read-only review communication lookup; publication-watermark integration is separate."""
import argparse,contextlib,datetime,hashlib,json,sqlite3,time
from pathlib import Path

TABLES={'assignment_events':'assignment','disposition_events':'disposition','instruction_events':'instruction',
        'model_rotation_events':'rotation','checklist_events':'checklist','page_action_events':'page_action'}

def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

def cursor(db):
    present=tables(db)
    return {t:db.execute('SELECT COALESCE(MAX(id),0) FROM '+t).fetchone()[0] if t in present else 0 for t in TABLES}

def finding_index(reports):
    result={}
    for report in reports:
        component=report.get('domain')=='components'
        ordered=[f for f in report['findings'] if f.get('status')!='resolved']+[f for f in report['findings'] if f.get('status')=='resolved']
        for i,f in enumerate(ordered):result[(report['review_id'],f['id'])]=dict(title=f.get('title'),references=f.get('references'),number=None if component else i+1,section='components' if component else 'board')
    return result

def events(db,reports,since=None,until=None):
    """Use one SQLite snapshot, never advance an agent/publication watermark here."""
    since=since or {};until=until or cursor(db);index=finding_index(reports);out=[];present=tables(db)
    for table,kind in TABLES.items():
        if table not in present:continue
        for raw in db.execute('SELECT * FROM '+table+' WHERE id>? AND id<=? ORDER BY id',(since.get(table,0),until.get(table,0))):
            row=dict(raw);item=dict(kind=kind,event_id=row['id'],table=table,at=row.get('updated_at',row.get('at')),actor='not_recorded',data=row)
            if 'review_id' in row:
                identity=(row['review_id'],row['finding_id']);found=index.get(identity)
                if found:item.update(found,current=True)
                else:
                    saved=db.execute('SELECT data FROM findings WHERE review_id=? AND finding_id=?',identity).fetchone()
                    f=json.loads(saved[0]) if saved else {}
                    item.update(title=f.get('title',row['finding_id']),references=f.get('references'),number=None,section='historical',current=False)
                if kind=='disposition':item['kind']='ignore' if row['disposition']=='ignored' else 'restore'
            elif table=='model_rotation_events':
                row['payload']=json.loads(row['payload']);item.update(title=row['payload']['after']['item'],section='3D',current=None)
            else:
                row['context']=json.loads(row['context']);row['payload']=json.loads(row['payload']);item.update(actor=row['payload'].get('actor','not_recorded'),section='release' if kind=='checklist' else ('3D' if row['payload']['action']=='model_rotation' else 'KiCad'),title='Checklist / reviewer / notes' if kind=='checklist' else row['payload']['action'])
            out.append(item)
    return sorted(out,key=lambda e:(e['at'] or '',e['table'],e['event_id']))

def last_publication(db):
    if 'review_activity_publications' not in tables(db):return None
    row=db.execute('SELECT * FROM review_activity_publications ORDER BY id DESC LIMIT 1').fetchone()
    return dict(row) if row else None

def read(path,reports,mode='changes',kind=None,limit=20):
    with contextlib.closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
        db.row_factory=sqlite3.Row;db.execute('BEGIN');last=last_publication(db);high=cursor(db)
        rows=json.loads(last['report'])['events'] if mode=='publication' and last else ([] if mode=='publication' else events(db,reports,json.loads(last['cursor']) if mode=='changes' and last else {},high))
        if kind:rows=[e for e in rows if e['kind']==kind]
        total=len(rows)
        if mode=='latest' and rows:
            newest=rows[-1];batch=newest['data'].get('batch_id')
            rows=[e for e in rows if e['table']==newest['table'] and e['data'].get('batch_id')==batch] if batch else [newest]
        elif limit is not None:rows=rows[-limit:]
        result=dict(events=rows,total=total,returned=len(rows),cursor=high,since_preparation=last['preparation'] if last and mode=='changes' else None,read_only=True)
        if mode=='publication':result['publication_receipt']=json.loads(last['report']) if last else None
        return result
