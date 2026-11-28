"""Durable preparation checklist/notes, separate from manufacturing approval."""
from pathlib import Path
import contextlib,datetime,hashlib,json,re,sqlite3,uuid
from .tasks import Conflict


#: The release-preparation steps when the review policy names none (``page.release_steps``).
#: Neutral on purpose: no supplier, product feature or project artefact is named here; a project
#: that needs those writes its own list into its policy.
DEFAULT_STEPS = (
    'Review component ratings, tolerances and packages',
    'Review exact parts, consolidation and dated sourcing',
    'Review remaining routing, DRC and population conflicts',
    'Review orientation, markings, 3D models, fiducials and mounting exclusions',
    'Review the Fusion validation and same-version export loop',
    'Review purchasing files, external dependencies and prototype test requirements',
)


def schema(context=None):
    """The checklist's steps -- the context's ``release_steps`` (from the policy) or
    ``DEFAULT_STEPS`` -- and their hash. The hash is part of the checklist key, so a reworded
    list starts a new checklist; answers given to other wording are kept, never carried over."""
    steps = list((context or {}).get('release_steps') or DEFAULT_STEPS)
    if not steps or not all(isinstance(v, str) and v.strip() for v in steps):raise ValueError('Invalid checklist schema')
    digest=hashlib.sha256(json.dumps(steps,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return dict(sha256=digest,steps=steps)


def descriptor(payload):
    context=payload['context'];inputs=context['inputs'];shape=schema(context)
    binding={name:inputs[name]['sha256'] for name in ('board','schematic')}
    if any(not re.fullmatch('[0-9a-f]{64}',v) for v in binding.values()):raise ValueError('Checklist needs exact CAD hashes')
    key=hashlib.sha256(json.dumps([binding,shape['sha256']],sort_keys=True).encode()).hexdigest()
    return dict(key=key,source_id=context.get('source_id',context.get('review_id')),fingerprint=context['fingerprint'],binding=binding,schema=shape,manufacturing_approved=False)


class ChecklistStore:
    def __init__(self,path):
        self.path=Path(path)
        with contextlib.closing(sqlite3.connect(self.path)) as db,db:
            db.executescript('''CREATE TABLE IF NOT EXISTS review_checklists(key TEXT PRIMARY KEY,context TEXT NOT NULL,value TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS checklist_events(id INTEGER PRIMARY KEY,key TEXT NOT NULL,context TEXT NOT NULL,payload TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS page_action_events(id INTEGER PRIMARY KEY,context TEXT NOT NULL,payload TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS review_activity_publications(id INTEGER PRIMARY KEY,preparation TEXT NOT NULL,cursor TEXT NOT NULL,report TEXT NOT NULL,created_at TEXT NOT NULL);''')
    @staticmethod
    def get_from(db,desc):
        row=db.execute('SELECT value,revision,updated_at FROM review_checklists WHERE key=?',(desc['key'],)).fetchone()
        value=json.loads(row[0]) if row else dict(checks=[False]*len(desc['schema']['steps']),reviewer='',notes='')
        return dict(key=desc['key'],value=value,revision=row[1] if row else 0,updated_at=row[2] if row else None,manufacturing_approved=False)
    def get(self,desc):
        with contextlib.closing(sqlite3.connect(self.path)) as db:return self.get_from(db,desc)
    def save(self,desc,data,*,current=None):
        if not isinstance(data,dict) or set(data)!={'key','expected_revision','changes'} or data['key']!=desc['key']:raise ValueError('Checklist source changed; reload the review')
        revision=data['expected_revision'];changes=data['changes']
        if type(revision) is not int or revision<0 or not isinstance(changes,dict) or not changes or set(changes)-{'checks','reviewer','notes'}:raise ValueError('Invalid checklist update')
        for key,value in changes.items():
            if key=='checks':
                if not isinstance(value,list) or len(value)!=len(desc['schema']['steps']) or any(type(v) is not bool for v in value):raise ValueError('Invalid checklist answers')
            elif not isinstance(value,str) or len(value)>(200 if key=='reviewer' else 20000):raise ValueError('Review text is too long')
        with contextlib.closing(sqlite3.connect(self.path,timeout=10)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if current is not None and (current() or {}).get('key')!=desc['key']:raise ValueError('Checklist source changed; reload the current review')
            old=self.get_from(db,desc)
            if old['revision']!=revision:raise Conflict(old)
            value=dict(old['value'],**changes)
            if value==old['value']:return old
            now=datetime.datetime.now(datetime.timezone.utc).isoformat();next_revision=revision+1
            db.execute('INSERT INTO review_checklists VALUES (?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET context=excluded.context,value=excluded.value,revision=excluded.revision,updated_at=excluded.updated_at',(desc['key'],json.dumps(desc),json.dumps(value),next_revision,now))
            payload=dict(before=old['value'],after=value,changed_fields=[k for k in changes if old['value'][k]!=value[k]],revision=next_revision,actor='reviewer')
            db.execute('INSERT INTO checklist_events(key,context,payload,updated_at) VALUES (?,?,?,?)',(desc['key'],json.dumps(desc),json.dumps(payload),now))
            return dict(key=desc['key'],value=value,revision=next_revision,updated_at=now,manufacturing_approved=False)
    def run_action(self,context,action,data,run):
        request_id=uuid.uuid4().hex
        self.action(context,action,dict(request_id=request_id,status='requested',request=data))
        try:
            result=run()
        except Exception as error:
            self.action(context,action,dict(request_id=request_id,status='failed',error=str(error)))
            raise
        self.action(context,action,dict(request_id=request_id,status='accepted',result=result))
        return result
    def action(self,context,action,data):
        now=datetime.datetime.now(datetime.timezone.utc).isoformat()
        with contextlib.closing(sqlite3.connect(self.path)) as db,db:
            db.execute('INSERT INTO page_action_events(context,payload,updated_at) VALUES (?,?,?)',(json.dumps(context),json.dumps(dict(action=action,data=data,actor='reviewer')),now))


def attach(page,payload):
    if 'preparation-data' not in page:return page
    data=json.dumps(descriptor(payload),ensure_ascii=False).replace('<',r'\u003c')
    script=(Path(__file__).with_name('assets') / 'review_checklist_sync.js').read_text(encoding='utf-8')
    block='<script>window.REVIEW_CHECKLIST_CONFIG='+data+';</script><script>'+script+'</script>'
    # The protocol-export JavaScript contains literal HTML closing tags. The
    # renderer also permits an omitted body end tag, so anchor to document end.
    end=re.search(r'</(?:body|html)>\s*(?:</html>\s*)?\Z',page,re.I)
    if not end:raise ValueError('Review document has no final closing element')
    return page[:end.start()]+block+page[end.start():]
