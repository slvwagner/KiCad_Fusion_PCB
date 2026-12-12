"""Page-chat agents run by Hermes Agent over ACP, so a local (Ollama) model can use tools.

A bare Ollama model only talks (``ollama_chat``). Hermes Agent puts an agent loop in between:
it reads files, runs commands and edits, with the model the configuration names. The page talks
to ``hermes acp`` (Agent Client Protocol: JSON-RPC 2.0, one JSON object per line on stdio):

- ``initialize`` then ``session/new`` (or ``session/load`` to continue an owned session);
- ``session/prompt`` per turn, while ``session/update`` notifications stream the answer, the
  thinking and the tool calls;
- ``session/request_permission`` from Hermes becomes the page's permission request (the same
  Allow once / Deny the Claude agent uses); Stop sends ``session/cancel``.

Hermes's one-shot mode (``hermes -z``) is not used: it bypasses every approval and reports no
session. The ``hermes`` block of ``review-chat.json`` (server-side data) names the executable,
the workspace and one agent per model::

    "hermes": {"command": ["<path to hermes>"], "workspace": "<folder>",
               "agents": [{"model": "example-model:latest", "title": "Example"}]}

    python -m kicad_fusion.review.hermes_chat probe --command <hermes> --workspace <folder>

prints what the agent reports at ``initialize`` and ``session/new`` (its capabilities and
models), for the owner to check before configuring it. Exit codes: 0 answered, 2 failed.

Measured on Windows with Hermes 0.19.0: use the model ids Hermes lists as
``custom:<provider>:<model>``; for some other listed forms Hermes sent the wrong model name
(HTTP 400/404, returned as answer text). Its first file or shell tool hung under ACP because
``tools/environments/local.py:_bash_starts`` starts a Git Bash probe that inherits stdin -- the
protocol pipe, read by another thread -- and Git Bash then blocks on it forever, past its own
timeout. Reproduced without Hermes; starting the probe with ``stdin=subprocess.DEVNULL`` cures
it. That is a fix in Hermes, not here: one-shot ``hermes -z`` never shows it, ACP always does.
"""
import argparse
import itertools
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

PROTOCOL_VERSION = 1


class AcpError(RuntimeError):
    pass


class AcpClient:
    """A JSON-RPC 2.0 peer over a child's stdio. ``on_request(method, params)`` answers the
    agent's requests (its return value is the result); ``on_notify(method, params)`` gets the
    notifications. Calls block until their answer, an error, or the child ends."""

    def __init__(self, argv, cwd, on_request=None, on_notify=None, env=None):
        options = dict(cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=env, shell=False)
        if os.name == 'nt':
            options['creationflags'] = subprocess.CREATE_NO_WINDOW
        self.proc = subprocess.Popen(list(argv), **options)
        self.on_request = on_request or (lambda method, params: None)
        self.on_notify = on_notify or (lambda method, params: None)
        self.ids = itertools.count(1)
        self.waiting = {}
        self.lock = threading.Lock()
        self.errors = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._stderr, daemon=True).start()

    def _stderr(self):
        for line in self.proc.stderr:
            self.errors.append(line.decode('utf-8', 'replace'))
            del self.errors[:-40]

    def _write(self, message):
        data = (json.dumps(message, ensure_ascii=False) + '\n').encode('utf-8')
        with self.lock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def _read(self):
        for line in self.proc.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if 'method' in message and 'id' in message:           # the agent asks the client
                threading.Thread(target=self._answer, args=(message,), daemon=True).start()
            elif 'method' in message:
                try:
                    self.on_notify(message['method'], message.get('params') or {})
                except Exception as error:  # noqa: BLE001 -- a display failure must not stop the turn
                    self.errors.append('notification handler: %s\n' % error)
            elif message.get('id') in self.waiting:
                self.waiting.pop(message['id']).put(message)
        for box in list(self.waiting.values()):
            box.put({'error': {'message': 'Hermes ended: ' + ''.join(self.errors)[-1500:]}})

    def _answer(self, message):
        try:
            result = self.on_request(message['method'], message.get('params') or {})
            reply = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}
        except Exception as error:  # noqa: BLE001 -- reported to the agent as the request's error
            reply = {'jsonrpc': '2.0', 'id': message['id'], 'error': {'code': -32603, 'message': str(error)}}
        try:
            self._write(reply)
        except OSError:
            pass

    def call(self, method, params, timeout=None):
        number = next(self.ids)
        box = queue.Queue()
        self.waiting[number] = box
        self._write({'jsonrpc': '2.0', 'id': number, 'method': method, 'params': params})
        try:
            answer = box.get(timeout=timeout)
        except queue.Empty:
            self.waiting.pop(number, None)
            raise AcpError('%s: no answer within %s s' % (method, timeout)) from None
        if 'error' in answer:
            raise AcpError('%s: %s' % (method, (answer['error'] or {}).get('message')))
        return answer.get('result')

    def notify(self, method, params):
        self._write({'jsonrpc': '2.0', 'method': method, 'params': params})

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                from .chat_process import terminate_chat_process
                terminate_chat_process(self.proc)
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except OSError:
                pass


