"""Keep provider tooling outside projects while native conversation data stays inside.

Runtime directories link inward to data directories, never the reverse. Existing
credentials are not copied: Codex signs the new runtime home in through its own CLI.
"""
import hashlib
import os
from pathlib import Path
import subprocess

DATA_DIRECTORIES = ('sessions', 'archived_sessions', 'sqlite', 'logs', 'log', 'thread-writer-locks')


def runtime_home(state_home, project_root=None):
    state = Path(state_home).resolve()
    base = Path(os.environ.get('KFR_CODEX_RUNTIME_HOME') or Path.home()/'.kfr'/'codex-runtime').resolve()
    root = Path(project_root).resolve() if project_root else state
    if base.is_relative_to(root):
        raise ValueError('Codex runtime tooling must be outside the project')
    key = hashlib.sha256(os.path.normcase(str(state)).encode()).hexdigest()[:24]
    return base/key


def prepare(state_home, project_root=None):
    """Create an isolated runtime home whose conversation directories point into the project."""
    state = Path(state_home).resolve()
    home = runtime_home(state, project_root)
    home.mkdir(parents=True, exist_ok=True)
    for name in DATA_DIRECTORIES:
        target = state/name; target.mkdir(parents=True, exist_ok=True)
        if target.resolve() != target:
            raise ValueError('Native chat data directory must not redirect outside its state home')
        link = home/name
        if link.exists() or link.is_symlink():
            if link.resolve() != target:
                raise ValueError('Runtime data link conflicts with project state: ' + name)
            continue
        if os.name == 'nt':
            command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                       'New-Item -ItemType Junction -Path $env:KFR_LINK_PATH -Target $env:KFR_TARGET_PATH -ErrorAction Stop | Out-Null']
            subprocess.run(command, env=dict(os.environ, KFR_LINK_PATH=str(link), KFR_TARGET_PATH=str(target)),
                           check=True, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            link.symlink_to(target, target_is_directory=True)
        if link.resolve() != target:
            raise ValueError('Runtime data link did not resolve to project state: ' + name)
    return home


def environment(state_home, project_root=None):
    home = prepare(state_home, project_root)
    return dict(os.environ, CODEX_HOME=str(home), CODEX_SQLITE_HOME=str(Path(state_home).resolve()/'sqlite'))


def migrate(root, archive_path):
    """Archive and retire old provider tooling only after the new home is signed in.

    The project chat lock excludes running server turns. Credentials and native
    conversation files are never moved or deleted. Other project tooling refuses
    this operation instead of being swept into a provider migration.
    """
    import json
    import shutil
    from . import codex_chat
    from .. import project_data
    root = Path(root).resolve()
    data = json.loads((root/'review-chat.json').read_bytes())
    service = codex_chat.configured(root)
    if service is None: raise ValueError('Project chat is not configured')
    try:
        state = codex_chat._codex_home(root, data)
        home = prepare(state, root)
        signed, _detail = codex_chat.codex_login_status(root, data)
        if not signed:
            raise ValueError('Sign the isolated runtime in with codex_chat login before migrating; existing credentials remain untouched')
        inventory = project_data.inventory(root)
        allowed = [state/'plugins', state/'skills']
        if any(not any((root/name).is_relative_to(p) for p in allowed) for name in inventory):
            raise ValueError('Project has tooling outside the provider cache; audit and archive it separately')
        if not inventory: return dict(retired=0, runtime=str(home))
        receipt = project_data.archive(root, archive_path)
        for directory in allowed:
            if not directory.exists(): continue
            for source in directory.rglob('*'):
                if not source.is_file(): continue
                source.resolve().relative_to(state)
                target = home/source.relative_to(state)
                if target.exists() and target.read_bytes() != source.read_bytes():
                    raise ValueError('Runtime cache conflicts with archived source: ' + str(source.relative_to(state)))
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists(): shutil.copyfile(source, target)
        # Verify the retained executable copies before retiring the archived originals.
        for name, record in inventory.items():
            target = home/(root/name).relative_to(state)
            if project_data.sha(target.read_bytes()) != record['sha256']:
                raise ValueError('Runtime tooling copy differs from archive')
        result = project_data.retire(root, archive_path, receipt['sha256'])
        return dict(result, runtime=str(home))
    finally:
        service.close()
