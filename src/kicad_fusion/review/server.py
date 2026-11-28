"""Serve a frozen review page and its linked files on loopback, with real downloads.

Only explicitly linked local resources are exposed. No directory listing and no
modification of frozen pages: every served byte is re-hashed against the bound
sha256 before it leaves, a changed or missing resource answers 409, and a saved
older review page answers 410 with a recovery link rather than a redirect that
could silently show a different design.  Task assignments use the store from
``tasks.py`` behind a CSRF token pinned to loopback.

The viewer's adjustment read-back (``/api/rotations``) is the one write outside
the task store: a reviewer's preview rotations post to the current review, are
bound to the sha256 of the *currently served* 3D model (a payload made against
another GLB is refused -- stale preview can never impersonate fresh intent),
and land as the trial-side ``rotations-posted.json`` plus an append-only log.

Ported from the predecessor repository's review server (``vendor/PROVENANCE.md``).
Generalized: the service name, alias allow-list and stale-page prefixes are
parameters, and the follow-pointer mode takes an explicit pointer path plus a
verify callback instead of importing a project's delivery module.
"""
import hashlib
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import quote, unquote, urlsplit, parse_qs

from .tasks import TaskStore, Conflict

ADJUSTMENTS_SCHEMA_VERSION = 1
ADJUSTMENTS_MAX_FAMILIES = 64

MODEL_ROTATIONS_SCHEMA_VERSION = 1
MODEL_ROTATIONS_MAX_TARGETS = 512
MODEL_ROTATION_SCOPES = ('family', 'instance')
MODEL_ROTATION_PIVOTS = ('pads', 'footprint')

TASK_API_VERSION = 3
DOWNLOAD_CONTRACT_VERSION = 1


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ('href', 'src'):
            if key in attrs:
                self.links.append((attrs[key], tag == 'a' and 'download' in attrs))


class ReviewFiles:
    """The closed world of one frozen review: page, linked files, reviews, aliases.

    ``stale_prefixes`` lists the root-relative folders whose *saved* review
    pages get the explicit 410 "superseded" answer instead of a bare 404.
    """

    def __init__(self, root, page, service='review-server', stale_prefixes=('releases/preparations/',)):
        self.root = Path(root).resolve()
        self.kicad = None
        self.checklist = None
        self.stale_prefixes = tuple(stale_prefixes)
        self.page = Path(page).resolve()
        self.page.relative_to(self.root)
        if self.page.suffix.lower() != '.html':
            raise ValueError('The review entry must be HTML')
        self.files = {}
        self.downloads = set()
        self.reviews = {}
        self.primary_review = None
        self.aliases = {}
        self.parent_review = None
        pending = [self.page]
        while pending:
            path = pending.pop()
            if not (self.root / path.relative_to(self.root)).resolve() == path:
                raise ValueError('Resource escapes the review root: ' + str(path))
            key = path.relative_to(self.root).as_posix()
            if key in self.files:
                continue
            data = path.read_bytes()
            self.files[key] = {'path': path, 'sha256': hashlib.sha256(data).hexdigest()}
            if path.suffix.lower() not in ('.html', '.htm'):
                continue
            text = data.decode('utf-8')
            checklist_match = re.search(r'window\.REVIEW_CHECKLIST_CONFIG\s*=\s*(\{.*?\});', text, re.S)
            if checklist_match and path == self.page:
                self.checklist = json.loads(checklist_match.group(1))
            # The findings report is embedded per page contract. A mismatch
            # here silenced the whole task API: the former pattern pinned the
            # exact bytes '<script>const FINDING_REVIEW=..;' while the page
            # emits 'const FINDING_REVIEW = ..;' with spaces inside a shared
            # DATA/FINDING_REVIEW script block -- never matched, reviews
            # stayed empty, every /api/tasks call 404'd ("Assignment
            # unavailable" forever on a served page, measured 2026-11-01).
            # Parse by content: any script block that assigns the blob.
            for m in re.finditer(
                    r'<script>((?:(?!</script>).)*?)</script>', text, re.S):
                # the page-side KiCad package const rides its own script
                # block; check it BEFORE the tasks short-circuit below
                kicad = re.search(r'window\.KICAD_REVIEW\s*=\s*(\{.*?\})\s*;',
                                  m.group(1), re.S)
                if kicad:
                    try:
                        self.kicad = json.loads(kicad.group(1).replace(r'<\/', '</'))
                    except ValueError as error:
                        raise ValueError('The page KiCad package failed to '
                                         'parse; refusing to guess its identity: '
                                         + str(error))
                assign = re.search(
                    r'(?:const\s+)(FINDING_REVIEW|COMPONENT_REVIEW)\s*='
                    r'\s*(null|\{.*?\})\s*;', m.group(1), re.S)
                if not assign:
                    continue
                if assign.group(2) == 'null':
                    continue
                try:
                    report = json.loads(assign.group(2).replace(
                        r'<\/', '</'))
                except ValueError:
                    # Strict on the PRIMARY (FINDING_REVIEW): it binds the
                    # review identities, and guessing there is the dead wire.
                    # The COMPONENT_REVIEW is a secondary surface the chain
                    # never binds to -- a malformed one is a dead component
                    # queue, never a license to brick the whole page parse.
                    # Measured 2026-11-02: the legacy component const was a
                    # JS object literal (unquoted keys), and its parse refusal
                    # aborted every refresh/serve/status of that generation.
                    if assign.group(1) == 'FINDING_REVIEW':
                        raise ValueError(
                            'A page %s assignment failed to parse; '
                            'the task API refuses to guess the review identity'
                            % assign.group(1))
                    continue
                if report.get('review_id'):
                    self.reviews[report['review_id']] = report
                    if path == self.page and assign.group(1) == 'FINDING_REVIEW':
                        self.primary_review = report
            parser = Links()
            parser.feed(text)
            for href, download in parser.links:
                url = urlsplit(href)
                if url.scheme or url.netloc or not url.path:
                    continue
                if url.path.startswith('/') or '\\' in url.path:
                    raise ValueError('Expected portable relative resource: ' + href)
                target = (path.parent / unquote(url.path)).resolve()
                target_key = target.relative_to(self.root).as_posix()
                if download:
                    self.downloads.add(target_key)
                pending.append(target)
        self.page_key = self.page.relative_to(self.root).as_posix()
        self.health = {'service': service, 'page': self.page_key,
                       'page_sha256': self.files[self.page_key]['sha256'],
                       'downloads': len(self.downloads), 'resources': len(self.files),
                       'task_api_version': TASK_API_VERSION,
                       'download_contract_version': DOWNLOAD_CONTRACT_VERSION,
                       'download_hashes': {key: self.files[key]['sha256'] for key in sorted(self.downloads)},
                       'review_pages': sorted(key for key, record in self.files.items()
                                              if record['path'].suffix.lower() in ('.html', '.htm'))}
        # A page cannot carry its own hash; every served page reads it here.
        self.health['page_hashes'] = {key: self.files[key]['sha256']
                                      for key in self.health['review_pages']}