CLIENT_CAPABILITIES = {'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}


def probe(command, workspace, timeout=120):
    client = AcpClient(command + ['acp'], workspace)
    try:
        init = client.call('initialize', {'protocolVersion': PROTOCOL_VERSION,
                                          'clientCapabilities': CLIENT_CAPABILITIES}, timeout)
        session = client.call('session/new', {'cwd': str(Path(workspace).resolve()), 'mcpServers': []}, timeout)
        return {'initialize': init, 'session/new': session}
    finally:
        client.close()


#: Hermes's ACP session modes (as it reports them at ``session/new``); the page's mode selector.
MODES = {'default': 'Ask before edits', 'accept_edits': 'Accept edits in the workspace',
         'dont_ask': "Don't ask for edits this session"}


def _text(content):
    return content.get('text', '') if isinstance(content, dict) and content.get('type') == 'text' else ''


def _summary(call):
    title = call.get('title') or call.get('kind') or 'a tool'
    raw = call.get('rawInput')
    if isinstance(raw, dict):
        detail = raw.get('command') or raw.get('path') or raw.get('file_path') or raw.get('pattern')
        if detail and str(detail) not in title:
            title += ': ' + str(detail)[:300]
    return title


class HermesProvider:
    """One page agent: Hermes Agent over ACP with one model. Each turn starts ``hermes acp``,
    continues the owned session (``session/load``) or opens one, sets the model and the mode,
    and sends the message; the process ends with the turn."""
    interactive = True
    supports_images = True
    modes = MODES

    def __init__(self, command, workspace, model, title=None, project_root=None, permission_mode='default',
                 timeout=120):
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command):
            raise ValueError('Hermes command must be an explicit argv list')
        if not isinstance(model, str) or not model.strip() or len(model) > 200 or any(c.isspace() for c in model):
            raise ValueError('Invalid Hermes model id')
        if permission_mode not in MODES:
            raise ValueError('Unsupported Hermes permission mode')
        self.command = list(command)
        self.workspace = Path(workspace).resolve()
        if not self.workspace.is_dir():
            raise ValueError('Chat workspace does not exist')
        self.model = model
        self.name = 'hermes:' + model
        self.title = title if isinstance(title, str) and title.strip() else 'Hermes · ' + model
        self.project_root = Path(project_root).resolve() if project_root else None
        self.permission_mode = permission_mode
        self.timeout = timeout

    @property
    def sandbox(self):
        return 'Hermes mode: ' + MODES[self.permission_mode]

    def set_mode(self, mode):
        if mode not in MODES:
            raise ValueError('Unsupported Hermes permission mode')
        self.permission_mode = mode

    def run(self, message, session, emit, cancel, ask=None, images=()):
        state = {'loading': False, 'reply': [], 'thought': [], 'calls': {}}

        def on_notify(method, params):
            if method != 'session/update' or state['loading']:
                return                                   # a loaded session replays its history: not news
            update = params.get('update') or {}
            kind = update.get('sessionUpdate')
            if kind == 'agent_message_chunk':
                state['reply'].append(_text(update.get('content')))
                emit('partial', ''.join(state['reply']))
            elif kind == 'agent_thought_chunk' and not state['reply']:
                state['thought'].append(_text(update.get('content')))
                emit('partial', 'Thinking ... ' + ''.join(state['thought'])[-400:])
            elif kind == 'tool_call':
                state['calls'][update.get('toolCallId')] = update
                emit('activity', 'Tool: ' + _summary(update))
            elif kind == 'tool_call_update' and update.get('status') in ('completed', 'failed'):
                call = dict(state['calls'].get(update.get('toolCallId')) or {}, **{k: v for k, v in update.items() if v})
                emit('activity', 'Tool %s: %s' % (update['status'], _summary(call)))

        def on_request(method, params):
            if method != 'session/request_permission':
                raise AcpError('the page does not offer %s' % method)
            options = params.get('options') or []
            call = params.get('toolCall') or {}
            if cancel.is_set():
                return {'outcome': {'outcome': 'cancelled'}}
            public = {'request_id': str(call.get('toolCallId') or len(state['calls'])), 'tool_name': call.get('kind') or 'tool',
                      'summary': _summary(call), 'reason': '', 'suggestions': [], 'always': []}
            emit('activity', 'Waiting for your permission: ' + public['summary'])
            answer = ask(public) if ask else {'decision': 'deny'}
            wanted = ('allow_once', 'allow_always') if (answer or {}).get('decision') == 'allow_once' else ('reject_once', 'reject_always')
            for kind in wanted:
                for option in options:
                    if option.get('kind') == kind:
                        return {'outcome': {'outcome': 'selected', 'optionId': option['optionId']}}
            return {'outcome': {'outcome': 'cancelled'}}

        client = AcpClient(self.command + ['acp'], self.workspace, on_request, on_notify)
        finished = threading.Event()
        try:
            client.call('initialize', {'protocolVersion': PROTOCOL_VERSION, 'clientCapabilities': CLIENT_CAPABILITIES},
                        self.timeout)
            cwd = str(self.project_root or self.workspace)
            if session:
                state['loading'] = True
                try:
                    client.call('session/load', {'sessionId': session, 'cwd': cwd, 'mcpServers': []}, self.timeout)
                finally:
                    state['loading'] = False
            else:
                session = client.call('session/new', {'cwd': cwd, 'mcpServers': []}, self.timeout)['sessionId']
                emit('session', session)
            client.call('session/set_model', {'sessionId': session, 'modelId': self.model}, self.timeout)
            client.call('session/set_mode', {'sessionId': session, 'modeId': self.permission_mode}, self.timeout)
            prompt = [{'type': 'text', 'text': message}]
            for path in images:
                from .chat_images import image_type
                import base64
                blob = Path(path).read_bytes()
                prompt.append({'type': 'image', 'mimeType': image_type(blob), 'data': base64.b64encode(blob).decode()})

            def stop():
                while not cancel.wait(.1):
                    if finished.is_set():
                        return
                try:
                    client.notify('session/cancel', {'sessionId': session})
                except OSError:
                    pass
            threading.Thread(target=stop, daemon=True).start()
            result = client.call('session/prompt', {'sessionId': session, 'prompt': prompt}) or {}
            if cancel.is_set() or result.get('stopReason') == 'cancelled':
                raise InterruptedError('Stopped by the reviewer')
            if result.get('stopReason') not in ('end_turn', None):
                emit('activity', 'Hermes stopped: ' + str(result.get('stopReason')))
            emit('assistant', ''.join(state['reply']) or '(no answer text)')
            return session
        finally:
            finished.set()
            client.close()


