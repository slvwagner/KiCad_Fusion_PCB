"""A local page that shows every running agent job, so the owner never has to ask.

Active. It reads, it never writes or controls: runner jobs from ``tools/agent_jobs.py``
(``build/jobs/*/status.json`` and ``events.jsonl``) and Workflow runs of one or more
Claude Code sessions (``<session>/subagents/workflows/wf_*/journal.jsonl`` and the
``agent-*.jsonl`` transcripts beside it). For each job it shows what is running now,
the last steps (tool and file or command), how long since the last activity, and a
state derived from the files, never remembered:

    working      an agent without a result whose transcript changed in the last 3 min
    quiet        no change for 3 to 15 min (often a long think or a long command)
    stalled      no change for over 15 min and no result
    interrupted  the transcript ends with Claude Code's own interrupt entry
    done         every started agent has a result

The page refreshes itself every 5 s from ``/data.json``. Loopback only; no route
changes anything.

    python tools/jobs_page.py --workflows <session dir>/subagents/workflows [--jobs <project>/agent-jobs ...] [--port 8803]

Exit codes: 0 on a clean stop, 2 bad input.
"""
import argparse
import html
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: Jobs folders to show (``--jobs``, repeatable; ``$KFR_AGENT_JOBS_DIR`` when none is given).
#: Job data lives in each project (``<project>/agent-jobs``), never in the repository.
JOBS_DIRS = []
INTERRUPT = '"content":[{"type":"text","text":"[Request interrupted by user'
RECENT_DAYS = 1.0


def _tail_lines(path, nbytes=200_000):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - nbytes))
            data = f.read().decode('utf-8', 'replace')
    except OSError:
        return []
    lines = data.splitlines()
    return lines[1:] if size > nbytes else lines


def _steps(lines, n=4):
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        content = (e.get('message') or {}).get('content')
        if e.get('type') != 'assistant' or not isinstance(content, list):
            continue
        for c in content:
            if c.get('type') == 'tool_use':
                i = c.get('input') or {}
                hint = (i.get('description') or i.get('file_path') or i.get('pattern')
                        or i.get('url') or str(i.get('command', ''))[:120] or i.get('label') or '')
                hint = re.sub(r'^.*[\\/]worktrees[\\/][^\\/]+[\\/]', '', str(hint))
                out.append(f"{c.get('name')}: {hint}"[:200])
            elif c.get('type') == 'text' and c.get('text', '').strip():
                out.append('says: ' + c['text'].strip().replace('\n', ' ')[:160])
    return out[-n:]


def _state(age, has_result, interrupted):
    if has_result:
        return 'done'
    if interrupted:
        return 'interrupted'
    if age < 180:
        return 'working'
    if age < 900:
        return 'quiet'
    return 'stalled'


def workflow_jobs(root, now):
    jobs = []
    root = Path(root)
    summaries = root.parent.parent / 'workflows'
    for wf in sorted(root.glob('wf_*')):
        journal = wf / 'journal.jsonl'
        if not journal.exists() or now - journal.stat().st_mtime > RECENT_DAYS * 86400:
            agents = list(wf.glob('agent-*.jsonl'))
            if not agents or now - max(a.stat().st_mtime for a in agents) > RECENT_DAYS * 86400:
                continue
        started, results = {}, set()
        for line in journal.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get('type') == 'started':
                started[e.get('agentId')] = (e.get('label') or '?', e.get('phase') or '')
            elif e.get('type') == 'result':
                results.add(e.get('agentId'))
        name = wf.name
        try:
            s = json.loads((summaries / f'{wf.name}.json').read_text(encoding='utf-8'))
            name = s.get('workflowName') or name
        except (OSError, ValueError):
            m = None
        agents = []
        for aid, (label, phase) in started.items():
            f = wf / f'agent-{aid}.jsonl'
            if not f.exists():
                continue
            age = now - f.stat().st_mtime
            lines = _tail_lines(f)
            interrupted = bool(lines) and INTERRUPT in lines[-1]
            agents.append({'label': label, 'phase': phase, 'age': int(age),
                           'state': _state(age, aid in results, interrupted),
                           'steps': _steps(lines) if aid not in results else []})
        if not agents:
            continue
        live = [a for a in agents if a['state'] != 'done']
        # an agent that was interrupted and later re-started under the same label is history
        labels_live = {a['label'] for a in agents if a['state'] in ('working', 'quiet', 'done')}
        live = [a for a in live if not (a['state'] in ('interrupted', 'stalled') and a['label'] in labels_live)]
        newest = min(agents, key=lambda a: a['age'])
        state = ('done' if not live else
                 'working' if any(a['state'] == 'working' for a in live) else
                 'quiet' if any(a['state'] == 'quiet' for a in live) else live[0]['state'])
        jobs.append({'kind': 'workflow', 'name': name, 'id': wf.name, 'state': state,
                     'age': newest['age'], 'done_steps': len(results),
                     'agents': live or [newest]})
    return jobs


