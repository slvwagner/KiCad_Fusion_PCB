"""Persistent local review chat using Codex exec, with explicit owned session IDs.

The server owns command, workspace and sandbox configuration. Browser messages
are stdin, never shell commands. One turn runs at a time per provider; reloading
the page does not interrupt it. This creates a separate conversation, never
implicitly resumes an editor thread or uses --last. Providers share a small run
interface so another agent can join the same selector without sharing history.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager


class ChatBusy(ValueError):
    pass


class CodexProvider:
    name='codex'
    title='Codex'

    supports_images=True

    def __init__(self,command,workspace,sandbox='read-only',state_home=None,project_root=None,windows_sandbox=None):
        if not isinstance(command,list) or not command or not all(isinstance(s,str) and s for s in command):
            raise ValueError('Codex command must be an explicit argv list')
        if sandbox not in ('read-only','workspace-write'):raise ValueError('Unsupported chat sandbox')
        self.command=list(command);self.workspace=Path(workspace).resolve();self.sandbox=sandbox
        if not self.workspace.is_dir():raise ValueError('Chat workspace does not exist')
        if state_home is None:raise ValueError('An explicit project-local Codex state directory is required')
        self.state_home=Path(state_home).resolve();self.state_home.mkdir(parents=True,exist_ok=True)
        self.project_root=Path(project_root).resolve() if project_root else None
        if windows_sandbox not in (None,'mxc','elevated','unelevated'):raise ValueError('Unsupported Windows sandbox')
        self.windows_sandbox=windows_sandbox

    def argv(self,session,images=()):
        args=[*self.command,
              '-c','approval_policy="never"',
              '-c','cli_auth_credentials_store="keyring"',
              '-c','sqlite_home='+json.dumps(str(self.state_home/'sqlite')),
              '-c','log_dir='+json.dumps(str(self.state_home/'logs'))]
        if self.windows_sandbox:args+=['-c','windows.sandbox='+json.dumps(self.windows_sandbox)]
        args+=['exec','--sandbox',self.sandbox,'--cd',str(self.workspace)]
        if self.project_root and self.sandbox=='workspace-write':args+=['--add-dir',str(self.project_root)]
        if session:
            if str(uuid.UUID(session))!=session:raise ValueError('Invalid owned Codex session ID')
            args+=['resume',session]
        for path in images:args+=['--image',str(path)]
        return args+['--json','--color','never','-'] if not session else args+['--json','-']

    def runtime_environment(self):
        from .chat_runtime import environment
        return environment(self.state_home, self.project_root)

    def run(self,message,session,emit,cancel,images=()):
        options=dict(cwd=self.workspace,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',shell=False,
                     env=self.runtime_environment())
        if os.name=='nt':options['creationflags']=subprocess.CREATE_NO_WINDOW
        proc=subprocess.Popen(self.argv(session,images),**options)
        errors=[];completed=False;found=session;failure=None
        def stderr():
            for line in proc.stderr:
                errors.append(line)
                if len(errors)>30:errors.pop(0)
        threading.Thread(target=stderr,daemon=True).start()
        def stop():
            while proc.poll() is None:
                if cancel.wait(.1):
                    from .chat_process import terminate_chat_process
                    warning=terminate_chat_process(proc)
                    if warning:emit('activity',warning)
                    return
        watcher=threading.Thread(target=stop,daemon=True);watcher.start()
        try:
            proc.stdin.write(message);proc.stdin.close()
            for line in proc.stdout:
                try:event=json.loads(line)
                except ValueError:continue
                kind=event.get('type')
                if kind=='thread.started':
                    value=event.get('thread_id');uuid.UUID(value)
                    if session and value!=session:raise ValueError('Codex resumed a different thread')
                    found=value;emit('session',value)
                elif kind=='item.completed':
                    item=event.get('item',{});typ=item.get('type')
                    if typ=='agent_message':emit('assistant',item.get('text',''))
                    elif typ=='command_execution':emit('activity','Command completed (exit '+str(item.get('exit_code'))+')')
                    elif typ in ('file_change','mcp_tool_call','web_search'):emit('activity',typ.replace('_',' '))
                elif kind=='item.started':emit('activity',event.get('item',{}).get('type','Working').replace('_',' '))
                elif kind=='turn.completed':completed=True
                elif kind in ('turn.failed','error'):
                    error=event.get('error',{});failure=error.get('message') if isinstance(error,dict) else str(error)
                    failure=failure or event.get('message') or 'Codex turn failed'
            code=proc.wait()
            if cancel.is_set():raise InterruptedError('Stopped by the reviewer')
            if failure or code or not completed or not found:
                raise RuntimeError(failure or ('Codex exited '+str(code)+': '+''.join(errors)[-2000:]) or 'Incomplete Codex turn')
            return found
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
            proc.stdout.close();proc.stderr.close()


class ChatService:
    """Durable transcript and per-provider ownership; API clients choose no paths."""
    def __init__(self,path,providers,project_root=None):
        self.path=Path(path).resolve();self.path.parent.mkdir(parents=True,exist_ok=True)
        self.project_root=Path(project_root).resolve() if project_root else self.path.parent
        self.providers={p.name:p for p in providers};self.lock=threading.RLock();self.running={};self.pending={};self.partial={}
        # queued messages run one after another as each turn ends; a reviewer's Stop pauses that
        self.paused=set(self.providers)
        if len(self.providers)!=len(providers):raise ValueError('Duplicate chat provider')
        self._owner=open(str(self.path)+'.lock','a+b');self._owner.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                if self._owner.read(1)==b'':self._owner.write(b'0');self._owner.flush()
                self._owner.seek(0);msvcrt.locking(self._owner.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self._owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self._owner.close();raise ValueError('Chat storage is already owned by another server')
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS conversations(provider TEXT PRIMARY KEY, session TEXT, state TEXT NOT NULL, error TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, provider TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL, created REAL NOT NULL)')
            db.execute("CREATE TABLE IF NOT EXISTS queue(id INTEGER PRIMARY KEY, provider TEXT NOT NULL, text TEXT NOT NULL, images TEXT NOT NULL DEFAULT '[]', priority INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL)")
            if 'images' not in {r[1] for r in db.execute('PRAGMA table_info(messages)')}:
                db.execute("ALTER TABLE messages ADD COLUMN images TEXT NOT NULL DEFAULT '[]'")
            db.execute("UPDATE conversations SET state='interrupted',error='Previous server stopped during this turn; inspect the transcript before sending again' WHERE state='working'")
            for name in self.providers:db.execute("INSERT OR IGNORE INTO conversations VALUES(?,NULL,'idle',NULL)",(name,))

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def _provider(self,name):
        if name not in self.providers:raise ValueError('Chat provider is not configured')
        return self.providers[name]

    def status(self,name):
        provider=self._provider(name)
        with self.lock,self.db() as db:
            row=dict(db.execute('SELECT * FROM conversations WHERE provider=?',(name,)).fetchone())
            rows=db.execute('SELECT * FROM messages WHERE provider=? ORDER BY id DESC LIMIT 500',(name,)).fetchall()
        with self.lock:
            pending=[dict(item['public']) for item in self.pending.get(name,{}).values()]
            partial=self.partial.get(name,'')
        with self.lock,self.db() as db:
            queued=[dict(id=r['id'],text=r['text'],images=json.loads(r['images']),first=bool(r['priority']))
                    for r in db.execute('SELECT * FROM queue WHERE provider=? ORDER BY priority DESC,id',(name,))]
        with self.lock:paused=name in self.paused and bool(queued) and name not in self.running
        return dict(row,title=provider.title,messages=[dict(dict(r),images=json.loads(r['images'])) for r in reversed(rows)],pending=pending,partial=partial,
                    queue=queued,queue_paused=paused,
                    sandbox='requested: '+getattr(provider,'sandbox','provider-managed'),separate_conversation=True,
                    mode=getattr(provider,'permission_mode',None),modes=dict(getattr(provider,'modes',{}) or {}))

    def catalog(self):return [dict(id=p.name,title=p.title) for p in self.providers.values()]

    def selected_provider(self):
        with self.lock,self.db() as db:
            row=db.execute("SELECT value FROM preferences WHERE key='selected_provider'").fetchone()
        return row[0] if row and row[0] in self.providers else next(iter(self.providers),None)

    def select_provider(self,name):
        self._provider(name)
        with self.lock,self.db() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES('selected_provider',?)",(name,))
        return self.status(name)

    def send(self,name,text,images=None,delivery=None):
        """Send ``text`` to the agent. While it works: ``delivery='queue'`` adds the message to
        its queue (sent when the turn ends, in order); ``'now'`` puts it first and stops the
        current turn, so it is sent next; nothing (the earlier API) refuses with ChatBusy."""
        provider=self._provider(name)
        if delivery not in (None,'queue','now'):raise ValueError('Delivery is queue or now')
        from .chat_images import resolve_images
        images=[] if images is None else images
        paths=resolve_images(self.project_root,images)
        if paths and not getattr(provider,'supports_images',False):raise ValueError('This provider does not support screenshot input')
        if paths and isinstance(text,str) and not text.strip():text='Please review the attached screenshot(s).'
        if not isinstance(text,str) or not text.strip() or len(text)>32000:raise ValueError('Message must contain 1 to 32000 characters')
        with self.lock:
            if name in self.running:
                if delivery is None:raise ChatBusy('This agent is still working; wait or stop the turn')
                with self.db() as db:
                    db.execute('INSERT INTO queue(provider,text,images,priority,created) VALUES(?,?,?,?,?)',
                               (name,text,json.dumps(images),1 if delivery=='now' else 0,time.time()))
                self.paused.discard(name)
                if delivery=='now':self.running[name].set()
                return self.status(name)
            self.paused.discard(name)
            return self._start(provider,text,images)

    def _start(self,provider,text,images,queue_id=None):
        """Commit queue-to-transcript handoff before letting the worker run.

        A failure to create/start the worker rolls back the transcript and queue
        together. The worker waits for commit, so it cannot act on rolled-back input.
        """
        name=provider.name
        with self.lock:
            cancel=threading.Event();ready=threading.Event();committed=False
            def begin():
                ready.wait()
                if committed:self._turn(provider,text,session,cancel,images)
            try:
                with self.db() as db:
                    session=db.execute('SELECT session FROM conversations WHERE provider=?',(name,)).fetchone()[0]
                    db.execute("UPDATE conversations SET state='working',error=NULL WHERE provider=?",(name,))
                    db.execute('INSERT INTO messages(provider,role,text,created,images) VALUES(?,?,?,?,?)',
                               (name,'user',text,time.time(),json.dumps(images)))
                    if queue_id is not None:
                        if db.execute('DELETE FROM queue WHERE provider=? AND id=?',(name,queue_id)).rowcount!=1:
                            raise ChatBusy('This queued message was already sent or removed')
                    self.running[name]=cancel
                    thread=threading.Thread(target=begin,daemon=True)
                    thread.start()
                committed=True
            except Exception:
                self.running.pop(name,None)
                raise
            finally:
                ready.set()
        return self.status(name)

    def _turn(self,provider,text,session,cancel,images=()):
        name=provider.name
        def emit(role,body):
            if role=='partial':
                with self.lock:self.partial[name]=str(body)[-32000:]
                return
            if role=='assistant':
                with self.lock:self.partial.pop(name,None)
            with self.lock,self.db() as db:
                if role=='session':db.execute('UPDATE conversations SET session=? WHERE provider=?',(body,name))
                elif body:db.execute('INSERT INTO messages(provider,role,text,created) VALUES(?,?,?,?)',(name,role,str(body)[:32000],time.time()))
        try:
            from .chat_images import resolve_images
            paths=resolve_images(self.project_root,list(images))
            options={'images':paths} if paths else {}
            if session is None and getattr(provider,'project_root',None):
                text='Project data: '+str(provider.project_root)+'\nReusable code belongs in: '+str(provider.workspace)+'\nRead current project files before advising changes.\n\n'+text
            if getattr(provider,'interactive',False):
                session=provider.run(text,session,emit,cancel,ask=lambda request:self._ask(name,request,cancel),**options)
            else:session=provider.run(text,session,emit,cancel,**options)
            with self.lock,self.db() as db:db.execute("UPDATE conversations SET session=?,state='idle',error=NULL WHERE provider=?",(session,name))
        except Exception as error:
            with self.lock,self.db() as db:
                db.execute('UPDATE conversations SET state=?,error=? WHERE provider=?',('stopped' if cancel.is_set() else 'failed',str(error)[:4000],name))
        finally:
            with self.lock:
                self.running.pop(name,None);self.partial.pop(name,None)
                for item in self.pending.pop(name,{}).values():item['answer']={'decision':'deny'};item['event'].set()
            self._dispatch(name)

    def _dispatch(self,name):
        """Start the next queued message when the agent is idle and its queue is not paused."""
        with self.lock:
            if name in self.running or name in self.paused:return
            with self.db() as db:
                row=db.execute('SELECT * FROM queue WHERE provider=? ORDER BY priority DESC,id LIMIT 1',(name,)).fetchone()
                if row is None:return
            try:self._start(self.providers[name],row['text'],json.loads(row['images']),queue_id=row['id'])
            except Exception as error:
                self.paused.add(name)
                with self.db() as db:
                    db.execute('UPDATE conversations SET state=?,error=? WHERE provider=?',('failed','Queued message could not start: '+str(error)[:3000],name))

    def queue_remove(self,name,item):
        self._provider(name)
        with self.lock,self.db() as db:
            if db.execute('DELETE FROM queue WHERE provider=? AND id=?',(name,int(item))).rowcount!=1:
                raise ChatBusy('This queued message was already sent or removed')
        return self.status(name)

    def queue_run(self,name):
        """Resume a paused queue: the next message starts when the agent is idle."""
        self._provider(name)
        with self.lock:self.paused.discard(name)
        self._dispatch(name)
        return self.status(name)

    def _ask(self,name,public,cancel):
        """Block the provider's turn until the reviewer answers a permission request on the page."""
        event=threading.Event();item={'public':public,'event':event,'answer':None}
        with self.lock:self.pending.setdefault(name,{})[public['request_id']]=item
        while not event.wait(.2):
            if cancel.is_set():
                with self.lock:self.pending.get(name,{}).pop(public['request_id'],None)
                return {'decision':'deny','message':'Stopped by the reviewer'}
        return item['answer']

    def answer(self,name,request_id,decision,suggestion=None):
        self._provider(name)
        if decision not in ('allow_once','allow_project','allow_always','deny'):raise ValueError('Decision is allow_once, allow_project or deny')
        with self.lock:
            item=self.pending.get(name,{}).pop(request_id,None)
            if item is None:raise ChatBusy('This request was already answered or withdrawn')
            if decision=='allow_project' and not item['public'].get('always'):
                self.pending[name][request_id]=item;raise ValueError('This request offers no project rule')
            if decision=='allow_always':
                count=len(item['public'].get('suggestions') or [])
                if not isinstance(suggestion,int) or isinstance(suggestion,bool) or not 0<=suggestion<count:
                    self.pending[name][request_id]=item;raise ValueError('Choose one of the offered suggestions')
            item['answer']={'decision':decision,'suggestion':suggestion};item['event'].set()
        with self.lock,self.db() as db:
            label={'allow_once':'Allowed once','allow_project':'Always allowed in this project ('+', '.join(item['public'].get('always') or [])+')','allow_always':'Allowed always','deny':'Denied'}[decision]
            db.execute('INSERT INTO messages(provider,role,text,created) VALUES(?,?,?,?)',
                       (name,'activity',label+': '+str(item['public'].get('summary') or item['public'].get('tool_name')),time.time()))
        return self.status(name)

    def set_mode(self,name,mode):
        provider=self._provider(name)
        if not hasattr(provider,'set_mode'):raise ValueError('This agent has no permission modes')
        provider.set_mode(mode)
        with self.lock,self.db() as db:
            db.execute('INSERT INTO messages(provider,role,text,created) VALUES(?,?,?,?)',
                       (name,'activity','Permission mode set to '+provider.modes.get(mode,mode)+'; applies from the next message',time.time()))
        return self.status(name)

    def stop(self,name):
        self._provider(name)
        with self.lock:
            self.paused.add(name)          # a reviewer's Stop also holds the queue
            if name in self.running:self.running[name].set()
        return self.status(name)

    def reset(self,name):
        self._provider(name)
        with self.lock,self.db() as db:
            if name in self.running:raise ChatBusy('Stop the active turn before starting a new conversation')
            if db.execute('SELECT 1 FROM queue WHERE provider=? LIMIT 1',(name,)).fetchone():
                raise ChatBusy('Run or remove queued messages before starting a new conversation')
            db.execute("UPDATE conversations SET session=NULL,state='idle',error=NULL WHERE provider=?",(name,))
            db.execute('INSERT INTO messages(provider,role,text,created) VALUES(?,?,?,?)',
                       (name,'activity','New conversation started; earlier messages are retained as history only.',time.time()))
        return self.status(name)

    def close(self):
        with self.lock:
            # a closing server sends nothing more: queued messages stay for the next start
            self.paused.update(self.providers)
            for cancel in self.running.values():cancel.set()
        deadline=time.monotonic()+8
        while self.running and time.monotonic()<deadline:time.sleep(.05)
        self._owner.close()


