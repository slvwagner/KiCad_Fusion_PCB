"""Local engineering event log: MySQL/MariaDB, HTTP inspection and CLI emitters."""
import argparse
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen
import uuid
if __package__:
    from .eventlog_metadata import command_metadata, operation_attribution
else:
    from eventlog_metadata import command_metadata, operation_attribution

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_HOME=ROOT/'.tools/engineering-events'
sys.path.insert(0,str(ROOT/'.tools/eventlog-python'))
import pymysql
KINDS={'run.start','run.end','span.start','span.end','event'}
STATUSES={'ok','failed','timeout','cancelled','rejected'}
MAX_BODY=256*1024


def now():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if value.tzinfo is None:raise ValueError('Timestamps must include a timezone')
    return value.astimezone(timezone.utc)


def validate(event):
    if not isinstance(event,dict):raise ValueError('Event must be an object')
    allowed={'id','run_id','kind','name','at','span_id','parent_id','category','status',
             'elapsed_seconds','attributes','measurements','schema_version'}
    if set(event)-allowed:raise ValueError('Unknown envelope field; use attributes for custom data')
    e=dict(event)
    for key in ('id','run_id','name'):
        if not isinstance(e.get(key),str) or not 1<=len(e[key])<=256:
            raise ValueError(f'{key} must be a nonempty string, at most 256 characters')
    if e.get('kind') not in KINDS:raise ValueError('Unknown event kind')
    e['schema_version']=e.get('schema_version',1)
    if type(e['schema_version']) is not int or e['schema_version']!=1:raise ValueError('Unsupported schema version')
    e['at']=timestamp(e.get('at','')).isoformat()
    if e['kind'].startswith('span.') and not isinstance(e.get('span_id'),str):
        raise ValueError('A span event requires span_id')
    for key in ('span_id','parent_id','category'):
        if key in e and (not isinstance(e[key],str) or not 1<=len(e[key])<=256):
            raise ValueError(f'Invalid {key}')
    if e.get('span_id') and e.get('span_id')==e.get('parent_id'):
        raise ValueError('A span cannot parent itself')
    if 'status' in e and e['status'] not in STATUSES:raise ValueError('Unknown status')
    if e['kind']=='span.end':
        value=e.get('elapsed_seconds')
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError('span.end requires finite nonnegative elapsed_seconds')
        if e.get('status') not in STATUSES:raise ValueError('span.end requires status')
    for key in ('attributes','measurements'):
        if not isinstance(e.get(key,{}),dict):raise ValueError(f'{key} must be an object')
        e.setdefault(key,{})
    for key,m in e['measurements'].items():
        if not isinstance(key,str) or not isinstance(m,dict):raise ValueError('Invalid measurement')
        if set(m)-{'value','unit','kind'}:raise ValueError('Unknown measurement field')
        if type(m.get('value')) not in (int,float) or not math.isfinite(m['value']):
            raise ValueError('Measurements need finite numeric values')
        if not isinstance(m.get('unit'),str) or not m['unit']:raise ValueError('Measurements need units')
        if m.get('kind','gauge') not in ('gauge','increment','sample'):raise ValueError('Unknown measurement kind')
    raw=json.dumps(e,allow_nan=False,sort_keys=True,separators=(',',':'))
    if len(raw.encode())>MAX_BODY:raise ValueError('Event exceeds size limit')
    return e,raw


class Conflict(ValueError):
    pass


