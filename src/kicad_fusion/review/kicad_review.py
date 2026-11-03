"""KiCad review package verification and local native launch (row 1.6).

Adoption of the sibling's measured implementation, generalized: only a
verified archive linked by the current page can be opened; the opening is an
explicit click, never a page-load side effect; the editable workspace is
separate from the immutable release and is never reset on reopening.

Laws carried (each measured in the source project first):
  * the archive must self-verify: safe members only (no traversal, no
    symlink, no duplicate entries, size cap), exactly one manifest, the
    file set must equal the manifest's with matching member hashes;
  * the package binds the review's source design by sha256 — board and
    schematic — in BOTH the linking document and the embedded manifest
    (the embedded files must not silently claim another design);
  * the KiCad 10 live-update identity audit result travels in the package:
    when it is unverified the page never promises F8 — the panel shows the
    download path and says so (the source project measured F8 duplicating
    every footprint on a wrongly-audited identity; shipping the button
    ships the disaster);
  * the workspace copy is extracted under ``.tools/kicad-workspaces/`` keyed
    by the archive's sha256 with a ``workspace-source.json`` marker; a moved
    or tampered workspace is an error, never silently rebuilt (user edits
    are the reason it exists);
  * KiCad runs with isolated config/document homes under the review root —
    no user profile is touched, no other application is controlled.

Generational verification chains (the source project's
readback/projection/layer-name parents) are NOT supported here yet: a
package that carries parent generations is refused — an unported clause is
a refusal, not a guess. Their per-generation update proofs
(noop/edit/viewer/full-geometry) ride the same rule: absent proofs render
honestly in the panel as unverified; launch needs the identity audit
regardless of them.
"""
from pathlib import Path, PurePosixPath
import hashlib
import json
import threading
import zipfile

LOCK = threading.Lock()
ARCHIVE_SIZE_CAP = 250_000_000


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_member(name):
    """An archive member path that cannot escape or smuggle."""
    path = PurePosixPath(name)
    if not name or '\\' in name or path.is_absolute() \
            or any(x in ('..', '') or ':' in x for x in path.parts):
        raise ValueError('Unsafe KiCad archive entry')
    return path