def save_upload(root,name,data):
    """Save a file dropped into the chat under <project>/inbox/chat/; return its path and sha256.

    The stored name is the date, a counter and a sanitized form of the given name, so a
    browser cannot choose a path, overwrite a file or use a reserved device name."""
    import base64,hashlib,re
    if not isinstance(name,str) or not isinstance(data,str):raise ValueError('Upload needs a name and base64 data')
    try:blob=base64.b64decode(data,validate=True)
    except ValueError:raise ValueError('Upload data is not base64')
    if not 0<len(blob)<=8*1024*1024:raise ValueError('Upload must be 1 byte to 8 MB')
    stem=re.sub(r'[^A-Za-z0-9._-]+','_',Path(name.replace(chr(92),'/')).name).strip('._')[:80] or 'file'
    if stem.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*('COM%d'%i for i in range(10)),*('LPT%d'%i for i in range(10))}:stem='_'+stem
    folder=(Path(root).resolve()/'inbox'/'chat').resolve();folder.relative_to(Path(root).resolve());folder.mkdir(parents=True,exist_ok=True)
    day=time.strftime('%Y%m%d-%H%M%S')
    for counter in range(1000):
        target=folder/('%s-%03d-%s'%(day,counter,stem))
        try:
            with open(target,'xb') as handle:handle.write(blob)
            break
        except FileExistsError:continue
    else:raise ValueError('Too many uploads in one second')
    from .chat_images import image_type
    return dict(path=str(target),sha256=hashlib.sha256(blob).hexdigest(),size=len(blob),mime=image_type(blob))


