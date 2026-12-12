"""A minimal ACP agent for tests of ``kicad_fusion.review.hermes_chat``. Synthetic, no model.

Run as ``python fake_acp_agent.py acp``. A prompt containing ``write`` asks permission for an
edit and answers ``allowed`` or ``denied``; ``slow`` waits for ``session/cancel``; anything else
is echoed. ``session/load`` replays one old exchange, which the client must not show again.
"""
import json
import sys
import threading

lock = threading.Lock()
answers = {}
cancelled = threading.Event()
counter = [100]


def send(message):
    with lock:
        sys.stdout.write(json.dumps(message) + '\n')
        sys.stdout.flush()


def update(session, body):
    send({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'sessionId': session, 'update': body}})


def chunk(session, text, kind='agent_message_chunk'):
    update(session, {'sessionUpdate': kind, 'content': {'type': 'text', 'text': text}})


def ask(session, call):
    counter[0] += 1
    number = counter[0]
    box = answers[number] = threading.Event()
    send({'jsonrpc': '2.0', 'id': number, 'method': 'session/request_permission', 'params': {
        'sessionId': session, 'toolCall': call,
        'options': [{'optionId': 'yes', 'name': 'Allow', 'kind': 'allow_once'},
                    {'optionId': 'no', 'name': 'Reject', 'kind': 'reject_once'}]}})
    box.wait()
    return box.result


def prompt(number, params):
    session = params['sessionId']
    text = ''.join(block.get('text', '') for block in params['prompt'] if block.get('type') == 'text')
    images = sum(1 for block in params['prompt'] if block.get('type') == 'image')
    if 'slow' in text:
        chunk(session, 'thinking slowly', 'agent_thought_chunk')
        cancelled.wait(30)
        send({'jsonrpc': '2.0', 'id': number, 'result': {'stopReason': 'cancelled'}})
        return
    if 'write' in text:
        call = {'toolCallId': 'call-1', 'title': 'Approve edit: out.txt', 'kind': 'edit', 'status': 'pending',
                'rawInput': {'path': 'out.txt'}}
        update(session, dict(call, sessionUpdate='tool_call'))
        outcome = ask(session, call).get('outcome') or {}
        allowed = outcome.get('outcome') == 'selected' and outcome.get('optionId') == 'yes'
        update(session, {'sessionUpdate': 'tool_call_update', 'toolCallId': 'call-1',
                         'status': 'completed' if allowed else 'failed'})
        chunk(session, 'allowed' if allowed else 'denied')
    else:
        chunk(session, 'echo: ' + text.splitlines()[-1] + (' (+%d image)' % images if images else ''))
    send({'jsonrpc': '2.0', 'id': number, 'result': {'stopReason': 'end_turn'}})


def main():
    for line in sys.stdin:
        message = json.loads(line)
        method, number, params = message.get('method'), message.get('id'), message.get('params') or {}
        if method is None:
            box = answers.pop(number, None)
            if box is not None:
                box.result = message.get('result') or {}
                box.set()
        elif method == 'initialize':
            send({'jsonrpc': '2.0', 'id': number, 'result': {'protocolVersion': 1, 'agentCapabilities': {'loadSession': True}}})
        elif method == 'session/new':
            send({'jsonrpc': '2.0', 'id': number, 'result': {
                'sessionId': '11111111-2222-3333-4444-555555555555',
                'models': {'availableModels': [{'modelId': 'example:model-a'}, {'modelId': 'example:model-b'}]}}})
        elif method == 'session/load':
            chunk(params['sessionId'], 'an old question', 'user_message_chunk')
            chunk(params['sessionId'], 'an old answer')
            send({'jsonrpc': '2.0', 'id': number, 'result': {}})
        elif method in ('session/set_model', 'session/set_mode'):
            send({'jsonrpc': '2.0', 'id': number, 'result': {}})
        elif method == 'session/prompt':
            threading.Thread(target=prompt, args=(number, params), daemon=True).start()
        elif method == 'session/cancel':
            cancelled.set()
            for box in list(answers.values()):
                box.result = {'outcome': {'outcome': 'cancelled'}}
                box.set()


if __name__ == '__main__':
    main()