def runner_jobs(now):
    jobs = []
    for d in sorted(p for folder in JOBS_DIRS for p in Path(folder).glob('*')):
        try:
            st = json.loads((d / 'status.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        ev = d / 'events.jsonl'
        mtime = ev.stat().st_mtime if ev.exists() else (d / 'status.json').stat().st_mtime
        age = now - mtime
        if st.get('state') in ('done', 'failed', 'stopped') and age > RECENT_DAYS * 86400:
            continue
        state = st.get('state') or '?'
        if state == 'working':
            state = _state(age, False, False)
        jobs.append({'kind': 'job', 'name': d.name, 'id': (st.get('session_id') or '')[:8],
                     'state': state, 'age': int(age), 'done_steps': st.get('turns', 0),
                     'agents': [{'label': 'turn', 'phase': '', 'age': int(age), 'state': state,
                                 'steps': _steps(_tail_lines(ev)) if ev.exists() else [],
                                 'error': st.get('error')}]})
    return jobs


def snapshot(roots):
    now = time.time()
    jobs = runner_jobs(now)
    for r in roots:
        jobs += workflow_jobs(r, now)
    order = {'interrupted': 0, 'stalled': 1, 'failed': 1, 'working': 2, 'quiet': 3}
    jobs.sort(key=lambda j: (order.get(j['state'], 5), j['age']))
    return {'at': time.strftime('%H:%M:%S'), 'jobs': jobs}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Agent jobs</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{background:#111418;color:#d8dde3;font:14px/1.45 system-ui,sans-serif;margin:0;padding:16px}
h1{font-size:17px;margin:0 0 4px}#at{color:#8a949e;font-size:12px;margin-bottom:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:12px}
.job{background:#1a1f25;border:1px solid #2a323b;border-left:5px solid #555;border-radius:6px;padding:10px 12px}
.working{border-left-color:#3fb950}.quiet{border-left-color:#d29922}.done{border-left-color:#58a6ff;opacity:.75}
.interrupted,.stalled,.failed,.stopped{border-left-color:#f85149}
.head{display:flex;justify-content:space-between;gap:8px}.name{font-weight:600}
.badge{font-size:12px;padding:1px 7px;border-radius:9px;background:#2a323b;white-space:nowrap}
.working .badge{background:#1f3d27;color:#56d364}.quiet .badge{background:#3d3317;color:#e3b341}
.interrupted .badge,.stalled .badge,.failed .badge{background:#4a1d1d;color:#ff7b72}
.sub{color:#8a949e;font-size:12px}.agent{margin-top:6px}.steps{margin:2px 0 0 0;padding-left:16px;color:#b6bec7;font:12px/1.4 ui-monospace,monospace}
.steps li{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.empty{color:#8a949e}
</style></head><body><h1>Agent jobs</h1><div id="at">loading…</div><div class="grid" id="jobs"></div>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ago=s=>s<60?s+' s':s<3600?Math.floor(s/60)+' min':Math.floor(s/3600)+' h '+Math.floor(s%3600/60)+' min';
const words={working:'working',quiet:'quiet (thinking or a long command)',stalled:'STALLED',interrupted:'INTERRUPTED',done:'done',failed:'FAILED',stopped:'stopped',starting:'starting',resuming:'resuming'};
async function tick(){
 try{const d=await (await fetch('data.json',{cache:'no-store'})).json();
  document.getElementById('at').textContent='updated '+d.at+' · refreshes every 5 s';
  document.getElementById('jobs').innerHTML=d.jobs.length?d.jobs.map(j=>`<div class="job ${esc(j.state)}">
   <div class="head"><span class="name">${esc(j.name)}</span><span class="badge">${esc(words[j.state]||j.state)}</span></div>
   <div class="sub">${esc(j.kind)} ${esc(j.id)} · last activity ${ago(j.age)} ago · finished steps ${esc(j.done_steps)}</div>
   ${j.agents.map(a=>`<div class="agent"><span class="sub">now: <b>${esc(a.label)}</b> ${esc(a.phase)} · ${esc(words[a.state]||a.state)} · ${ago(a.age)} ago</span>
    ${a.error?`<div class="sub" style="color:#ff7b72">${esc(a.error)}</div>`:''}
    <ul class="steps">${(a.steps||[]).map(s=>`<li title="${esc(s)}">${esc(s)}</li>`).join('')}</ul></div>`).join('')}
  </div>`).join(''):'<div class="empty">No jobs in the last day.</div>';
 }catch(e){document.getElementById('at').textContent='page server not reachable: '+e;}
}
tick();setInterval(tick,5000);
</script></body></html>"""


def make_handler(roots):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            host = (self.headers.get('Host') or '').split(':')[0]
            if host not in ('127.0.0.1', 'localhost'):
                self.send_error(403)
                return
            if self.path.split('?')[0] in ('/', '/index.html'):
                body, ctype = PAGE.encode(), 'text/html; charset=utf-8'
            elif self.path.split('?')[0] == '/data.json':
                body, ctype = json.dumps(snapshot(roots)).encode(), 'application/json'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return H


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--workflows', action='append', default=[],
                   help='a session\'s subagents/workflows directory; repeatable')
    p.add_argument('--port', type=int, default=8803)
    p.add_argument('--once', action='store_true', help='print the snapshot as JSON and exit')
    p.add_argument('--jobs', action='append', default=[],
                   help="a project's agent-jobs folder (repeatable; default $KFR_AGENT_JOBS_DIR)")
    a = p.parse_args(argv)
    JOBS_DIRS[:] = a.jobs or ([os.environ['KFR_AGENT_JOBS_DIR']] if os.environ.get('KFR_AGENT_JOBS_DIR') else [])
    for r in a.workflows:
        if not Path(r).is_dir():
            print(f'jobs_page: not a directory: {r}', file=sys.stderr)
            return 2
    if a.once:
        print(json.dumps(snapshot(a.workflows), indent=1))
        return 0
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), make_handler(a.workflows))
    print(f'jobs page on http://127.0.0.1:{a.port}/', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