def configured(root):
    """Server-side opt-in data; browser requests cannot configure executables."""
    root=Path(root).resolve();config=root/'review-chat.json'
    if not config.exists():return None
    data=json.loads(config.read_bytes())
    if set(data)-{'schema_version','workspace','command','sandbox','storage','codex_state','claude','ollama','hermes','windows_sandbox'} or data.get('schema_version')!=1:
        raise ValueError('Invalid review chat configuration')
    store=(root/data.get('storage','review/chat.sqlite3')).resolve();store.relative_to(root)
    providers=[]
    if 'command' in data:
        state=(root/data.get('codex_state','review/chat/codex')).resolve();state.relative_to(root)
        providers.append(CodexProvider(data['command'],data['workspace'],data.get('sandbox','read-only'),state,root,data.get('windows_sandbox')))
    if 'claude' in data:
        from .claude_chat import from_config
        providers.append(from_config(data['claude'],data.get('workspace'),root))
    if 'ollama' in data:
        from .ollama_chat import from_config as ollama_providers
        providers.extend(ollama_providers(data['ollama'],root))
    if 'hermes' in data:
        from .hermes_chat import from_config as hermes_providers
        providers.extend(hermes_providers(data['hermes'],data.get('workspace'),root))
    if not providers:raise ValueError('Review chat configuration names no provider')
    return ChatService(store,providers,root)


