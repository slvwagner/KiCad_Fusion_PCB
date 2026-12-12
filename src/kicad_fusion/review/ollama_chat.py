"""Page-chat agents served by a local Ollama daemon: one selectable agent per configured model.

The ``ollama`` block of ``review-chat.json`` (server-side data, never a browser request) names
the daemon and the models::

    "ollama": {"host": "http://127.0.0.1:11434",
               "agents": [{"model": "example-model:latest", "title": "Example"}]}

Each model becomes its own provider, ``ollama:<model>``, beside Codex and Claude, with its own
transcript, queue and Stop. Ollama keeps no conversation, so the conversation is kept here: one
JSON file per owned session under ``review/chat/ollama/`` in the project. A new conversation is a
new session; the transcript table stays the page's history, as for the other agents.

These agents are chat-only: they read no files and run no commands, and their system message says
so, so an answer does not claim to have inspected the project. Screenshots are refused (the
provider does not claim image input). ``host`` must be an ``http(s)`` URL; a cloud model is
reached through the local daemon like any other.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

DEFAULT_HOST = 'http://127.0.0.1:11434'
SYSTEM = ('You are a review assistant in a KiCad/Fusion board review page. You cannot read files, run '
          'commands or see the board: you only see this conversation. Say so when an answer would need '
          'project data the reviewer has not pasted, and never claim to have inspected anything.')
_MODEL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$')


def _host(value):
    parts = urllib.parse.urlsplit(value or '')
    if parts.scheme not in ('http', 'https') or not parts.netloc or parts.path not in ('', '/') or parts.query:
        raise ValueError('Ollama host must be an http(s) URL without a path')
    return '%s://%s' % (parts.scheme, parts.netloc)


class OllamaProvider:
    supports_images = False
    sandbox = 'none: chat only, no file or command access'

    def __init__(self, model, host, history_dir, title=None, timeout=600):
        if not isinstance(model, str) or not _MODEL.match(model):
            raise ValueError('Invalid Ollama model name')
        self.model = model
        self.name = 'ollama:' + model
        self.title = title if isinstance(title, str) and title.strip() else model
        self.host = _host(host)
        self.history_dir = Path(history_dir).resolve()
        self.timeout = timeout

    def _history(self, session):
        if str(uuid.UUID(session)) != session:
            raise ValueError('Invalid owned Ollama session ID')
        return self.history_dir / (session + '.json')

    def run(self, message, session, emit, cancel):
        if session is None:
            session = str(uuid.uuid4())
            emit('session', session)
        path = self._history(session)
        messages = json.loads(path.read_bytes()) if path.is_file() else [dict(role='system', content=SYSTEM)]
        messages.append(dict(role='user', content=message))
        body = json.dumps(dict(model=self.model, messages=messages, stream=True)).encode('utf-8')
        request = urllib.request.Request(self.host + '/api/chat', data=body, headers={'Content-Type': 'application/json'})
        reply, thought, outcome, opened = [], [], {}, []

        def receive():
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    opened.append(response)
                    for line in response:
                        if cancel.is_set():
                            return
                        if not line.strip():
                            continue
                        event = json.loads(line)
                        if event.get('error'):
                            raise RuntimeError('Ollama: ' + str(event['error']))
                        part = event.get('message') or {}
                        reply.append(part.get('content') or '')
                        if ''.join(reply):
                            emit('partial', ''.join(reply))
                        elif part.get('thinking'):          # a thinking model reasons before it answers
                            thought.append(part['thinking'])
                            emit('partial', 'Thinking ... ' + ''.join(thought)[-400:])
                        if event.get('done'):
                            outcome['done'] = True
                            return
                outcome['error'] = RuntimeError('Ollama ended the answer before it was done')
            except urllib.error.HTTPError as error:
                detail = error.read().decode('utf-8', 'replace')[:2000]
                outcome['error'] = RuntimeError('Ollama answered %s: %s' % (error.code, detail))
            except urllib.error.URLError as error:
                outcome['error'] = RuntimeError('Ollama is not reachable at %s: %s' % (self.host, error.reason))
            except Exception as error:  # noqa: BLE001 -- reported as the turn's failure
                if not cancel.is_set():
                    outcome['error'] = error

        # the request runs aside, so Stop never waits for a token (a model may take minutes to load)
        worker = threading.Thread(target=receive, daemon=True)
        worker.start()
        while worker.is_alive():
            if cancel.wait(.1):
                for response in opened:
                    try:
                        response.close()
                    except OSError:
                        pass
                break
        if cancel.is_set():
            raise InterruptedError('Stopped by the reviewer')
        if 'error' in outcome:
            raise outcome['error']
        text = ''.join(reply)
        messages.append(dict(role='assistant', content=text))
        self.history_dir.mkdir(parents=True, exist_ok=True)
        scratch = path.with_name(path.name + '.tmp')
        scratch.write_text(json.dumps(messages, ensure_ascii=False), encoding='utf-8')
        os.replace(scratch, path)
        emit('assistant', text)
        return session


def from_config(block, root):
    """The providers of the ``ollama`` block, one per agent, in the configured order."""
    if not isinstance(block, dict) or set(block) - {'host', 'agents'}:
        raise ValueError('Invalid Ollama chat configuration')
    agents = block.get('agents')
    if not isinstance(agents, list) or not agents:
        raise ValueError('The Ollama chat configuration names no agents')
    history = Path(root).resolve() / 'review' / 'chat' / 'ollama'
    providers = []
    for agent in agents:
        if not isinstance(agent, dict) or set(agent) - {'model', 'title'} or 'model' not in agent:
            raise ValueError('An Ollama agent needs a model (and optionally a title)')
        providers.append(OllamaProvider(agent['model'], block.get('host', DEFAULT_HOST), history, agent.get('title')))
    return providers


def available_models(host, timeout=5):
    """The model names the daemon at ``host`` offers, or raise ``OSError`` when it cannot be asked."""
    try:
        with urllib.request.urlopen(_host(host) + '/api/tags', timeout=timeout) as response:
            data = json.load(response)
    except (urllib.error.URLError, ValueError) as error:
        raise OSError('Ollama is not reachable at %s: %s' % (host, error)) from error
    return {m.get('name') for m in data.get('models', [])} | {m.get('model') for m in data.get('models', [])}


def readiness(block):
    """``(ready provider names, problems)`` for the ``ollama`` block: the daemon answers and each
    configured model is installed."""
    host = (block or {}).get('host', DEFAULT_HOST)
    try:
        models = available_models(host)
    except OSError as error:
        return [], [str(error)]
    ready, problems = [], []
    for agent in (block or {}).get('agents') or []:
        model = agent.get('model')
        if model in models:
            ready.append('ollama:' + model)
        else:
            problems.append('Ollama model not installed: %s (ollama pull %s)' % (model, model))
    return ready, problems