class Store:
    def __init__(self,path):
        self.path=Path(path)
        if not self.path.exists():raise ValueError('Initialize the dedicated MySQL database with init-db first')
        self.config=json.loads(self.path.read_text())
        if self.config.get('backend')!='mysql':raise ValueError('MySQL configuration required')

    @contextmanager
    def connect(self):
        options={k:self.config[k] for k in ('host','port','user','password','database')}
        connection=pymysql.connect(**options,charset='utf8mb4',cursorclass=pymysql.cursors.DictCursor,
                                   connect_timeout=3,read_timeout=5,write_timeout=5)
        try:
            with connection.cursor() as cursor:yield cursor
            connection.commit()
        except BaseException:
            connection.rollback();raise
        finally:connection.close()

    def append(self,event):
        e,raw=validate(event)
        with self.connect() as c:
            try:
                c.execute('INSERT INTO events(id,run_id,kind,name,at,received_at,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                    (e['id'],e['run_id'],e['kind'],e['name'],e['at'],now(),raw))
                return {'seq':c.lastrowid,'duplicate':False}
            except pymysql.err.IntegrityError as error:
                if error.args[0]!=1062:raise
                c.execute('SELECT seq,payload FROM events WHERE id=%s',(e['id'],));previous=c.fetchone()
                if previous is None or previous['payload']!=raw:raise Conflict('Event ID already has different data')
                return {'seq':previous['seq'],'duplicate':True}

    def events(self,run_id=None,name=None,kind=None,after=0,limit=1000):
        conditions=['seq>%s'];params=[int(after)]
        for key,value in [('run_id',run_id),('name',name),('kind',kind)]:
            if value is not None:conditions.append(key+'=%s');params.append(value)
        params.append(max(1,min(int(limit),100001)))
        with self.connect() as c:
            c.execute('SELECT * FROM events WHERE '+' AND '.join(conditions)+' ORDER BY seq LIMIT %s',params);rows=c.fetchall()
        return [json.loads(r['payload'])|{'seq':r['seq'],'received_at':r['received_at']} for r in rows]

    def runs(self):
        with self.connect() as c:
            c.execute("SELECT run_id,MAX(CASE WHEN kind='run.start' THEN name END) AS label,COUNT(*) AS events,MIN(at) AS first_at,MAX(at) AS last_at,MAX(seq) AS last_seq FROM events GROUP BY run_id ORDER BY last_seq DESC LIMIT 200");rows=c.fetchall()
        return [dict(r) for r in rows]


# The database name is the caller's choice, from the environment or the argument.  One
# compiled in here is the coupling that makes a tool work for exactly one project.
DEFAULT_DATABASE=os.environ.get('KFR_EVENTLOG_DATABASE','engineering_events')


def initialize_database(home,host='127.0.0.1',port=3306,admin_user='root',database=None):
    database=database or DEFAULT_DATABASE
    home=Path(home);home.mkdir(parents=True,exist_ok=True);config_path=home/'mysql.json'
    if config_path.exists():
        with Store(config_path).connect() as c:c.execute('SELECT 1')
        return {'database':Store(config_path).config['database'],'reused':True}
    # The name is checked for shape, not against a pattern: which database to use is the
    # caller's decision.  What matters is that it belongs to this logger, which the
    # eventlog_meta check below establishes before anything is written to it.
    if not database or not database.replace('_','').isalnum():
        raise ValueError(f'database name {database!r} must be letters, digits and underscores')
    admin=pymysql.connect(host=host,port=port,user=admin_user,password=(os.environ.get('KFR_EVENT_ADMIN_PASSWORD') or os.environ.get('MOTION_EVENT_ADMIN_PASSWORD','')),
                          charset='utf8mb4',cursorclass=pymysql.cursors.DictCursor,connect_timeout=3)
    user='eventlog_'+secrets.token_hex(3);password=secrets.token_urlsafe(32)
    try:
        with admin.cursor() as c:
            c.execute('SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s',(database,));tables={r['TABLE_NAME'] for r in c.fetchall()}
            if tables:
                if 'eventlog_meta' not in tables:raise ValueError('Existing database is not identified as this event logger')
                c.execute(f'SELECT service,schema_version FROM `{database}`.eventlog_meta WHERE id=1');meta=c.fetchone()
                if meta!={'service':'engineering-events','schema_version':1}:raise ValueError('Unsupported existing event-log schema')
            c.execute(f'CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin')
            c.execute(f'USE `{database}`')
            for statement in Path(__file__).with_name('eventlog-schema.sql').read_text().split(';'):
                if statement.strip():c.execute(statement)
            c.execute('CREATE USER %s@%s IDENTIFIED BY %s',(user,'127.0.0.1',password))
            c.execute(f'GRANT SELECT, INSERT ON `{database}`.* TO %s@%s',(user,'127.0.0.1'))
        admin.commit()
    finally:admin.close()
    config={'backend':'mysql','host':host,'port':port,'user':user,'password':password,'database':database}
    config_path.write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
    with Store(config_path).connect() as c:c.execute('SELECT 1')
    return {'database':database,'reused':False,'writer_privileges':['SELECT','INSERT']}


def percentile(values,p):
    values=sorted(values);k=(len(values)-1)*p;i=int(k)
    return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(k-i)


def union_seconds(intervals,window):
    lo,hi=window;merged=[]
    for a,b in sorted((max(lo,a),min(hi,b)) for a,b in intervals if b>lo and a<hi):
        if b<=a:continue
        if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:merged.append((a,b))
    return sum(b-a for a,b in merged)


def describe(values):
    return dict(n=len(values),minimum=min(values),maximum=max(values),median=statistics.median(values),p95=percentile(values,.95))


def field_value(event,field):
    if field in ('name','category','status','run_id','session'):return event.get(field)
    if field.startswith('attributes.') and len(field)>11:return event.get('attributes',{}).get(field[11:])
    raise ValueError('Use name, category, status, run_id, session or attributes.KEY')


def summarize(rows,group_by=('name',),as_of=None,name_filter=None,where=None,all_sessions=False):
    if len(rows)>100000:raise ValueError('Summary exceeds 100000 events; select a session. No partial totals were returned.')
    if not all_sessions and len({e['run_id'] for e in rows})>1:raise ValueError('Choose one run or explicitly request all sessions')
    where=where or {}
    if not isinstance(where,dict):raise ValueError('where must be an object')
    for field in (*group_by,*where):field_value({},field)
    as_of=as_of or now();by_run={};sessions={}
    for e in rows:by_run.setdefault(e['run_id'],[]).append(e)
    for run_id,events in by_run.items():
        ordered=sorted(events,key=lambda e:timestamp(e['at']))
        begin=next((e for e in ordered if e['kind']=='run.start'),None)
        finish=next((e for e in reversed(ordered) if e['kind']=='run.end'),None)
        lo=timestamp(begin['at'] if begin else ordered[0]['at']).timestamp()
        hi=timestamp(finish['at'] if finish else as_of if begin else ordered[-1]['at']).timestamp()
        sessions[run_id]={'name':begin['name'] if begin else run_id,'attributes':begin['attributes'] if begin else {},
                          'window':(lo,max(lo,hi)),'closed':finish is not None,'explicit':begin is not None}
    def selected(e):
        key=(e['run_id'],e.get('span_id'))
        e=span_context.get(key,e)|{'session':sessions[e['run_id']]['name']}
        return (name_filter is None or e['name']==name_filter) and all(field_value(e,k)==v for k,v in where.items())
    starts={};ends={};issues=[]
    for e in rows:
        if e['kind'].startswith('span.'):
            target=starts if e['kind']=='span.start' else ends
            key=(e['run_id'],e['span_id'])
            if key in target:issues.append(f'Multiple {e["kind"]} events for {key}')
            target[key]=e
    span_context={}
    for key in starts.keys()|ends.keys():
        start=starts.get(key,{});end=ends.get(key,{})
        span_context[key]=start|end|{'attributes':start.get('attributes',{})|end.get('attributes',{})}
    windows=[s['window'] for s in sessions.values()]
    window=(min((w[0] for w in windows),default=0),max((w[1] for w in windows),default=0))
    all_intervals=[];process_intervals=[];groups={};measurements={};open_spans=[]
    for key,start in starts.items():
        end=ends.get(key);a=timestamp(start['at']).timestamp()
        session=sessions[start['run_id']];bounds=session['window']
        if end is None:open_spans.append({'span_id':start['span_id'],'run_id':start['run_id'],'session':session['name'],'name':start['name'],'started_at':start['at']});continue
        duration=end['elapsed_seconds'];b=a+duration
        clipped=(max(a,bounds[0]),min(b,bounds[1]))
        if clipped[1]>clipped[0]:
            all_intervals.append(clipped)
            if start.get('category')=='process' or start['attributes'].get('is_process'):process_intervals.append(clipped)
        if a<bounds[0]-1 or b>bounds[1]+1:issues.append(f'Span extends beyond the session window: {key}')
        if abs(timestamp(end['at']).timestamp()-b)>1:
            issues.append(f'Wall/elapsed clock discrepancy for {key}')
        merged=start|end;attrs=start['attributes']|end['attributes'];merged['attributes']=attrs;merged['session']=session['name']
        if not selected(merged):continue
        group=[]
        for field in group_by:
            group.append(field_value(merged,field))
        group_key=json.dumps(group,sort_keys=True)
        item=groups.setdefault(group_key,{'group':dict(zip(group_by,group)),'durations':[],'times':[],'statuses':{},'work_types':set(),'scripts':set()})
        item['durations'].append(duration);item['times'].append(end['at']);status=end['status'];item['statuses'][status]=item['statuses'].get(status,0)+1
        work_type,script=operation_attribution(merged,session['attributes'])
        item['work_types'].add(work_type);item['scripts'].add(script)
    for key,end in ends.items():
        if key not in starts:issues.append(f'End without start: {key}')
    for e in sorted(rows,key=lambda x:(x['at'],x.get('seq',0))):
        if not selected(e):continue
        for name,m in e['measurements'].items():
            kind=m.get('kind','gauge')
            key=(name,m['unit'],kind,e['run_id'] if all_sessions and kind=='gauge' else None)
            measurements.setdefault(key,[]).append(m['value'])
    metrics=[]
    for (name,unit,kind,run_id),values in measurements.items():
        item={'name':name,'unit':unit,'kind':kind,**describe(values),'first':values[0],'last':values[-1]}
        if all_sessions:item.update(run_id=run_id,session=sessions[run_id]['name'] if run_id else 'All sessions')
        if kind=='increment':item['sum']=sum(values)
        elif kind=='gauge':item['change']=values[-1]-values[0]
        metrics.append(item)
    operations=[{'group':g['group'],'seconds':describe(g['durations']),'latest':max(g['times']) if g['times'] else None,'statuses':g['statuses'],
                 'work_types':sorted(g['work_types']),'scripts':sorted(g['scripts'])} for g in groups.values()]
    wall=union_seconds(windows,window);covered=union_seconds(all_intervals,window)
    checkpoints={}
    for e in sorted(rows,key=lambda e:e['at']):
        m=e['measurements'].get('board.remaining_joins')
        if e['name']=='checkpoint.verified' and e['attributes'].get('gate_passed') is True and m and m['unit']=='count':
            checkpoints.setdefault((e['run_id'],e['attributes'].get('design','unspecified')),[]).append(m['value'])
    progress=[]
    for (run_id,design),values in checkpoints.items():
        if len(values)<2:continue
        reduced=values[0]-values[-1];session=sessions[run_id];elapsed=session['window'][1]-session['window'][0]
        progress.append({'run_id':run_id,'session':session['name'],'design':design,'observations':len(values),'before':values[0],'after':values[-1],
                         'joins_reduced':reduced,'denominator_seconds':elapsed,
                         'joins_per_wall_hour':reduced*3600/elapsed if elapsed else None,
                         'scope':'Reported verified checkpoints across the entire session; not a completion percentage.'})
    only=next(iter(sessions.values()),{})
    return {'events':len(rows),'selected_events':sum(selected(e) for e in rows),
        'selection':{'name':name_filter,'where':where,'coverage_scope':'all session windows (union)' if all_sessions else 'entire session'},
        'all_sessions':all_sessions,'session_count':len(sessions),'open_session_count':sum(not s['closed'] for s in sessions.values()),
        'run_id':None if all_sessions or not rows else rows[0]['run_id'],'run_name':'All sessions' if all_sessions else only.get('name'),
        'scope':{'sessions':'all','time_basis':'union of session windows; gaps between sessions excluded'} if all_sessions else only.get('attributes',{}),
        'as_of':as_of,'closed':all(s['closed'] for s in sessions.values()),
        'explicit_session_bounds':all(s['explicit'] for s in sessions.values()),'wall_seconds':wall,
        'session_sum_seconds':sum(b-a for a,b in windows),
        'recorded_activity_union_seconds':covered,'process_union_seconds':union_seconds(process_intervals,window),
        'unclassified_seconds':max(0,wall-covered),'open_spans':open_spans,'integrity_notes':issues,
        'operations':operations,'measurements':metrics,'checkpoint_progress':progress,
        'interpretation':'Completed span intervals are merged, not summed. Open or missing spans are not counted as zero-duration work. Unclassified time is not automatically thinking, waiting or idleness. Metrics retain their units; filter cohorts before comparison.'}


class Recorder:
    def __init__(self,home=None,run_id=None):
        self.home=Path(home or (os.environ.get('KFR_EVENT_HOME') or os.environ.get('MOTION_EVENT_HOME',DEFAULT_HOME)))
        self.store=Store(self.home/'mysql.json')
        active=self.home/'active.json'
        self.run_id=run_id or (os.environ.get('KFR_EVENT_RUN_ID') or os.environ.get('MOTION_EVENT_RUN_ID')) or (json.loads(active.read_text())['run_id'] if active.exists() else 'unassigned')

    def emit(self,name,kind='event',**fields):
        event=dict(id=str(uuid.uuid4()),run_id=self.run_id,kind=kind,name=name,at=now(),**fields)
        try:self.store.append(event)
        except pymysql.MySQLError:
            queue_event(self.home,event)
            print('Event database unavailable; event saved to durable local outbox.',file=sys.stderr)
        return event

    def start(self,name,category='process',attributes=None,parent_id=None):
        began=time.perf_counter()
        span=str(uuid.uuid4());fields={'span_id':span,'category':category,'attributes':attributes or {}}
        parent_id=parent_id or (os.environ.get('KFR_EVENT_PARENT_ID') or os.environ.get('MOTION_EVENT_PARENT_ID'))
        if parent_id:fields['parent_id']=parent_id
        self.emit(name,'span.start',**fields)
        return span,began

    def end(self,name,handle,status='ok',attributes=None,measurements=None):
        span,started=handle
        return self.emit(name,'span.end',span_id=span,status=status,
                         elapsed_seconds=time.perf_counter()-started,
                         attributes=attributes or {},measurements=measurements or {})


def queue_event(home,event):
    e,raw=validate(event);folder=Path(home)/'pending';folder.mkdir(parents=True,exist_ok=True)
    target=folder/(hashlib.sha256(e['id'].encode()).hexdigest()+'.json')
    if target.exists():
        if target.read_text()!=raw:raise Conflict('Queued event ID has different data')
        return
    temporary=folder/(str(uuid.uuid4())+'.tmp');temporary.write_text(raw,encoding='utf-8');temporary.replace(target)


def flush_outbox(home):
    home=Path(home);store=Store(home/'mysql.json');delivered=0;errors=[]
    for path in sorted((home/'pending').glob('*.json'))[:500]:
        try:store.append(json.loads(path.read_text()));path.unlink();delivered+=1
        except pymysql.MySQLError:break
        except (ValueError,TypeError) as error:errors.append({'file':path.name,'error':str(error)})
    return {'delivered':delivered,'remaining':len(list((home/'pending').glob('*.json'))),'errors':errors}


def make_server(home,port=0):
    home=Path(home);store=Store(home/'mysql.json');token_path=home/'token'
    with store.connect() as c:
        c.execute('SELECT service,schema_version FROM eventlog_meta WHERE id=1');meta=c.fetchone()
        if meta!={'service':'engineering-events','schema_version':1}:raise ValueError('Database schema mismatch')
    if not token_path.exists():token_path.write_text(secrets.token_urlsafe(32),encoding='utf-8')
    token=token_path.read_text();instance=str(uuid.uuid4())
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,status,value,ctype='application/json'):
            data=(json.dumps(value,allow_nan=False) if ctype=='application/json' else value).encode()
            self.send_response(status);self.send_header('Content-Type',ctype+'; charset=utf-8')
            self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
        def valid_host(self):
            return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
        def do_GET(self):
            if not self.valid_host():self.send(403,{'error':'Loopback host required'});return
            p=urlparse(self.path);q={k:v[-1] for k,v in parse_qs(p.query).items()}
            try:
                if p.path=='/health':self.send(200,{'service':'engineering-events','instance':instance,'pid':os.getpid(),'schema_version':1,'backend':'mysql','pending_events':len(list((home/'pending').glob('*.json')))});return
                if p.path=='/':self.send(200,Path(__file__).with_name('eventlog.html').read_text(encoding='utf-8'),'text/html');return
                if p.path=='/api/runs':self.send(200,store.runs());return
                if p.path=='/api/summary':
                    all_sessions=q.get('scope')=='all'
                    if all_sessions and q.get('run_id'):raise ValueError('Choose all sessions or one run_id, not both')
                    if not all_sessions and not q.get('run_id'):raise ValueError('run_id or scope=all required')
                    rows=store.events(run_id=None if all_sessions else q['run_id'],limit=100001)
                    self.send(200,summarize(rows,tuple(q.get('group_by','name').split(',')),
                                           name_filter=q.get('name'),where=json.loads(q.get('where','{}')),all_sessions=all_sessions));return
                if p.path in ('/api/events','/api/export'):
                    limit=min(int(q.get('limit',1000)),10000)
                    rows=store.events(q.get('run_id'),q.get('name'),q.get('kind'),int(q.get('after',0)),limit)
                    if p.path=='/api/export':self.send(200,'\n'.join(json.dumps(r) for r in rows)+'\n','application/x-ndjson')
                    else:self.send(200,{'events':rows,'next_after':rows[-1]['seq'] if rows else int(q.get('after',0)),'limit':limit})
                    return
                self.send(404,{'error':'Unknown endpoint'})
            except (ValueError,TypeError) as error:self.send(400,{'error':str(error)})
            except pymysql.MySQLError:self.send(503,{'error':'Database unavailable; no in-memory fallback is used'})
        def do_POST(self):
            if not self.valid_host() or not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+token):
                self.send(403,{'error':'Local writer token required'});return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=MAX_BODY:raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(size))
                if self.path=='/api/events':self.send(200,store.append(data))
                elif self.path=='/api/stop':
                    if data.get('instance')!=instance:raise ValueError('Service identity changed')
                    self.send(200,{'stopping':True});threading.Thread(target=self.server.shutdown,daemon=True).start()
                else:self.send(404,{'error':'Unknown endpoint'})
            except Conflict as error:self.send(409,{'error':str(error)})
            except (ValueError,TypeError) as error:self.send(400,{'error':str(error)})
            except pymysql.MySQLError:self.send(503,{'error':'Database unavailable; event was not acknowledged'})
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.daemon_threads=True
    metadata={'url':f'http://127.0.0.1:{server.server_port}','instance':instance,'pid':os.getpid(),
              'database':store.config['database'],'backend':'mysql','started_at':now()}
    return server,metadata


