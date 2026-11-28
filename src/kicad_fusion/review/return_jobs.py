"""Run the owner's read-backs from the review page: one button per source, one job at a time.

``fusion``: the newest returned Fusion archive (``*.f3z``) the owner dropped into the
project's ``inbox/`` (the page chat saves drops under ``inbox/chat/``), with the newest
managed library (``*.flbr``) from the same folder, read back by ``review.fusion_readback``
and published. ``kicad``: the owner's saved edits in the editable KiCad copy of the current
package, read back by ``review.kicad_readback`` and published.

The HTTP client names only the kind; the file is chosen here, inside the project root, by
modification time, and reported back by name and sha256 -- a client never supplies a path or
a command. Each job runs as its own process (a failure cannot take the review server down);
its output and exit code are kept under ``.tools/review-returns/``.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

from .schematic_revision import sha

KINDS = ('fusion', 'kicad')


def newest(root, pattern):
    files = [p for p in (Path(root) / 'inbox').rglob(pattern) if p.is_file()]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


class ReturnJobs:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.base = self.root / '.tools' / 'review-returns'
        self.lock = threading.Lock()
        self.last = None

    def status(self):
        with self.lock:
            design = newest(self.root, '*.f3z')
            return dict(job=self.last, inbox=dict(
                fusion=dict(name=design.name, sha256=sha(design),
                            saved=time.strftime('%Y-%m-%d %H:%M', time.localtime(design.stat().st_mtime))) if design else None))

    def start(self, kind):
        if kind not in KINDS:
            raise ValueError('Unknown read-back kind')
        with self.lock:
            if self.last and self.last['state'] == 'running':
                raise ValueError('A read-back is already running')
            command = [sys.executable, '-m', 'kicad_fusion.review.%s_readback' % kind, '--root', str(self.root), '--publish']
            source = None
            if kind == 'fusion':
                design = newest(self.root, '*.f3z')
                if design is None:
                    raise ValueError('No returned Fusion file (*.f3z) in the inbox; drop it into the page chat first')
                from .fusion_readback import sole_library
                library = sole_library(design)        # several beside it: refused, never the newest
                command += ['--design', str(design)] + (['--library', str(library)] if library else [])
                source = dict(design=design.relative_to(self.root).as_posix(), sha256=sha(design),
                              library=library.relative_to(self.root).as_posix() if library else None)
            identity = uuid.uuid4().hex[:12]
            self.base.mkdir(parents=True, exist_ok=True)
            job = dict(id=identity, kind=kind, state='running', started=time.strftime('%H:%M:%S'), source=source)
            self.last = job
        def run():
            log = self.base / (identity + '.log')
            result = subprocess.run(command, capture_output=True, text=True, env=dict(os.environ),
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            log.write_text(result.stdout + result.stderr, encoding='utf-8')
            text = result.stdout
            # The command's report is its last JSON document (a check may print one before it).
            start = text.rfind(chr(10) + '{' + chr(10)) + 1 if (chr(10) + '{' + chr(10)) in text else text.find('{')
            try:
                report = json.loads(text[start:]) if start >= 0 else {}
            except ValueError:
                report = {}
            with self.lock:
                job.update(state='complete' if result.returncode in (0, 5) else 'failed', exit_code=result.returncode,
                           finished=time.strftime('%H:%M:%S'), log=log.relative_to(self.root).as_posix(),
                           error=report.get('error'), published=bool(report.get('publication')),
                           changed=report.get('changed', True), reason=report.get('reason'))
        threading.Thread(target=run, daemon=True).start()
        return job
