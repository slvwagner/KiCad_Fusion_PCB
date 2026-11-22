"""Claude Code as a second provider of the review chat, beside Codex.

Same run interface as ``codex_chat.CodexProvider``: one headless turn per message
(``claude -p --output-format stream-json``), the session id owned by the chat service
and passed back with ``--resume``. The server owns the command, the workspace and the
permission mode; a browser message is stdin, never a command line.

A conversation can start as a **copy** of an existing session (``fork_from``): the
first turn resumes that session with ``--fork-session``, so it gets the history up to
that moment and continues under a new id. The original session is never written; one
writer per session is Claude Code's rule, and an editor may hold the original.

Permissions are asked on the page: the turn runs with ``--input-format stream-json
--permission-prompt-tool stdio``, and each ``can_use_tool`` control request is handed to
the chat service, which holds the turn until the reviewer answers (allow once, allow
always with one of the CLI's own suggestions, or deny). Without a reviewer callback a
request is denied. Text arrives as it is written (``--include-partial-messages``). The
permission mode is limited to ``default``, ``acceptEdits`` and ``plan``; no bypass mode
exists here. The control protocol is the one the Agent SDK speaks; it is not a
documented public format and is re-checked by ``tests.test_claude_chat``.

Folders where edits need no question (``allow_edits_in``, server-side configuration,
set by the owner, typically the project folder): each is passed as ``--add-dir`` with
``Write``/``Edit``/``MultiEdit``/``NotebookEdit`` rules in the plain absolute form
``Write(<absolute folder>/**)``. Measured with the CLI: that form allows the folder and its
subfolders and nothing else; the ``//path`` and ``/path`` forms did not match at all.
A drive or filesystem root is refused.

**Always allow in this project**: a permission card also offers a rule that is kept in
the project (``review/chat/claude-allowed.json``, with the time it was granted) and is
passed as ``--allowedTools`` on every later turn, so the question is not asked again.
The rule is the CLI's own suggestion when it offers rules; otherwise it is derived from
the request: an edit tool gets its file's folder (``Write(<folder>/**)``), a shell
command its exact command line, a web fetch its domain, anything else the tool name.
The CLI's session-scoped suggestions are not offered: each message is a new process, so
a grant "for this conversation" would not outlive the turn.
"""
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

MODES = ('default', 'acceptEdits', 'auto', 'plan')
MODE_TITLES = {'default': 'Ask', 'acceptEdits': 'Accept edits', 'auto': 'Auto', 'plan': 'Plan only'}
EDIT_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')


def _uuid(value, what):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError(f'Invalid {what}')
    return value