#: Where a machine keeps its chat launch settings, used to configure a new project's chat. The
#: executables are facts about this machine, not about any project, so they live here and never
#: in the repository; ``KFR_REVIEW_CHAT_TEMPLATE`` names another file.
CHAT_TEMPLATE_ENV = 'KFR_REVIEW_CHAT_TEMPLATE'
PLAYGROUND_PLACEHOLDER = '{playground}'


def template_path():
    named = os.environ.get(CHAT_TEMPLATE_ENV)
    return Path(named) if named else Path.home() / '.kfr' / 'review-chat.json'


def _check_configured(root):
    """Validate the configuration by building the service, then release it at once: the service
    holds the chat's lock file, which the server takes when it starts."""
    service = configured(root)
    if service is not None:
        service.close()


def _codex_home(root, data):
    home = (Path(root) / data.get('codex_state', 'review/chat/codex')).resolve()
    home.relative_to(Path(root).resolve())
    return home


def _codex_env(root, data):
    home = _codex_home(root, data)
    from .chat_runtime import environment
    return environment(home, root)


#: The credential store the page's Codex uses (CodexProvider.argv): the login lives in the OS
#: keyring, per project Codex home -- a new project starts signed out.
CODEX_CREDENTIALS = ['-c', 'cli_auth_credentials_store="keyring"']