def service_info(home):
    path=Path(home)/'service.json'
    if not path.exists():return None
    info=json.loads(path.read_text())
    try:
        with urlopen(info['url']+'/health',timeout=.5) as response:health=json.load(response)
        if health.get('service')=='engineering-events' and health.get('instance')==info['instance']:return info
    except (OSError,ValueError):pass
    return None


def start_service(home,port):
    home=Path(home).resolve();home.mkdir(parents=True,exist_ok=True)
    running=service_info(home)
    if running:return running
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    with (home/'service.log').open('ab') as stream:
        process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--home',str(home),'serve','--port',str(port)],
            stdout=stream,stderr=stream,stdin=subprocess.DEVNULL,creationflags=flags,start_new_session=os.name!='nt')
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        running=service_info(home)
        if running:return running
        if process.poll() is not None:break
        time.sleep(.05)
    raise RuntimeError('Service did not start; inspect '+str(home/'service.log'))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--home',type=Path,default=DEFAULT_HOME)
    sub=p.add_subparsers(dest='action',required=True)
    s=sub.add_parser('init-db');s.add_argument('--host',default='127.0.0.1');s.add_argument('--port',type=int,default=3306);s.add_argument('--admin-user',default='root');s.add_argument('--database',default=DEFAULT_DATABASE)
    for name in ('start','serve'):
        s=sub.add_parser(name);s.add_argument('--port',type=int,default=8768)
    sub.add_parser('status');sub.add_parser('stop')
    sub.add_parser('flush')
    s=sub.add_parser('begin');s.add_argument('name');s.add_argument('--attributes',default='{}');s.add_argument('--actor',choices=['ai','human'])
    s=sub.add_parser('end');s.add_argument('--run-id');s.add_argument('--status',choices=sorted(STATUSES),default='ok')
    s=sub.add_parser('emit');s.add_argument('name');s.add_argument('--run-id');s.add_argument('--attributes',default='{}');s.add_argument('--measurements',default='{}')
    s=sub.add_parser('span-start');s.add_argument('name');s.add_argument('--category',default='analysis');s.add_argument('--run-id');s.add_argument('--attributes',default='{}')
    s=sub.add_parser('span-end');s.add_argument('span_id');s.add_argument('--run-id');s.add_argument('--status',choices=sorted(STATUSES),default='ok');s.add_argument('--attributes',default='{}')
    s=sub.add_parser('summary');scope=s.add_mutually_exclusive_group();scope.add_argument('--run-id');scope.add_argument('--all-sessions',action='store_true');s.add_argument('--group-by',default='name');s.add_argument('--name');s.add_argument('--where',default='{}')
    s=sub.add_parser('export');scope=s.add_mutually_exclusive_group();scope.add_argument('--run-id');scope.add_argument('--all-sessions',action='store_true');s.add_argument('--output',required=True,type=Path);s.add_argument('--format',choices=['jsonl','csv'],default='jsonl')
    s=sub.add_parser('run');s.add_argument('--run-id');s.add_argument('--name',required=True);s.add_argument('--category',default='process');s.add_argument('--timeout',type=float);s.add_argument('command',nargs=argparse.REMAINDER)
    a=p.parse_args();home=a.home
    if a.action=='init-db':print(json.dumps(initialize_database(home,a.host,a.port,a.admin_user,a.database)));return
    if a.action=='start':print(json.dumps(start_service(home,a.port)));return
    if a.action=='status':print(json.dumps(service_info(home)));return
    if a.action=='serve':
        server,info=make_server(home,a.port);meta=home/'service.json';tmp=home/'service.json.tmp'
        tmp.write_text(json.dumps(info,indent=2)+'\n');tmp.replace(meta)
        stop=threading.Event()
        def flush_loop():
            while not stop.wait(2):
                try:flush_outbox(home)
                except (OSError,ValueError,pymysql.MySQLError):pass
        worker=threading.Thread(target=flush_loop,daemon=True);worker.start()
        try:server.serve_forever(poll_interval=.2)
        finally:stop.set();server.server_close();worker.join(timeout=3)
        return
    if a.action=='stop':
        info=service_info(home)
        if not info:print('Service is not running');return
        req=Request(info['url']+'/api/stop',data=json.dumps({'instance':info['instance']}).encode(),
                    headers={'Authorization':'Bearer '+(home/'token').read_text(),'Content-Type':'application/json'})
        with urlopen(req,timeout=2) as response:print(response.read().decode())
        return
    if a.action=='flush':print(json.dumps(flush_outbox(home)));return
    rec=Recorder(home,getattr(a,'run_id',None))
    if a.action=='begin':
        attrs=json.loads(a.attributes)
        if a.actor:attrs['actor']=a.actor
        rec.run_id=str(uuid.uuid4());rec.emit(a.name,'run.start',attributes=attrs)
        temporary=home/('active-'+str(uuid.uuid4())+'.tmp');temporary.write_text(json.dumps({'run_id':rec.run_id,'name':a.name})+'\n');temporary.replace(home/'active.json')
        print(rec.run_id)
    elif a.action=='end':
        rec.emit('session','run.end',status=a.status)
        active=home/'active.json'
        if active.exists() and json.loads(active.read_text())['run_id']==rec.run_id:active.unlink()
        print(rec.run_id)
    elif a.action=='emit':print(json.dumps(rec.emit(a.name,attributes=json.loads(a.attributes),measurements=json.loads(a.measurements))))
    elif a.action=='span-start':print(rec.start(a.name,a.category,json.loads(a.attributes))[0])
    elif a.action=='span-end':
        rows=rec.store.events(run_id=rec.run_id,kind='span.start',limit=100001)
        start=next((e for e in rows if e['span_id']==a.span_id),None)
        if start is None:p.error('No matching span start in this run; check run ID or flush pending events')
        elapsed=(timestamp(now())-timestamp(start['at'])).total_seconds()
        attrs=json.loads(a.attributes)|{'duration_clock':'UTC wall clock across CLI calls'}
        print(json.dumps(rec.emit(start['name'],'span.end',span_id=a.span_id,status=a.status,elapsed_seconds=elapsed,attributes=attrs)))
    elif a.action=='summary':print(json.dumps(summarize(rec.store.events(run_id=None if a.all_sessions else rec.run_id,limit=100001),tuple(a.group_by.split(',')),name_filter=a.name,where=json.loads(a.where),all_sessions=a.all_sessions),indent=2))
    elif a.action=='export':
        after=0
        with a.output.open('w',encoding='utf-8',newline='') as stream:
            writer=csv.writer(stream) if a.format=='csv' else None
            if writer:writer.writerow(['seq','at','kind','name','run_id','span_id','elapsed_seconds','status','attributes_json','measurements_json'])
            while True:
                rows=rec.store.events(run_id=None if a.all_sessions else rec.run_id,after=after,limit=10000)
                if not rows:break
                for r in rows:
                    if writer:writer.writerow([r.get(k,'') for k in ['seq','at','kind','name','run_id','span_id','elapsed_seconds','status']]+[json.dumps(r['attributes']),json.dumps(r['measurements'])])
                    else:stream.write(json.dumps(r)+'\n')
                after=rows[-1]['seq']
        print(a.output)
    elif a.action=='run':
        command=a.command[1:] if a.command and a.command[0]=='--' else a.command
        if not command:p.error('Explicit command required')
        handle=rec.start(a.name,a.category,command_metadata(command))
        env=os.environ.copy();env.update(KFR_EVENT_HOME=str(home.resolve()),KFR_EVENT_RUN_ID=rec.run_id,KFR_EVENT_PARENT_ID=handle[0],MOTION_EVENT_HOME=str(home.resolve()),MOTION_EVENT_RUN_ID=rec.run_id,MOTION_EVENT_PARENT_ID=handle[0])
        status='ok';code=127
        try:
            code=subprocess.run(command,env=env,timeout=a.timeout).returncode
            if code:status='failed'
        except subprocess.TimeoutExpired:status='timeout';code=124
        except OSError:status='failed';code=127
        except KeyboardInterrupt:status='cancelled';code=130
        finally:rec.end(a.name,handle,status,{'exit_code':code})
        raise SystemExit(code)


if __name__=='__main__':main()