class ClaudeProvider:
    name = 'claude'
    title = 'Claude'
    interactive = True
    supports_images = True

    def __init__(self, command, workspace, permission_mode='default', fork_from=None, model=None,
                 allow_edits_in=(), grants_file=None):
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command):
            raise ValueError('Claude command must be an explicit argv list')
        if permission_mode not in MODES:
            raise ValueError('Unsupported Claude permission mode')
        self.command = list(command)
        self.workspace = Path(workspace).resolve()
        if not self.workspace.is_dir():
            raise ValueError('Chat workspace does not exist')
        self.permission_mode = permission_mode
        self.fork_from = _uuid(fork_from, 'session to copy') if fork_from else None
        if model is not None and (not isinstance(model, str) or not model.replace('-', '').replace('.', '').isalnum()):
            raise ValueError('Invalid model name')
        self.model = model
        self.allow_edits_in = [_edit_folder(folder) for folder in allow_edits_in or ()]
        self.grants_file = Path(grants_file) if grants_file else None
        self._grants_lock = threading.Lock()
        saved = self._mode_file() and self._mode_file().exists() and _read_json(self._mode_file()).get('mode')
        if saved in MODES:
            self.permission_mode = saved

    modes = MODE_TITLES

    @property
    def sandbox(self):
        text = 'permission mode ' + MODE_TITLES.get(self.permission_mode, self.permission_mode)
        if self.allow_edits_in:
            text += ' · edits allowed in ' + ', '.join(f.name for f in self.allow_edits_in)
        return text

    def _mode_file(self):
        return self.grants_file.with_name('claude-mode.json') if self.grants_file else None

    def set_mode(self, mode):
        """Change the permission mode from the next turn on; kept in the project."""
        if mode not in MODES:
            raise ValueError('Permission mode is one of ' + ', '.join(MODES) + '; bypass modes are not offered')
        self.permission_mode = mode
        path = self._mode_file()
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'mode': mode, 'set': time.strftime('%Y-%m-%dT%H:%M:%S')}) + '\n',
                            encoding='utf-8')

    def granted(self):
        """The rules granted with 'Always allow in this project', in grant order."""
        if not self.grants_file or not self.grants_file.exists():
            return []
        try:
            data = json.loads(self.grants_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        return [g['rule'] for g in data.get('rules', []) if isinstance(g, dict) and _valid_rule(g.get('rule'))]

    def grant(self, rules):
        """Keep ``rules`` in the project; returns the ones that were new."""
        if not self.grants_file:
            raise ValueError('This chat has no project folder to keep permissions in')
        with self._grants_lock:
            data = {'rules': []}
            if self.grants_file.exists():
                data = json.loads(self.grants_file.read_text(encoding='utf-8'))
            known = {g.get('rule') for g in data['rules']}
            new = [r for r in rules if _valid_rule(r) and r not in known]
            stamp = time.strftime('%Y-%m-%dT%H:%M:%S')
            data['rules'] += [{'rule': r, 'granted': stamp, 'by': 'reviewer on the page'} for r in new]
            self.grants_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.grants_file.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
            os.replace(tmp, self.grants_file)
            return new

    def argv(self, session):
        args = [*self.command, '-p', '--output-format', 'stream-json', '--verbose',
                '--input-format', 'stream-json', '--include-partial-messages',
                '--permission-prompt-tool', 'stdio',
                '--permission-mode', self.permission_mode,
                '--setting-sources', 'user,project,local']
        if self.model:
            args += ['--model', self.model]
        rules = [f'{tool}({folder.as_posix()}/**)' for folder in self.allow_edits_in for tool in EDIT_TOOLS]
        rules += [r for r in self.granted() if r not in rules]
        for folder in self.allow_edits_in:
            args += ['--add-dir', str(folder)]
        if rules:
            args += ['--allowedTools', *rules]
        if session:
            args += ['--resume', _uuid(session, 'owned Claude session ID')]
        elif self.fork_from:
            args += ['--resume', self.fork_from, '--fork-session']
        else:
            args += ['--session-id', str(uuid.uuid4())]
        return args

    def run(self, message, session, emit, cancel, ask=None, images=()):
        if images:
            import base64
            from .chat_images import image_type
            message = [{'type': 'text', 'text': message}] + [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': image_type(path.read_bytes()),
                 'data': base64.b64encode(path.read_bytes()).decode('ascii')}} for path in images]
        options = dict(cwd=self.workspace, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', shell=False)
        if os.name == 'nt':
            options['creationflags'] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.Popen(self.argv(session), **options)
        errors, found, failure, completed, partial = [], session, None, False, ''
        write_lock = threading.Lock()

        def send(obj):
            with write_lock:
                if proc.stdin.closed:
                    return
                proc.stdin.write(json.dumps(obj) + '\n')
                proc.stdin.flush()

        def stderr():
            for line in proc.stderr:
                errors.append(line)
                if len(errors) > 30:
                    errors.pop(0)

        def stop():
            while proc.poll() is None:
                if cancel.wait(.1):
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
                    else:
                        proc.terminate()
                    return

        def permission(event):
            request = event.get('request') or {}
            request_id = str(event.get('request_id'))
            if request.get('subtype') != 'can_use_tool':
                send({'type': 'control_response', 'response': {
                    'subtype': 'error', 'request_id': request_id,
                    'error': 'the page does not handle %s requests' % request.get('subtype')}})
                return
            tool_input = request.get('input') if isinstance(request.get('input'), dict) else {}
            suggestions = request.get('permission_suggestions') or []
            always = project_rules(request.get('tool_name'), tool_input, suggestions) if self.grants_file else []
            public = {'request_id': request_id, 'tool_name': request.get('tool_name'),
                      'summary': summarize(request.get('tool_name'), tool_input),
                      'reason': request.get('decision_reason') or request.get('description') or '',
                      'suggestions': [], 'always': always}
            emit('activity', 'Waiting for your permission: ' + public['summary'])
            answer = ask(public) if ask else {'decision': 'deny', 'message': 'No reviewer is attached.'}
            decision = (answer or {}).get('decision')
            if decision == 'allow_project' and always:
                try:
                    self.grant(always)
                except (OSError, ValueError) as error:
                    emit('activity', 'Could not keep the permission: ' + str(error))
                body = {'behavior': 'allow', 'updatedInput': tool_input}
            elif decision in ('allow_once', 'allow_project'):
                body = {'behavior': 'allow', 'updatedInput': tool_input}
            else:
                body = {'behavior': 'deny', 'message': (answer or {}).get('message')
                        or 'The reviewer denied this on the page.'}
            send({'type': 'control_response', 'response': {
                'subtype': 'success', 'request_id': request_id, 'response': body}})

        threading.Thread(target=stderr, daemon=True).start()
        threading.Thread(target=stop, daemon=True).start()
        try:
            send({'type': 'control_request', 'request_id': 'page_init',
                  'request': {'subtype': 'initialize', 'hooks': None}})
            send({'type': 'user', 'message': {'role': 'user', 'content': message},
                  'parent_tool_use_id': None})
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get('type')
                if kind == 'system' and event.get('subtype') == 'init':
                    value = _uuid(event.get('session_id'), 'Claude session ID')
                    if session and value != session:
                        raise ValueError('Claude resumed a different session')
                    found = value
                    emit('session', value)
                elif kind == 'control_request':
                    # answered on its own thread so a slow reviewer never blocks the reader
                    threading.Thread(target=permission, args=(event,), daemon=True).start()
                elif kind == 'stream_event':
                    delta = (event.get('event') or {}).get('delta') or {}
                    if delta.get('type') == 'text_delta':
                        partial += delta.get('text', '')
                        emit('partial', partial)
                elif kind == 'assistant':
                    partial = ''
                    for part in (event.get('message') or {}).get('content') or []:
                        if part.get('type') == 'text' and part.get('text', '').strip():
                            emit('assistant', part['text'])
                        elif part.get('type') == 'tool_use':
                            emit('activity', summarize(part.get('name'), part.get('input') or {}))
                elif kind == 'result':
                    completed = True
                    for denied in event.get('permission_denials') or []:
                        emit('activity', 'Not allowed: ' + str(denied.get('tool_name')))
                    if event.get('is_error'):
                        failure = event.get('result') or event.get('subtype') or 'Claude turn failed'
                    with write_lock:
                        proc.stdin.close()
            code = proc.wait()
            if cancel.is_set():
                raise InterruptedError('Stopped by the reviewer')
            if failure or code or not completed or not found:
                raise RuntimeError(failure or f'Claude exited {code}: ' + ''.join(errors)[-2000:])
            return found
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    stream.close()
                except OSError:
                    pass


def summarize(tool, tool_input):
    """One line naming what a tool call does, for the activity list and the permission card."""
    tool = str(tool or 'Tool')
    hint = (tool_input.get('description') or tool_input.get('command') or tool_input.get('file_path')
            or tool_input.get('pattern') or tool_input.get('url') or tool_input.get('prompt') or '')
    hint = ' '.join(str(hint).split())
    return tool + (': ' + hint[:300] if hint else '')


def describe_suggestion(suggestion):
    """Label one of the CLI's own 'always allow' suggestions with where it is saved."""
    rules = suggestion.get('rules') or []
    what = ', '.join((r.get('toolName') or '') + (('(' + r['ruleContent'] + ')') if r.get('ruleContent') else '')
                     for r in rules if isinstance(r, dict)) or suggestion.get('mode') or suggestion.get('type') or 'this'
    where = {'session': 'this conversation only', 'localSettings': 'this repository, local settings',
             'projectSettings': 'this repository, shared settings',
             'userSettings': 'all your projects'}.get(suggestion.get('destination'),
                                                       str(suggestion.get('destination') or ''))
    return {'label': 'Always allow ' + what, 'where': where}


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _valid_rule(rule):
    return (isinstance(rule, str) and 0 < len(rule) <= 400 and '\n' not in rule and '\r' not in rule
            and rule.split('(', 1)[0].replace('_', '').isalnum() and (('(' not in rule) or rule.endswith(')')))


def project_rules(tool, tool_input, suggestions):
    """The rule(s) 'Always allow in this project' keeps for one request."""
    rules = []
    for suggestion in suggestions or []:
        if suggestion.get('type') in ('addRules', 'replaceRules') and suggestion.get('behavior', 'allow') == 'allow':
            for r in suggestion.get('rules') or []:
                if isinstance(r, dict) and r.get('toolName'):
                    rules.append(r['toolName'] + ('(%s)' % r['ruleContent'] if r.get('ruleContent') else ''))
    if not rules:
        tool = str(tool or '')
        path = tool_input.get('file_path') or tool_input.get('notebook_path')
        if tool in EDIT_TOOLS and path:
            rules = ['%s(%s/**)' % (tool, Path(path).parent.as_posix())]
        elif tool == 'Bash' and tool_input.get('command'):
            rules = ['Bash(%s)' % ' '.join(str(tool_input['command']).split())]
        elif tool == 'WebFetch' and tool_input.get('url'):
            from urllib.parse import urlparse
            host = urlparse(str(tool_input['url'])).hostname
            rules = ['WebFetch(domain:%s)' % host] if host else []
        elif tool:
            rules = [tool]
    return [r for r in dict.fromkeys(rules) if _valid_rule(r)]


def _edit_folder(folder):
    """An existing directory, not a drive or filesystem root, with no rule syntax in its name."""
    if not isinstance(folder, str) or not folder.strip():
        raise ValueError('An edit folder must be a path')
    path = Path(folder).resolve()
    if not path.is_dir():
        raise ValueError('Edit folder does not exist: ' + folder)
    if path.parent == path:
        raise ValueError('A drive or filesystem root cannot be an edit folder')
    if any(c in path.as_posix() for c in '()*?[]{}'):
        raise ValueError('Edit folder name contains rule characters')
    return path


def from_config(block, default_workspace, root=None):
    """Build the provider from the ``claude`` block of review-chat.json (server-side data)."""
    if not isinstance(block, dict) or set(block) - {'command', 'workspace', 'permission_mode', 'fork_from',
                                                    'model', 'allow_edits_in'}:
        raise ValueError('Invalid Claude chat configuration')
    folders = block.get('allow_edits_in', [])
    if not isinstance(folders, list):
        raise ValueError('allow_edits_in must be a list of folders')
    grants = (Path(root) / 'review' / 'chat' / 'claude-allowed.json') if root else None
    return ClaudeProvider(block['command'], block.get('workspace', default_workspace),
                          block.get('permission_mode', 'default'), block.get('fork_from'), block.get('model'),
                          folders, grants)
