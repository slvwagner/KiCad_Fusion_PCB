"""Run Claude Code jobs as separate processes that a conversation cannot interrupt.

Active. Why it exists: background agents started from an interactive Claude Code
conversation are cancelled whenever the owner's message interrupts a turn (measured
2026-11-22: every running agent's log ended with "[Request interrupted by user]" at the
second the message arrived). A job started here runs in its own detached supervisor
process, outside the conversation, and survives that.

Each job lives in the **project** it works for: ``<project>/agent-jobs/<name>/``, named with
``--project ROOT`` (or ``$KFR_AGENT_JOBS_DIR``). Prompts, conversations and results are
project data; there is no repository default, and a jobs folder inside this repository is
refused, so two projects never share a job name space:

    prompt.md      the first instruction
    events.jsonl   every stream-json event the CLI wrote, one per line
    status.json    state, session id, last activity, turns, cost, last reply
    inbox.jsonl    messages queued with ``send``; each becomes a resumed turn
    stderr.log     the CLI's standard error

Communication without stopping: ``status`` and ``tail`` only read files; ``send``
appends to the inbox, and the supervisor delivers each message as a new turn of the
same session (``--resume``) when the current turn has finished. ``stop`` is the only
command that ends a job.

Permissions: a headless CLI cannot ask the owner, so anything not allowed is denied.
The job gets the owner's own settings (user, project, local) plus the profile below.
Pushing, force operations and recursive deletes are disallowed outright. No bypass
mode is ever used.

    python tools/agent_jobs.py start NAME --prompt-file F [--cwd DIR] [--model M] [--profile build|readonly]
    python tools/agent_jobs.py send NAME "message"      # or --file F
    python tools/agent_jobs.py status [NAME]            # all jobs when NAME is omitted
    python tools/agent_jobs.py tail NAME [-n 5]         # last assistant texts and tool calls
    python tools/agent_jobs.py stop NAME

The CLI is taken from ``$KFR_CLAUDE_CLI``, else ``claude`` on PATH, else the default
user install location. Exit codes: 0 ok, 2 bad input or tooling failure, 5 a job failed
(status only, when asked about one job).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS = None  # set by use_project(); there is deliberately no default


def use_project(project=None):
    """Set the jobs folder: ``<project>/agent-jobs``, else ``$KFR_AGENT_JOBS_DIR``; never the repository."""
    global JOBS
    if project:
        folder = Path(project).resolve() / 'agent-jobs'
    elif os.environ.get('KFR_AGENT_JOBS_DIR'):
        folder = Path(os.environ['KFR_AGENT_JOBS_DIR']).resolve()
    else:
        raise SystemExit('agent_jobs: name the project with --project ROOT; job data belongs to the project')
    if folder == ROOT or ROOT in folder.parents:
        raise SystemExit('agent_jobs: the jobs folder %s is inside the repository; give a project folder' % folder)
    JOBS = folder
    return folder

PROFILES = {
    'readonly': [
        'Read', 'Glob', 'Grep', 'WebSearch', 'WebFetch', 'TodoWrite',
        'Bash(python *)', 'Bash(node *)', 'Bash(git status*)', 'Bash(git diff*)',
        'Bash(git log*)', 'Bash(git show*)', 'Bash(ls *)', 'Bash(cat *)', 'Bash(head *)',
        'Bash(tail *)', 'Bash(grep *)', 'Bash(find *)', 'Bash(wc *)', 'Bash(sha256sum *)',
    ],
}
PROFILES['build'] = PROFILES['readonly'] + [
    'Edit', 'Write', 'NotebookEdit', 'Agent', 'Workflow', 'Skill',
    'Bash(git add *)', 'Bash(git commit *)', 'Bash(git worktree *)', 'Bash(git branch *)',
    'Bash(git switch *)', 'Bash(git checkout -b *)', 'Bash(git merge *)', 'Bash(git stash push *)',
    'Bash(mkdir *)', 'Bash(cp *)', 'Bash(mv *)', 'Bash(npm *)', 'Bash(npx *)',
    'Bash(curl *)', 'Bash(cd *)', 'Bash(echo *)', 'Bash(date*)', 'Bash(sort *)',
    'Bash(uniq *)', 'Bash(diff *)', 'Bash(sed *)', 'Bash(awk *)', 'Bash(tr *)', 'Bash(cut *)',
    'Bash(xargs *)', 'Bash(touch *)', 'Bash(unzip *)', 'Bash(zip *)', 'Bash(tar *)',
    'PowerShell(Get-*)', 'PowerShell(Test-Path *)', 'PowerShell(Start-Process *)',
]
DISALLOWED = [
    'Bash(git push*)', 'Bash(git reset --hard*)', 'Bash(git clean*)', 'Bash(git checkout -- *)',
    'Bash(git branch -D*)', 'Bash(git stash pop*)', 'Bash(git stash drop*)', 'Bash(rm -rf*)',
    'Bash(rm -r *)', 'PowerShell(Remove-Item*)', 'Bash(gh *)',
]
APPENDED = (
    'You run as a headless job started by the project lead, outside the interactive '
    'conversation. Nobody can answer a permission prompt: a denied tool means it is not '
    'allowed for this job; do the work another allowed way or report it. Do not commit '
    'or push unless your instruction says so. End with a short plain report: what was '
    'done, what was verified with which command, what is not done.'
)
_FLAGS = 0
if os.name == 'nt':
    _FLAGS = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
              | getattr(subprocess, 'CREATE_NO_WINDOW', 0))
_BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def cli_path():
    env = os.environ.get('KFR_CLAUDE_CLI')
    if env:
        return env
    found = shutil.which('claude')
    if found:
        return found
    default = Path.home() / '.local' / 'bin' / ('claude.exe' if os.name == 'nt' else 'claude')
    if default.exists():
        return str(default)
    raise SystemExit('agent_jobs: Claude Code CLI not found; set KFR_CLAUDE_CLI')


def _job(name):
    if not name or any(c in name for c in '/\\:.') or len(name) > 60:
        raise SystemExit(f'agent_jobs: bad job name {name!r}')
    return JOBS / name


def _read(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _write_status(d, **changes):
    st = _read(d / 'status.json', {}) or {}
    st.update(changes)
    tmp = d / 'status.json.tmp'
    tmp.write_text(json.dumps(st, indent=1), encoding='utf-8')
    for attempt in range(50):  # Windows refuses the replace while a reader has the file open
        try:
            os.replace(tmp, d / 'status.json')
            break
        except PermissionError:
            time.sleep(0.02)
    else:
        raise OSError('status.json stayed locked')
    return st


def _alive(pid):
    if not pid:
        return False
    if os.name == 'nt':
        out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'],
                             capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _spawn_detached(args, cwd):
    # the supervisor finds the same project jobs folder through the environment
    kw = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL, close_fds=True,
              env=dict(os.environ, KFR_AGENT_JOBS_DIR=str(JOBS)))
    if os.name == 'nt':
        try:
            return subprocess.Popen(args, creationflags=_FLAGS | _BREAKAWAY, **kw)
        except OSError:
            return subprocess.Popen(args, creationflags=_FLAGS, **kw)
    return subprocess.Popen(args, start_new_session=True, **kw)


def cmd_start(a):
    d = _job(a.name)
    if d.exists() and _alive((_read(d / 'status.json', {}) or {}).get('supervisor_pid')):
        raise SystemExit(f'agent_jobs: job {a.name} is running')
    text = Path(a.prompt_file).read_text(encoding='utf-8') if a.prompt_file else a.prompt
    if not text or not text.strip():
        raise SystemExit('agent_jobs: empty prompt')
    if a.profile not in PROFILES:
        raise SystemExit(f'agent_jobs: unknown profile {a.profile}')
    d.mkdir(parents=True, exist_ok=True)
    (d / 'prompt.md').write_text(text, encoding='utf-8')
    cwd = str(Path(a.cwd or ROOT).resolve())
    cfg = {'name': a.name, 'cwd': cwd, 'model': a.model, 'profile': a.profile,
           'cli': cli_path(), 'created': _now()}
    (d / 'job.json').write_text(json.dumps(cfg, indent=1), encoding='utf-8')
    (d / 'inbox.jsonl').touch()
    _write_status(d, state='starting', started=_now(), turns=0, delivered=0,
                  session_id=None, last_reply=None, error=None)
    p = _spawn_detached([sys.executable, str(Path(__file__).resolve()), '_run', a.name], cwd)
    _write_status(d, supervisor_pid=p.pid)
    print(f'started {a.name} (supervisor pid {p.pid}); files in {d}')
    return 0


def _run_turn(d, cfg, message, session_id):
    cli = [sys.executable, cfg['cli']] if cfg['cli'].endswith('.py') else [cfg['cli']]
    args = [*cli, '-p', '--output-format', 'stream-json', '--verbose',
            '--setting-sources', 'user,project,local',
            '--allowedTools', *PROFILES[cfg['profile']],
            '--disallowedTools', *DISALLOWED,
            '--append-system-prompt', APPENDED]
    if cfg.get('model'):
        args += ['--model', cfg['model']]
    if session_id:
        args += ['--resume', session_id]
    st = _write_status(d, state='working', turn_started=_now())
    with open(d / 'events.jsonl', 'a', encoding='utf-8') as ev, \
            open(d / 'stderr.log', 'a', encoding='utf-8') as err:
        proc = subprocess.Popen(args, cwd=cfg['cwd'], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=err, text=True,
                                encoding='utf-8', errors='replace')
        _write_status(d, cli_pid=proc.pid)
        proc.stdin.write(message)
        proc.stdin.close()
        result = None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            ev.write(line + '\n')
            ev.flush()
            try:
                e = json.loads(line)
            except ValueError:
                continue
            upd = {'last_event': _now(), 'last_event_type': e.get('type')}
            if e.get('session_id'):
                upd['session_id'] = e['session_id']
            if e.get('type') == 'result':
                result = e
                upd.update(last_reply=(e.get('result') or '')[-4000:],
                           cost_usd=round((st.get('cost_usd') or 0) + (e.get('total_cost_usd') or 0), 4),
                           error=e.get('subtype') if e.get('is_error') else None)
            _write_status(d, **upd)
        code = proc.wait()
    st = _read(d / 'status.json', {})
    _write_status(d, turns=(st.get('turns') or 0) + 1, cli_pid=None, last_exit=code)
    return code, result


def cmd_run(a, first=None):
    d = _job(a.name)
    cfg = _read(d / 'job.json')
    message = first if first is not None else (d / 'prompt.md').read_text(encoding='utf-8')
    try:
        while True:
            st = _read(d / 'status.json', {})
            if st.get('stop_requested'):
                _write_status(d, state='stopped', ended=_now())
                return 0
            code, result = _run_turn(d, cfg, message, st.get('session_id'))
            st = _read(d / 'status.json', {})
            if st.get('stop_requested'):
                _write_status(d, state='stopped', ended=_now())
                return 0
            if code != 0 and not st.get('session_id'):
                _write_status(d, state='failed', ended=_now(), error=f'CLI exit {code}; see stderr.log')
                return 5
            inbox = [l for l in (d / 'inbox.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
            done = st.get('delivered') or 0
            if done < len(inbox):
                message = json.loads(inbox[done])['text']
                _write_status(d, delivered=done + 1)
                continue
            state = 'failed' if (code != 0 or (result or {}).get('is_error')) else 'done'
            _write_status(d, state=state, ended=_now())
            return 0 if state == 'done' else 5
    except Exception as exc:  # the supervisor must leave a truthful status behind
        _write_status(d, state='failed', ended=_now(), error=f'supervisor: {exc!r}')
        return 2


def cmd_send(a):
    d = _job(a.name)
    if not (d / 'job.json').exists():
        raise SystemExit(f'agent_jobs: no job {a.name}')
    text = Path(a.file).read_text(encoding='utf-8') if a.file else a.text
    if not text or not text.strip():
        raise SystemExit('agent_jobs: empty message')
    with open(d / 'inbox.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps({'at': _now(), 'text': text}) + '\n')
    st = _read(d / 'status.json', {})
    if st.get('state') in ('done', 'failed') and not _alive(st.get('supervisor_pid')):
        # finished job: restart the supervisor; it resumes the session with the queued message
        _write_status(d, state='resuming')
        p = _spawn_detached([sys.executable, str(Path(__file__).resolve()), '_resume', a.name],
                            _read(d / 'job.json')['cwd'])
        _write_status(d, supervisor_pid=p.pid)
        print(f'{a.name}: job had ended; resumed with your message (pid {p.pid})')
    else:
        print(f'{a.name}: queued; delivered when the current turn ends')
    return 0


def cmd_resume(a):
    """Restart the loop for a finished job, beginning with the next queued message."""
    d = _job(a.name)
    st = _read(d / 'status.json', {})
    inbox = [l for l in (d / 'inbox.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
    done = st.get('delivered') or 0
    if done >= len(inbox):
        _write_status(d, state=st.get('state') if st.get('state') != 'resuming' else 'done')
        return 0
    _write_status(d, delivered=done + 1)
    return cmd_run(a, first=json.loads(inbox[done])['text'])


def _summary(name):
    d = JOBS / name
    st = _read(d / 'status.json', {}) or {}
    alive = _alive(st.get('supervisor_pid'))
    state = st.get('state')
    if state in ('starting', 'working', 'resuming') and not alive:
        state = f'{state} BUT SUPERVISOR GONE'
    inbox = [l for l in (d / 'inbox.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()] \
        if (d / 'inbox.jsonl').exists() else []
    return state, st, len(inbox) - (st.get('delivered') or 0)


def cmd_status(a):
    names = [a.name] if a.name else sorted(p.name for p in JOBS.glob('*') if (p / 'job.json').exists())
    if not names:
        print('no jobs')
        return 0
    worst = 0
    for n in names:
        if not (JOBS / n / 'job.json').exists():
            raise SystemExit(f'agent_jobs: no job {n}')
        state, st, queued = _summary(n)
        print(f'{n}: {state}; turns {st.get("turns", 0)}; last activity {st.get("last_event") or st.get("started")}'
              f'; queued {queued}; session {(st.get("session_id") or "-")[:8]}'
              + (f'; cost ${st["cost_usd"]}' if st.get('cost_usd') else '')
              + (f'; error {st["error"]}' if st.get('error') else ''))
        if a.name and st.get('last_reply'):
            print('--- last reply ---\n' + st['last_reply'][-1500:])
        if 'failed' in (state or '') or 'GONE' in (state or ''):
            worst = 5
    return worst if a.name else 0


def cmd_tail(a):
    d = _job(a.name)
    out = []
    try:
        lines = (d / 'events.jsonl').read_text(encoding='utf-8').splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') != 'assistant':
            continue
        for c in (e.get('message') or {}).get('content') or []:
            if c.get('type') == 'text' and c.get('text', '').strip():
                out.append('text: ' + c['text'].strip().replace('\n', ' ')[:300])
            elif c.get('type') == 'tool_use':
                inp = c.get('input') or {}
                hint = inp.get('description') or inp.get('command') or inp.get('file_path') or ''
                out.append(f'tool: {c.get("name")} {str(hint)[:160]}')
    print('\n'.join(out[-a.n:]) or '(nothing yet)')
    return 0


def cmd_stop(a):
    d = _job(a.name)
    st = _write_status(d, stop_requested=True)
    for key in ('cli_pid', 'supervisor_pid'):
        pid = st.get(key)
        if pid and _alive(pid):
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
            else:
                os.kill(pid, 15)
    _write_status(d, state='stopped', ended=_now())
    print(f'{a.name}: stopped')
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--project', help='the project folder whose agent-jobs/ holds the jobs')
    sub = p.add_subparsers(dest='cmd', required=True)
    _add = sub.add_parser
    sub.add_parser = lambda name, **kw: _add(name, parents=[common], **kw)
    s = sub.add_parser('start')
    s.add_argument('name')
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument('--prompt-file')
    g.add_argument('--prompt')
    s.add_argument('--cwd')
    s.add_argument('--model')
    s.add_argument('--profile', default='build')
    s = sub.add_parser('send')
    s.add_argument('name')
    s.add_argument('text', nargs='?')
    s.add_argument('--file')
    s = sub.add_parser('status')
    s.add_argument('name', nargs='?')
    s = sub.add_parser('tail')
    s.add_argument('name')
    s.add_argument('-n', type=int, default=8)
    s = sub.add_parser('stop')
    s.add_argument('name')
    for hidden in ('_run', '_resume'):
        sub.add_parser(hidden).add_argument('name')
    a = p.parse_args(argv)
    use_project(a.project)
    return {'start': cmd_start, 'send': cmd_send, 'status': cmd_status, 'tail': cmd_tail,
            'stop': cmd_stop, '_run': cmd_run, '_resume': cmd_resume}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