def codex_login_status(root, data):
    """``(signed_in, detail)`` for the project's own Codex home, asked of Codex itself."""
    command = list(data['command']) + CODEX_CREDENTIALS + ['login', 'status']
    try:
        result = subprocess.run(command, cwd=data['workspace'], env=_codex_env(root, data), capture_output=True, text=True,
                                timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, 'login status could not be read: %s' % error
    text = (result.stdout + result.stderr).strip().splitlines()
    detail = text[-1] if text else 'no answer'
    return result.returncode == 0 and 'not logged in' not in detail.lower(), detail


def login(root):
    """Sign the project's own Codex home in (interactive: Codex opens the browser)."""
    root = Path(root).resolve()
    data = json.loads((root / 'review-chat.json').read_bytes())
    command = list(data['command']) + CODEX_CREDENTIALS + ['login']
    return subprocess.run(command, cwd=data['workspace'], env=_codex_env(root, data)).returncode


def readiness(root):
    """``(ok, problems, providers)``: whether the project's page chat can start -- a valid
    ``review-chat.json`` naming at least one provider whose executable exists."""
    root = Path(root).resolve()
    config = root / 'review-chat.json'
    if not config.is_file():
        return False, ['no review-chat.json in %s' % root], []
    try:
        data = json.loads(config.read_bytes())
        _check_configured(root)
    except (ValueError, OSError, KeyError, TypeError) as error:
        if 'already owned by another server' not in str(error):
            return False, ['review-chat.json cannot be used: %s' % error], []
        owned = True
    else:
        owned = False
    problems, providers = [], []
    if owned:
        problems.append('another review server already runs for this project (it owns the chat storage); '
                        'stop it first, one server per project')
    for name, command in (('codex', data.get('command')), ('claude', (data.get('claude') or {}).get('command'))):
        if command is None:
            continue
        executable = command[0] if isinstance(command, list) and command else None
        workspace = (data.get('claude') or {}).get('workspace', data.get('workspace')) if name == 'claude' else data.get('workspace')
        if executable and os.path.dirname(executable):
            found = (Path(workspace) / executable).is_file()
        else:
            found = bool(executable and shutil.which(executable))
        if not found:
            problems.append('%s executable not found: %s' % (name, command[0] if command else command))
            continue
        if name == 'codex':
            signed_in, detail = codex_login_status(root, data)
            if not signed_in:
                problems.append('Codex is not signed in for this project (%s); sign in once with: '
                                'python -m kicad_fusion.review.codex_chat login --root %s' % (detail, root))
                continue
        providers.append(name)
    if 'ollama' in data:
        from . import ollama_chat
        ready, missing = ollama_chat.readiness(data['ollama'])
        providers += ready
        problems += missing
    if 'hermes' in data:
        from . import hermes_chat
        ready, missing = hermes_chat.readiness(data['hermes'], data.get('workspace'))
        providers += ready
        problems += missing
    if not providers:
        problems.append('no chat provider can start')
    return not problems, problems, providers if not owned else []


def write_from_template(root):
    """Write ``<root>/review-chat.json`` from the machine's chat template, when the project has
    none: every ``{playground}`` in the template becomes this project's folder (so Claude's
    ``allow_edits_in`` names exactly this project). Returns the outcome; an existing file is never
    replaced, and no template is a reported outcome, not a guess."""
    root = Path(root).resolve()
    target = root / 'review-chat.json'
    if target.exists():
        return dict(written=False, reason='the project already has a review-chat.json')
    template = template_path()
    if not template.is_file():
        return dict(written=False, reason='no chat template at %s (or set %s); the page chat stays off until one exists'
                    % (template, CHAT_TEMPLATE_ENV))
    text = template.read_text(encoding='utf-8').replace(PLAYGROUND_PLACEHOLDER, root.as_posix())
    data = json.loads(text)
    if (data.get('claude') or {}).get('fork_from'):
        raise ValueError('the chat template names a fork_from session; a template is for every project, not one session')
    scratch = target.with_name(target.name + '.tmp')
    scratch.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    try:
        scratch.replace(target)
        _check_configured(root)
    except (ValueError, OSError, KeyError, TypeError) as error:
        target.unlink(missing_ok=True)
        raise ValueError('Chat template cannot be used: ' + str(error)) from error
    return dict(written=True, template=str(template))


def main(argv=None):
    import argparse, sys
    ap = argparse.ArgumentParser(description='Page chat: check whether it can start, or sign Codex in for a project')
    ap.add_argument('action', choices=('status', 'login', 'migrate-runtime'))
    ap.add_argument('--root', required=True)
    ap.add_argument('--archive', help='New recovery archive outside the project for migrate-runtime')
    a = ap.parse_args(argv)
    if a.action == 'migrate-runtime':
        if not a.archive: ap.error('migrate-runtime requires --archive')
        from .chat_runtime import migrate
        try: print(json.dumps(migrate(a.root, a.archive), indent=2)); return 0
        except (ValueError, OSError) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr); return 2
    if a.action == 'login':
        return login(a.root)
    ready, problems, providers = readiness(a.root)
    print(json.dumps(dict(ready=ready, providers=providers, problems=problems), indent=2))
    return 0 if ready else 6


if __name__ == '__main__':
    raise SystemExit(main())
