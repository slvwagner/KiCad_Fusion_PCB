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
"""
import json
import os
import subprocess
import threading
import uuid
from pathlib import Path

MODES = ('default', 'acceptEdits', 'plan')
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
                 allow_edits_in=()):
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command):
            raise ValueError('Claude command must be an explicit argv list')
        if permission_mode not in MODES:
            raise ValueError('Unsupported Claude permission mode')
        self.command = list(command)
        self.workspace = Path(workspace).resolve()
        if not self.workspace.is_dir():
            raise ValueError('Chat workspace does not exist')
        self.permission_mode = permission_mode
        self.sandbox = 'permission mode ' + permission_mode
        self.fork_from = _uuid(fork_from, 'session to copy') if fork_from else None
        if model is not None and (not isinstance(model, str) or not model.replace('-', '').replace('.', '').isalnum()):
            raise ValueError('Invalid model name')
        self.model = model
        self.allow_edits_in = [_edit_folder(folder) for folder in allow_edits_in or ()]
        if self.allow_edits_in:
            self.sandbox += ' · edits allowed in ' + ', '.join(f.name for f in self.allow_edits_in)

    def argv(self, session):
        args = [*self.command, '-p', '--output-format', 'stream-json', '--verbose',
                '--input-format', 'stream-json', '--include-partial-messages',
                '--permission-prompt-tool', 'stdio',
                '--permission-mode', self.permission_mode,
                '--setting-sources', 'user,project,local']
        if self.model:
            args += ['--model', self.model]
        if self.allow_edits_in:
            for folder in self.allow_edits_in:
                args += ['--add-dir', str(folder)]
            args += ['--allowedTools', *[f'{tool}({folder.as_posix()}/**)' for folder in self.allow_edits_in
                                         for tool in EDIT_TOOLS]]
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
            public = {'request_id': request_id, 'tool_name': request.get('tool_name'),
                      'summary': summarize(request.get('tool_name'), tool_input),
                      'reason': request.get('decision_reason') or request.get('description') or '',
                      'suggestions': [describe_suggestion(s) for s in suggestions]}
            emit('activity', 'Waiting for your permission: ' + public['summary'])
            answer = ask(public) if ask else {'decision': 'deny', 'message': 'No reviewer is attached.'}
            decision = (answer or {}).get('decision')
            if decision == 'allow_once':
                body = {'behavior': 'allow', 'updatedInput': tool_input}
            elif decision == 'allow_always' and isinstance(answer.get('suggestion'), int) \
                    and 0 <= answer['suggestion'] < len(suggestions):
                body = {'behavior': 'allow', 'updatedInput': tool_input,
                        'updatedPermissions': [suggestions[answer['suggestion']]]}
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


def from_config(block, default_workspace):
    """Build the provider from the ``claude`` block of review-chat.json (server-side data)."""
    if not isinstance(block, dict) or set(block) - {'command', 'workspace', 'permission_mode', 'fork_from',
                                                    'model', 'allow_edits_in'}:
        raise ValueError('Invalid Claude chat configuration')
    folders = block.get('allow_edits_in', [])
    if not isinstance(folders, list):
        raise ValueError('allow_edits_in must be a list of folders')
    return ClaudeProvider(block['command'], block.get('workspace', default_workspace),
                          block.get('permission_mode', 'default'), block.get('fork_from'), block.get('model'),
                          folders)