def from_config(block, default_workspace, root=None):
    """The providers of the ``hermes`` block of review-chat.json, one per agent."""
    if not isinstance(block, dict) or set(block) - {'command', 'workspace', 'permission_mode', 'agents'}:
        raise ValueError('Invalid Hermes chat configuration')
    agents = block.get('agents')
    if not isinstance(agents, list) or not agents:
        raise ValueError('The Hermes chat configuration names no agents')
    providers = []
    for agent in agents:
        if not isinstance(agent, dict) or set(agent) - {'model', 'title'} or 'model' not in agent:
            raise ValueError('A Hermes agent needs a model (and optionally a title)')
        providers.append(HermesProvider(block.get('command'), block.get('workspace', default_workspace), agent['model'],
                                        agent.get('title'), root, block.get('permission_mode', 'default')))
    return providers


def readiness(block, default_workspace):
    """``(ready provider names, problems)``: the executable exists, Hermes answers over ACP, and
    it offers each configured model (asked of Hermes itself at ``session/new``)."""
    command = (block or {}).get('command')
    workspace = (block or {}).get('workspace', default_workspace)
    if not (isinstance(command, list) and command and Path(command[0]).is_file()):
        return [], ['hermes executable not found: %s' % (command[0] if command else command)]
    try:
        offered = {m.get('modelId') for m in
                   ((probe(command, workspace).get('session/new') or {}).get('models') or {}).get('availableModels') or []}
    except (AcpError, OSError, KeyError, TypeError) as error:
        return [], ['Hermes does not answer over ACP: %s' % error]
    ready, problems = [], []
    for agent in (block or {}).get('agents') or []:
        if agent.get('model') in offered:
            ready.append('hermes:' + agent['model'])
        else:
            problems.append('Hermes does not offer the model %s (see: python -m kicad_fusion.review.hermes_chat probe)'
                            % agent.get('model'))
    return ready, problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='action', required=True)
    p = sub.add_parser('probe', help='print what Hermes reports at initialize and session/new')
    p.add_argument('--command', required=True, help='the hermes executable')
    p.add_argument('--workspace', required=True)
    a = ap.parse_args(argv)
    try:
        print(json.dumps(probe([a.command], a.workspace), indent=2))
    except (AcpError, OSError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