class FollowPointerFiles:
    """Resolve the frozen review from an atomically published pointer record.

    ``pointer`` is the path of the pointer JSON (read on every snapshot and
    re-verified on change); ``verify(root, pointer_dict)`` must raise if the
    pointer's bound hashes no longer match the files -- the server then refuses
    to serve anything (503), never a stale or substituted page.
    """

    def __init__(self, root, pointer, verify, mode='review', service='review-server',
                 stale_prefixes=('releases/preparations/',), alias_names=('review.html', 'board-review.html')):
        if mode not in ('board', 'review'):
            raise ValueError('Unknown review mode')
        self.root = Path(root).resolve()
        self.pointer = Path(pointer)
        self.verify = verify
        self.mode = mode
        self.service = service
        self.stale_prefixes = tuple(stale_prefixes)
        self.alias_names = tuple(alias_names)
        self.lock = threading.Lock()
        self.pinned = None
        self.cached = None
        self.snapshot()

    def _resolve(self, value):
        path = (self.root / value).resolve()
        path.relative_to(self.root)
        return path

    def snapshot(self):
        with self.lock:
            raw = self.pointer.read_bytes()
            if raw != self.pinned:
                pointer = json.loads(raw)
                if pointer.get('delivery_contract_version') != 1:
                    raise ValueError('Current pointer was not published by the authoritative delivery workflow')
                self.verify(self.root, pointer)
                key = 'board_review_page' if self.mode == 'board' else 'review_page'
                candidate = ReviewFiles(self.root, self._resolve(pointer[key]),
                                        service=self.service, stale_prefixes=self.stale_prefixes)
                if pointer.get('review_parent'):
                    parent = pointer['review_parent']
                    parent_path = self._resolve(parent['path'])
                    if hashlib.sha256(parent_path.read_bytes()).hexdigest() != parent['sha256']:
                        raise ValueError('Review parent changed')
                    candidate.parent_review = json.loads(parent_path.read_bytes())
                for alias in pointer.get('review_aliases', []):
                    alias_path = self._resolve(alias)
                    if alias_path.name not in self.alias_names or '..' in Path(alias).parts \
                            or not any(alias.startswith(p) for p in self.stale_prefixes):
                        raise ValueError('Invalid review alias')
                    candidate.aliases[alias] = candidate.page_key
                candidate.health['review_aliases'] = dict(candidate.aliases)
                candidate.health.update(
                    follow_current=self.mode,
                    source_id=pointer.get('source_id'),
                    delivery_manifest_sha256=pointer.get('delivery_manifest_sha256'))
                self.cached = candidate
                self.pinned = raw
            return self.cached

    @property
    def health(self):
        return self.snapshot().health

    @property
    def page(self):
        return self.snapshot().page