def inspect_archive(path):
    """(manifest, prefix): the archive's full self-verification."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len({n.casefold() for n in names}):
            raise ValueError('Duplicate KiCad archive entries')
        if sum(i.file_size for i in archive.infolist()) > ARCHIVE_SIZE_CAP:
            raise ValueError('KiCad archive exceeds size limit')
        for info in archive.infolist():
            safe_member(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Symlinks are not project files')
        manifests = [n for n in names if n.endswith('/project-manifest.json')]
        if len(manifests) != 1:
            raise ValueError('Expected one project manifest')
        key = manifests[0]
        prefix = key.rsplit('/', 1)[0] + '/'
        doc = json.loads(archive.read(key))
        expected = {prefix + name for name in doc['files']} | {key}
        if expected != set(names):
            raise ValueError('KiCad archive file set differs from manifest')
        for name, digest in doc['files'].items():
            safe_member(name)
            if hashlib.sha256(archive.read(prefix + name)).hexdigest() != digest:
                raise ValueError('KiCad member changed: ' + name)
        for role in ('project', 'board', 'schematic'):
            if doc.get(role) not in doc['files'] or '/' in doc[role]:
                raise ValueError('Invalid project entrypoint')
        return doc, prefix


def verify_doc(root, doc, *, board_sha=None, schematic_sha=None):
    """The linking document's verification against the current review.

    The archive bytes must match their record, the package must bind THIS
    review's source design in both the link and the embedded manifest, and
    the live-update identity audit must be recorded (True or honestly
    False — absent is the refusal, because the panel cannot say "F8 works"
    about a number nobody measured).

    The schematic binding has two honest shapes: the package embeds the
    SAME schematic the review declares (full equality), or the package's
    native schematic DERIVES from the review's truth — recorded explicitly
    as ``derived_from_schematic_sha256`` in both doc and manifest. An
    underived mismatch is refused: guessing would let the page hand its
    reviewer a schematic the review never pinned."""
    if 'readback_parent' in doc or 'verification_parent' in doc:
        raise ValueError('This project carries a verification-parent chain, '
                         'which is not supported here; rebuild the package fresh')
    archive = (Path(root) / doc['archive']['path']).resolve()
    archive.relative_to(Path(root).resolve())
    if sha(archive) != doc['archive']['sha256']:
        raise ValueError('Stale KiCad archive')
    if doc.get('board_sha256') != board_sha:
        raise ValueError('KiCad review belongs to another source')
    manifest, prefix = inspect_archive(archive)
    if manifest.get('board_sha256') != board_sha:
        raise ValueError('KiCad embedded source identity differs')
    derived = doc.get('derived_from_schematic_sha256')
    if doc.get('schematic_sha256') != schematic_sha:
        if derived is None:
            raise ValueError('KiCad review belongs to another source '
                             '(the package schematic does not derive from '
                             'the review\'s declared schematic)')
        if derived != schematic_sha \
                or manifest.get('derived_from_schematic_sha256') != derived:
            raise ValueError('The KiCad package\'s derivation is recorded but '
                             'does not bind this review\'s schematic')
    if 'identity' not in doc or 'live_update_paths' not in doc['identity']:
        raise ValueError('The KiCad package carries no live-update identity audit')
    return manifest, prefix


def executable():
    """The KiCad 10 IDE executable, via KFR_KICAD_ROOT."""
    import os
    root = os.environ.get('KFR_KICAD_ROOT')
    if not root:
        return None
    exe = Path(root) / 'bin' / 'kicad.exe'
    return exe if exe.is_file() else None


def open_project(root, doc, *, launch=None):
    """Open the verified package's editable workspace copy in KiCad.

    Never overwrites user edits, never restores old backups, never
    controls another application. Returns the launch record."""
    import os
    import subprocess
    if launch is None:
        launch = subprocess.Popen
    archive = (Path(root) / doc['archive']['path']).resolve()
    archive.relative_to(Path(root).resolve())
    if sha(archive) != doc['archive']['sha256']:
        raise ValueError('KiCad download changed')
    manifest, prefix = inspect_archive(archive)
    exe = executable()
    if not exe:
        raise ValueError('KiCad 10 was not found here; download the complete project ZIP')
    root = Path(root)
    base = root / '.tools/kicad-workspaces' / doc['archive']['sha256']
    project = base / prefix / manifest['project']
    with LOCK:
        base.resolve().relative_to(root.resolve())
        marker = base / 'workspace-source.json'
        if base.exists():
            if not marker.exists() or json.loads(marker.read_bytes())['archive_sha256'] \
                    != doc['archive']['sha256']:
                raise ValueError('Incomplete KiCad workspace; preserve it for inspection')
            if not project.exists():
                raise ValueError('Editable project was moved or deleted; '
                                 'the workspace was not reset')
        else:
            base.mkdir(parents=True)
            with zipfile.ZipFile(archive) as z:
                z.extractall(base)
            marker.write_text(json.dumps(dict(
                archive_sha256=doc['archive']['sha256'],
                project=project.relative_to(base).as_posix())), encoding='utf-8')
        project.resolve().relative_to(base.resolve())
        env = os.environ.copy()
        env.update(dict(KICAD_CONFIG_HOME=str(root / '.tools/kicad-learning/config'),
                        KICAD_DOCUMENTS_HOME=str(root / '.tools/kicad-learning/documents')))
        # English in the private profile only (env.english_kicad_config); the
        # user's own KiCad and Windows language stay as they are.
        from .. import env as kicad_env
        kicad_env.english_kicad_config(root / '.tools/kicad-learning/config')
        child = launch([str(exe), str(project)], cwd=str(project.parent), env=env)
    return dict(opened=True, project=str(project), pid=child.pid,
                editable_copy=True, live_update_paths=doc['identity']['live_update_paths'])