def make_server(files, port=8770, task_store=None, chat_service=None, *, allow_no_chat=False):
    if task_store is None:
        raise ValueError('An explicit TaskStore path is required; a shared queue is never implicit')
    store = task_store
    from .checklist import ChecklistStore
    checklist_store = ChecklistStore(store.path)
    provider = files
    initial = provider.snapshot() if hasattr(provider, 'snapshot') else provider
    for report in initial.reviews.values():
        store.register(report)
        # The successor chain is the entry page's FINDING_REVIEW chain,
        # never a component or linked schematic surface. The
        # component review registering as head was the measured failure that
        # 409'd every assignment until the edge was repaired by hand.
        primary = initial.primary_review
        if initial.parent_review and report is primary:
            store.register_successor_from(initial.parent_review, report)
    registered = set(initial.reviews)
    registration_lock = threading.Lock()
    token = secrets.token_urlsafe(32)
    from .readback_service import ReadbackService
    readback_service = ReadbackService(initial.root)
    from .return_jobs import ReturnJobs
    return_jobs = ReturnJobs(initial.root)
    from .codex_chat import configured, ChatBusy
    chat = chat_service
    if chat is None:
        try:
            chat = configured(initial.root)
        except (ValueError, OSError, KeyError, TypeError) as error:
            if not allow_no_chat:
                raise
            import warnings
            warnings.warn('Review served without chat: ' + str(error), RuntimeWarning, stacklevel=2)

    def kicad_available():
        from . import kicad_review
        return kicad_review.executable() is not None

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, data, content_type='text/plain; charset=utf-8', **headers):
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for key, value in headers.items():
                self.send_header(key.replace('_', '-'), value)
            self.end_headers()
            if self.command != 'HEAD':
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def current(self):
            current = provider.snapshot() if hasattr(provider, 'snapshot') else provider
            with registration_lock:
                # Only the entry page's FINDING_REVIEW joins this chain;
                # component and linked schematic queues keep their identities.
                primary = (current.primary_review or {}).get('review_id')
                for key, report in current.reviews.items():
                    if key not in registered:
                        store.register(report)
                        if current.parent_review and key == primary:
                            store.register_successor_from(current.parent_review,
                                                          report)
                        registered.add(key)
            return current

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            allowed_hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            if self.headers.get('Host') not in allowed_hosts:
                return self.reply(403, b'Local host required')
            origin = self.headers.get('Origin')
            if origin and origin not in {'http://' + host for host in allowed_hosts}:
                return self.reply(403, b'Local origin required')
            try:
                files = self.current()
            except (OSError, ValueError, KeyError):
                return self.reply(503, b'Current delivery failed verification; no replacement files served')
            request = urlsplit(self.path)
            if request.scheme or request.netloc:
                return self.reply(400, b'Invalid request')
            key = unquote(request.path).lstrip('/')
            if not key:
                return self.reply(302, b'', Location='/' + quote(files.page_key, safe='/'))
            if key == 'health':
                return self.reply(200, json.dumps(files.health).encode(), 'application/json')
            if key == 'api/returns':
                return self.reply(200, json.dumps(dict(return_jobs.status(), csrf_token=token)).encode(), 'application/json')
            if key == 'api/agent-chat':
                query=parse_qs(request.query);page_key=query.get('page',[files.page_key])[0]
                if page_key not in files.health['page_hashes']:
                    return self.reply(409,b'Review changed; reload the page')
                response=dict(available=chat is not None,providers=chat.catalog() if chat else [],
                              selected_provider=chat.selected_provider() if chat else None,
                              csrf_token=token,page=page_key,page_sha256=files.health['page_hashes'][page_key],
                              reason='' if chat else 'Chat is not configured on this server')
                if chat and query.get('provider'):
                    try:response['conversation']=chat.status(query['provider'][0])
                    except ValueError as error:return self.reply(400,json.dumps({'error':str(error)}).encode(),'application/json')
                return self.reply(200,json.dumps(response).encode(),'application/json')
            if key in ('workbench', 'epdp'):
                # The workbench page (shown as EPDP) lives beside the entry page
                # and is served only when that page links it (the closed world
                # of the crawl).  Both short names answer alike.
                target = '/'.join(files.page_key.split('/')[:-1] + ['workbench.html'])
                if target not in files.files:
                    return self.reply(404, b'No workbench page is built for the current review')
                return self.reply(302, b'', Location='/' + quote(target, safe='/'))
            if key == 'api/rotations':
                return self._get_rotations(files)
            if key == 'api/model-rotations':
                return self.get_model_rotations(
                    files, parse_qs(request.query).get('model', [''])[0])
            if key == 'api/review-checklist':
                if not files.checklist:
                    return self.reply(404, b'No bound checklist')
                return self.reply(200, json.dumps(dict(checklist_store.get(files.checklist), descriptor=files.checklist, csrf_token=token)).encode(), 'application/json')
            if key == 'api/review-activity':
                from .activity import read
                return self.reply(200, json.dumps(read(store.path, list(files.reviews.values()), mode='history', limit=200)).encode(), 'application/json')
            if key in ('api/kicad/workspaces','api/kicad/readback','api/kicad/job','api/kicad/download'):
                try:
                    query=parse_qs(request.query);identity=query.get('id',[''])[0]
                    if key.endswith('/workspaces'):result=readback_service.workspaces(files.kicad)
                    elif key.endswith('/readback'):result=readback_service.read(files.kicad,identity)
                    elif key.endswith('/job'):result=readback_service.job(identity)
                    else:
                        path=readback_service.download(files.kicad,identity,query.get('role',[''])[0])
                        return self.reply(200,path.read_bytes(),'application/octet-stream',Content_Disposition='attachment; filename="'+path.name+'"')
                    return self.reply(200,json.dumps(result).encode(),'application/json')
                except (ValueError,OSError,KeyError,TypeError) as error:
                    return self.reply(400,json.dumps({'error':str(error)}).encode(),'application/json')
            if key == 'api/kicad':
                # snapshot-fresh: a pointer move re-parses the page and its
                # package binding; a frozen start-time binding would 404 a
                # perfectly good package
                if not files.kicad:
                    return self.reply(404, b'No KiCad package is bound to this review')
                return self.reply(200, json.dumps(dict(
                    available=kicad_available(),
                    archive_sha256=files.kicad['archive']['sha256'],
                    csrf_token=token)).encode(), 'application/json')
            if key == 'api/tasks':
                review = parse_qs(request.query).get('review', [''])[0]
                if review not in files.reviews:
                    return self.reply(404, b'Unknown review')
                payload = store.list(review)
                payload['csrf_token'] = token
                return self.reply(200, json.dumps(payload).encode(), 'application/json')
            if key == 'api/finding-work':
                # Read-only evidence surface (the work ledger, no gate
                # impact): the frozen measurements for one review, with
                # 'frozen' honest about open timers.
                review = parse_qs(request.query).get('review', [''])[0]
                if review not in files.reviews:
                    return self.reply(404, b'Unknown review')
                from .finding_work import WorkStore
                work = WorkStore(Path(store.path).with_name('finding-work.sqlite3'),
                                 Path(store.path))
                payload = work.report(review)
                payload['frozen'] = not payload['open_intervals']
                return self.reply(200, json.dumps(payload).encode(), 'application/json')
            if key in files.aliases:
                return self.reply(302, b'', Location='/' + quote(files.aliases[key], safe='/'))
            record = files.files.get(key)
            if not record:
                name = key.rsplit('/', 1)[-1]
                if name in ('board-review.html', 'review.html', 'workbench.html') and \
                        any(key.startswith(p) for p in files.stale_prefixes):
                    page = ('<!doctype html><meta charset="utf-8"><title>Review replaced</title>'
                            '<body style="background:#101920;color:#e6eef2;font:18px/1.6 system-ui;padding:32px">'
                            '<h1>A newer review is available</h1>'
                            '<p>This saved review link is no longer the active hosted version.</p>'
                            '<p><a style="color:#8fd8ef" href="/">Open the current review and its matching downloads</a></p>'
                            '<p>Older design files are never silently replaced with newer files.</p></body>')
                    return self.reply(410, page.encode(), 'text/html; charset=utf-8')
                return self.reply(404, b'Not a linked resource in the current review; open / for the current files')
            try:
                data = record['path'].read_bytes()
            except OSError:
                return self.reply(409, b'Review resource unavailable; verify access and restart the review server')
            if hashlib.sha256(data).hexdigest() != record['sha256']:
                return self.reply(409, b'Review resource changed; verify the new review before restarting')
            headers = {}
            if key in files.downloads:
                headers['X_Content_SHA256'] = record['sha256']
                headers['Content_Disposition'] = "attachment; filename*=UTF-8''" + quote(record['path'].name, safe='')
                mime = 'application/octet-stream'
            else:
                mime = mimetypes.guess_type(record['path'].name)[0] or 'application/octet-stream'
                if mime.startswith('text/'):
                    mime += '; charset=utf-8'
            return self.reply(200, data, mime, **headers)

        def _rotations_target(self, files):
            return files.root / 'review' / 'rotations-posted.json'

        def _get_rotations(self, files):
            target = self._rotations_target(files)
            if not target.is_file():
                return self.reply(404, json.dumps(
                    {'error': 'no reviewer adjustments posted for the current review',
                     'posted_path': target.relative_to(files.root).as_posix()}).encode(),
                    'application/json')
            try:
                data = target.read_bytes()
                doc = json.loads(data)
                if doc.get('schema_version') != ADJUSTMENTS_SCHEMA_VERSION:
                    return self.reply(409, b'posted adjustments declare no known schema; re-post')
            except (OSError, ValueError):
                return self.reply(409, b'posted adjustments unreadable; re-post from the page')
            return self.reply(200, data, 'application/json')

        def _served_model_key(self, files):
            return next((key for key, rec in files.files.items()
                         if key.rsplit('/', 1)[-1] == 'board3d.glb'), None)

        def _model_rotations_target(self, files, model_sha):
            return files.root / 'review' / ('model-rotations-' + model_sha[:16] + '.json')

        def _model_rotations_payload(self, files, model_sha):
            """The GET/POST return shape the adopted controller's load() parses."""
            target = self._model_rotations_target(files, model_sha)
            rows = []
            board_sha = ''
            if target.is_file():
                try:
                    doc = json.loads(target.read_bytes())
                    if (doc.get('schema_version') == MODEL_ROTATIONS_SCHEMA_VERSION
                            and doc.get('model_sha256') == model_sha):
                        rows = list(doc.get('rotations') or [])
                        board_sha = doc.get('board_sha256', '')
                except (OSError, ValueError):
                    rows = []
            if not board_sha:
                board_sha = self._bound_board_sha256(files)
            return {'schema_version': MODEL_ROTATIONS_SCHEMA_VERSION,
                    'board_sha256': board_sha, 'model_sha256': model_sha,
                    'rotations': rows, 'csrf_token': token}

        def _bound_board_sha256(self, files):
            """The review's own board: the deliveries board-.kicad_pcb download hash."""
            keys = sorted(k for k in files.downloads if k.endswith('.kicad_pcb')
                          and '/board-' in k)
            if not keys:
                keys = sorted(k for k in files.downloads if k.endswith('.kicad_pcb'))
            return files.files[keys[0]]['sha256'] if keys else ''

        def get_model_rotations(self, files, model):
            served = [rec['sha256'] for key, rec in files.files.items()
                      if key == self._served_model_key(files)]
            if not model:
                return self.reply(400, json.dumps({'error': 'model parameter is required'}).encode(),
                                  'application/json')
            if model != (served[0] if served else None):
                return self.reply(404, json.dumps(
                    {'error': 'requested model is not the currently served 3D model',
                     'served_model_sha256': served[0] if served else None}).encode(),
                    'application/json')
            return self.reply(200, json.dumps(
                self._model_rotations_payload(files, model)).encode(), 'application/json')

        def post_model_rotations(self):
            """One model-rotation row per scope+item, revision-checked.

            The adopted card saves each {scope, item, angle, pivot} as its own
            durable row with a monotonically increasing revision; a POST whose
            ``expected_revision`` no longer matches is a 409, never a silent
            overwrite.  Rows bind to the served model's sha256: a rebuild that
            changes the GLB starts the model's corrections over, because a
            correction made against old model bytes says nothing about the new
            ones.  Loopback + token gates ride do_POST."""
            try:
                files = self.current()
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 65536:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
            except (OSError, ValueError, KeyError) as error:
                return self.reply(400, json.dumps({'error': str(error)}).encode(), 'application/json')
            served_key = self._served_model_key(files)
            served = files.files[served_key]['sha256'] if served_key else None
            if data.get('model_sha256') != served:
                return self.reply(409, json.dumps(
                    {'error': 'corrections were made against another 3D model; reopen the '
                              'current review and save again',
                     'served_model_sha256': served}).encode(), 'application/json')
            board_sha = self._bound_board_sha256(files)
            if not board_sha:
                return self.reply(409, json.dumps(
                    {'error': 'the current review binds no board download; corrections '
                              'cannot be bound'}).encode(), 'application/json')
            if 'board_sha256' not in data:
                return self.reply(400, json.dumps(
                    {'error': 'corrections must declare the board they were made against'}
                ).encode(), 'application/json')
            if data.get('board_sha256') != board_sha:
                return self.reply(409, json.dumps(
                    {'error': 'corrections were made against another board revision'}).encode(),
                    'application/json')
            if data.get('scope') not in MODEL_ROTATION_SCOPES \
                    or data.get('pivot') not in MODEL_ROTATION_PIVOTS \
                    or not isinstance(data.get('item'), str) or not 0 < len(data['item']) <= 96 \
                    or not isinstance(data.get('angle'), (int, float)) or isinstance(data.get('angle'), bool) \
                    or abs(data['angle']) > 360 \
                    or not isinstance(data.get('expected_revision'), int) or data['expected_revision'] < 0:
                return self.reply(400, json.dumps(
                    {'error': 'correction needs scope, item, angle in [-360, 360], pivot '
                              'and expected_revision'}).encode(), 'application/json')
            target = self._model_rotations_target(files, data['model_sha256'])
            doc = {'schema_version': MODEL_ROTATIONS_SCHEMA_VERSION,
                   'board_sha256': board_sha, 'model_sha256': data['model_sha256'], 'rotations': []}
            if target.is_file():
                try:
                    stored = json.loads(target.read_bytes())
                    if stored.get('schema_version') == MODEL_ROTATIONS_SCHEMA_VERSION \
                            and stored.get('model_sha256') == data['model_sha256']:
                        doc = stored
                except (OSError, ValueError):
                    pass
            rows = doc.setdefault('rotations', [])
            row_id = data['scope'] + ':' + data['item']
            hit = next((r for r in rows if r.get('scope') == data['scope']
                        and r.get('item') == data['item']), None)
            previous = dict(hit) if hit else None
            revision = (hit or {}).get('revision', 0)
            if data['expected_revision'] != revision:
                return self.reply(409, json.dumps(
                    {'error': 'another reviewer changed this correction; reload the saved '
                              'value first', 'revision': revision}).encode(), 'application/json')
            received_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
            updated = {'scope': data['scope'], 'item': data['item'],
                       'angle': (float(data['angle']) + 180.0) % 360.0 - 180.0,
                       'pivot': data['pivot'], 'revision': revision + 1,
                       'updated_at': received_at}
            if updated['angle'] == 0.0:
                if hit:
                    rows.remove(hit)
            elif hit:
                hit.update(updated)
            else:
                if len(rows) >= MODEL_ROTATIONS_MAX_TARGETS:
                    return self.reply(400, json.dumps(
                        {'error': 'too many correction targets on this model'}).encode(),
                        'application/json')
                rows.append(updated)
            doc['updated_at'] = received_at
            payload = json.dumps(doc, indent=2, ensure_ascii=False) + '\n'
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix('.json.tmp')
            tmp.write_text(payload, encoding='utf-8')
            tmp.replace(target)
            with open(target.with_suffix('.json.log'), 'a', encoding='utf-8') as log:
                log.write(json.dumps({'received_at': received_at, 'row_id': row_id,
                                      'revision': updated['revision'], 'angle': updated['angle'],
                                      'pivot': updated['pivot']}) + '\n')
            checklist_store.action(files.checklist or {}, 'model_rotation',
                                   {'before': previous, 'after': updated, 'model_sha256': data['model_sha256']})
            return self.reply(200, json.dumps(
                self._model_rotations_payload(files, data['model_sha256'])).encode(),
                'application/json')

        def post_rotations(self):
            """Reviewer preview rotations -> the trial's rotations-posted.json.

            Host/Origin loopback gating (done in do_POST) plus binding to the
            currently served model's sha256 stand in for the task API's CSRF
            token: a payload made against another GLB is stale preview, and
            stale preview cannot impersonate fresh intent."""
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                return self.reply(415, b'JSON required')
            try:
                files = self.current()
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 65536:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
            except (OSError, ValueError, KeyError) as error:
                return self.reply(400, json.dumps({'error': str(error)}).encode(), 'application/json')
            if not isinstance(data, dict) or data.get('schema_version') != ADJUSTMENTS_SCHEMA_VERSION:
                return self.reply(400, json.dumps(
                    {'error': 'adjustments must declare schema_version 1'}).encode(), 'application/json')
            served_model_sha = next((rec['sha256'] for key, rec in files.files.items()
                                     if key.rsplit('/', 1)[-1] == 'board3d.glb'), None)
            if served_model_sha is None:
                return self.reply(503, json.dumps(
                    {'error': 'the current review binds no 3D model; nothing to bind adjustments to'}
                ).encode(), 'application/json')
            if data.get('model_sha256') != served_model_sha:
                return self.reply(409, json.dumps(
                    {'error': 'adjustments were made against another 3D model; reopen the current '
                              'page (/?open=<anything>) and re-post',
                     'served_model_sha256': served_model_sha}
                ).encode(), 'application/json')
            rotations = data.get('rotations')
            if not isinstance(rotations, dict) or not rotations \
                    or len(rotations) > ADJUSTMENTS_MAX_FAMILIES \
                    or not all(isinstance(k, str) and k and isinstance(v, int) and not isinstance(v, bool) and v
                               for k, v in rotations.items()):
                return self.reply(400, json.dumps(
                    {'error': 'rotations must map family -> nonzero signed 90-degree step count'}
                ).encode(), 'application/json')
            received_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
            doc = dict(data)
            doc['received_at'] = received_at
            payload = json.dumps(doc, indent=2, ensure_ascii=False) + '\n'
            target = self._rotations_target(files)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix('.json.tmp')
            tmp.write_text(payload, encoding='utf-8')
            tmp.replace(target)
            with open(target.with_suffix('.json.log'), 'a', encoding='utf-8') as log:
                log.write(json.dumps({'received_at': received_at, 'rotations': rotations}) + '\n')
            return self.reply(200, json.dumps(
                {'saved': True, 'received_at': received_at, 'families': len(rotations)}
            ).encode(), 'application/json')

        def do_POST(self):
            host = self.headers.get('Host')
            hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            if host not in hosts or self.headers.get('Origin') != 'http://' + host:
                return self.reply(403, b'Local origin required')
            operation = urlsplit(self.path).path
            if operation == '/api/rotations':
                return self.post_rotations()
            if self.headers.get('X-Review-Token') != token:
                return self.reply(403, b'Review token required')
            if operation == '/api/model-rotations':
                return self.post_model_rotations()
            if operation not in ('/api/tasks/assign', '/api/tasks/disposition',
                                 '/api/tasks/instructions', '/api/kicad/open', '/api/kicad/job', '/api/review-checklist',
                                 '/api/agent-chat/send','/api/agent-chat/stop','/api/agent-chat/new','/api/agent-chat/permission',
                                 '/api/agent-chat/upload','/api/agent-chat/mode','/api/agent-chat/select',
                                 '/api/agent-chat/queue-remove','/api/agent-chat/queue-run',
                                 '/api/returns/fusion','/api/returns/kicad'):
                return self.reply(404, b'Unknown operation')
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                return self.reply(415, b'JSON required')
            try:
                files = self.current()
                size = int(self.headers.get('Content-Length', '0'))
                limit = 12 * 1024 * 1024 if operation == '/api/agent-chat/upload' else 65536
                if not 0 < size <= limit:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
                if operation.startswith('/api/agent-chat/'):
                    if chat is None:return self.reply(503,b'Chat is not configured')
                    fields={'provider','page','page_sha256'}|({'message'} if operation.endswith('/send') else set())
                    if operation.endswith('/send') and isinstance(data,dict) and 'images' in data:fields|={'images'}
                    if operation.endswith('/send') and isinstance(data,dict) and 'delivery' in data:fields|={'delivery'}
                    if operation.endswith('/queue-remove'):fields|={'id'}
                    if operation.endswith('/upload'):fields|={'name','data'}
                    if operation.endswith('/mode'):fields|={'mode'}
                    if operation.endswith('/permission'):
                        fields|={'request_id','decision'}
                        if isinstance(data,dict) and 'suggestion' in data:fields|={'suggestion'}
                    if not isinstance(data,dict) or set(data)!=fields:raise ValueError('Invalid chat request')
                    if data['page'] not in files.health['page_hashes'] or data['page_sha256']!=files.health['page_hashes'][data['page']]:
                        return self.reply(409,b'Review changed; reload the page')
                    try:
                        if operation.endswith('/send'):result=chat.send(data['provider'],data['message'],data.get('images'),data.get('delivery'))
                        elif operation.endswith('/queue-remove'):result=chat.queue_remove(data['provider'],data['id'])
                        elif operation.endswith('/queue-run'):result=chat.queue_run(data['provider'])
                        elif operation.endswith('/select'):result=chat.select_provider(data['provider'])
                        elif operation.endswith('/stop'):result=chat.stop(data['provider'])
                        elif operation.endswith('/mode'):result=chat.set_mode(data['provider'],data['mode'])
                        elif operation.endswith('/upload'):
                            from .codex_chat import save_upload
                            chat._provider(data['provider'])
                            result=save_upload(initial.root,data['name'],data['data'])
                        elif operation.endswith('/permission'):
                            result=chat.answer(data['provider'],str(data['request_id']),data['decision'],data.get('suggestion'))
                        else:result=chat.reset(data['provider'])
                    except ChatBusy as error:return self.reply(409,json.dumps({'error':str(error)}).encode(),'application/json')
                    return self.reply(200,json.dumps(result).encode(),'application/json')
                if operation == '/api/review-checklist':
                    if not files.checklist:
                        raise ValueError('No bound checklist')
                    result = checklist_store.save(files.checklist, data, current=lambda: self.current().checklist)
                    return self.reply(200, json.dumps(result).encode(), 'application/json')
                if operation == '/api/kicad/job':
                    result=checklist_store.run_action(files.checklist or {}, 'kicad_readback', data, lambda: readback_service.start(files.kicad,data))
                    return self.reply(200,json.dumps(result).encode(),'application/json')
                if operation in ('/api/returns/fusion', '/api/returns/kicad'):
                    if data not in ({}, None):
                        raise ValueError('A read-back request carries no fields; the file is chosen by the server')
                    return self.reply(200, json.dumps(return_jobs.start(operation.rsplit('/', 1)[1])).encode(), 'application/json')
                if operation == '/api/kicad/open':
                    pkg = files.kicad
                    if not pkg or not isinstance(data, dict) or set(data) != {'archive_sha256'}:
                        raise ValueError('Invalid KiCad launch request')
                    # A page left open while the review was republished asks for the package it
                    # was built with. KiCad always opens the CURRENT package -- the only one whose
                    # saved edits can be read back -- and the page is told to reload, instead of
                    # refusing the owner a working KiCad button.
                    outdated = data['archive_sha256'] != pkg['archive']['sha256']
                    from . import kicad_review
                    result = checklist_store.run_action(files.checklist or {}, 'open_project',
                                                        {'archive_sha256': pkg['archive']['sha256']},
                                                        lambda: kicad_review.open_project(files.root, pkg))
                    if outdated and isinstance(result, dict):
                        result = dict(result, page_outdated=True)
                    return self.reply(200, json.dumps(result).encode(), 'application/json')
                if not isinstance(data, dict) or not isinstance(data.get('review_id'), str) \
                        or data['review_id'] not in files.reviews:
                    raise ValueError('Unknown current review')
                if operation == '/api/tasks/disposition':
                    if set(data) not in ({'review_id', 'items', 'disposition'},
                                         {'review_id', 'items', 'disposition', 'message'}):
                        raise ValueError('Invalid fields')
                    # The hosted page acts for the reviewer: an Ignore also
                    # takes ownership (ported route law).
                    result = {'dispositions': store.set_dispositions(data['review_id'], data['items'],
                                                                     data['disposition'], data.get('message'),
                                                                     reviewer=True)}
                    return self.reply(200, json.dumps(result).encode(), 'application/json')
                if operation == '/api/tasks/instructions':
                    if set(data) != {'review_id', 'items', 'message', 'edit_only'}:
                        raise ValueError('Invalid instruction request fields')
                    result = store.assign_ai_instructions(data['review_id'], data['items'], data['message'],
                                                          edit_only=data['edit_only'])
                    return self.reply(200, json.dumps({'instructions': result}).encode(), 'application/json')
                if not isinstance(data.get('owner'), str):
                    raise ValueError('Invalid owner')
                if set(data) == {'review_id', 'finding_id', 'owner', 'expected_revision'}:
                    result = store.assign(data['review_id'], data['finding_id'], data['owner'], data['expected_revision'])
                elif set(data) == {'review_id', 'assignments', 'owner'}:
                    result = {'assignments': store.assign_many(data['review_id'], data['assignments'], data['owner'])}
                else:
                    raise ValueError('Invalid fields')
                return self.reply(200, json.dumps(result).encode(), 'application/json')
            except Conflict as error:
                return self.reply(409, json.dumps({'error': str(error), 'current': error.current}).encode(), 'application/json')
            except (ValueError, TypeError, KeyError) as error:
                return self.reply(400, json.dumps({'error': str(error)}).encode(), 'application/json')

    class ReviewServer(ThreadingHTTPServer):
        # One server per port. HTTPServer allows address reuse, and on Windows that lets a second
        # server bind a port already in use and silently share it (measured: two review servers
        # on one port, the older one -- started without chat -- answering every request).
        allow_reuse_address = False

        def server_bind(self):
            import socket
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

        def server_close(self):
            try:super().server_close()
            finally:
                if chat is not None:chat.close()
    try:return ReviewServer(('127.0.0.1', port), Handler)
    except Exception:
        if chat is not None:chat.close()
        raise
