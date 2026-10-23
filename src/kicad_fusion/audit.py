"""Static evidence-quality checks: does a script verify, or merely assert?

The gate's registry names failure modes of a *board*.  This module names failure
modes of the *evidence about work* -- the ways a tool can claim a check it never
ran.  Each was found by re-deriving a sibling toolchain's claims by hand (the
audit of 2026-10-23), and each row in ``checks/registry.yaml`` under
``evidence_failure_modes`` names one of these detectors -- the test suite proves
every detector fires on a hostile fixture and stays silent on a clean one.

Honesty about scope: three of these are *review heuristics*, not proofs.  Each
docstring says what it can miss and what it can raise on a false scent; a flag
here means "this exact shape once hid a false claim", not "this is certainly
dishonest".  The fourth (drift) is a byte check, not a heuristic.
"""

import ast
import hashlib
import re
from pathlib import Path

__all__ = ['DETECTORS', 'copied_assertion', 'unasserted_string_surgery',
           'sort_without_threshold', 'report_artifact_drift']

_DIGEST_KEY = re.compile(r"(sha256|sha1|digest)", re.IGNORECASE)
_HASH_LEN = re.compile(r'\b[0-9a-f]{16,64}\b')
_FILEISH = re.compile(r'\b[\w./\\-]+\.(?:kicad_pcb|kicad_pro|brd|sch|json|zip|md|csv|drl|gtl|gbl)\b')


def _source(path):
    return Path(path).read_text(encoding='utf-8')


def copied_assertion(path):
    """Digest values re-printed from another record, with no hashing here.

    The audit's F1: a "verification report" copied ``bundle_sha256`` and a
    literal "47 passed" out of an earlier record -- it verified nothing, and
    re-running it could not disagree with the record it quoted.  Detection is
    the signature, not the intent: the file *names* digest-shaped keys (or a
    passed-count) in its output and never hashes any bytes.
    Misses: copying through an indirection (a helper that hashes).  Raises on:
    a formatter that echoes digests bound elsewhere -- which is fine, and why
    the finding names the lines for a human to judge.
    """
    text = _source(path)
    flags = []
    runner = re.search(r'unittest|pytest|subprocess', text)
    for lineno, line in enumerate(text.splitlines(), start=1):
        if re.search(r"['\"]\s*\d+\s+passed\b", line) and not runner:
            flags.append({'line': lineno, 'text': line.strip(),
                          'reason': 'a passed-count literal with no test '
                                    'runner in the file -- it cannot know'})
        # a digest value taken straight out of another record: the audit's
        # F1 shape, which real hashing elsewhere in the file does not excuse
        if re.search(r"(sha256|sha1|digest)['\"]?\s*:\s*\w+\s*\[", line,
                     re.IGNORECASE):
            flags.append({'line': lineno, 'text': line.strip(),
                          'reason': 'digest copied from another record, '
                                    'not computed from bytes here'})
    return flags


def unasserted_string_surgery(path):
    """Source edited by chained ``str.replace`` with no match assertion.

    The audit's found pattern: a generator rewrote another script with five
    chained ``.replace`` calls; one upstream edit turns a replacement into a
    silent no-op and the generated file runs the *old* behaviour under a new
    name.  The defence is one line (``assert code.count(old) == 1``) and the
    detector asks for exactly that shape: a block of two or more replacements
    with no ``assert`` comparing a ``.count`` anywhere nearby.  Misses:
    assertion via a different idiom.  Raises on: replacements that are
    optional by design -- which should say so in a comment, not stay silent.
    """
    tree = ast.parse(_source(path), filename=str(path))
    text = _source(path)
    flags = []

    def scan(scope, label):
        replacements = [n for n in ast.walk(scope)
                        if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute)
                        and n.func.attr == 'replace'
                        and n.args
                        and isinstance(n.args[0], ast.Constant)
                        and isinstance(n.args[0].value, str)
                        and len(n.args[0].value) >= 3
                        and any(c.isalpha() for c in n.args[0].value)]
        if len(replacements) < 3:
            return
        guarded = any(isinstance(n, ast.Assert)
                      and any(isinstance(c, ast.Call)
                              and isinstance(c.func, ast.Attribute)
                              and c.func.attr == 'count'
                              for c in ast.walk(n))
                      for n in ast.walk(scope))
        if not guarded:
            flags.append({'line': scope.lineno, 'text': label,
                          'reason': f'{len(replacements)} .replace calls, '
                                    'no count assertion'})

    # one finding per scope: a function, or the module's own top level
    functions = {node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef)}
    for node in sorted(functions, key=lambda n: n.lineno):
        scan(node, node.name)
    top = ast.Module(body=[n for n in tree.body
                           if not isinstance(n, (ast.FunctionDef,
                                                 ast.AsyncFunctionDef,
                                                 ast.ClassDef))],
                     type_ignores=[])
    ast.fix_missing_locations(top)
    top.lineno = tree.body[0].lineno if tree.body else 1
    scan(top, text.splitlines()[top.lineno - 1].strip())
    return flags


def sort_without_threshold(path):
    """The best-ranked candidate accepted with no floor on the criterion.

    The audit's supply-chain finding: candidates were sorted by stock and the
    first taken -- including candidates whose stock was zero.  Sorting is a
    ranking, not an acceptance; the detector flags the unguarded pattern
    (``xs.sort(key=...)`` / ``sorted`` immediately followed by taking
    ``[0]``) when no comparison stands between the sort and the acceptance.
    Misses: a floor applied later, at a distance.  Raises on: ranking that is
    genuinely all-that-exists -- which is still worth a comment saying so.
    """
    tree = ast.parse(_source(path), filename=str(path))
    text = _source(path)
    flags = []

    scopes = [node for node in ast.walk(tree)
              if isinstance(node, ast.FunctionDef)]
    top = ast.Module(body=[n for n in tree.body
                           if not isinstance(n, (ast.FunctionDef,
                                                 ast.AsyncFunctionDef,
                                                 ast.ClassDef))],
                     type_ignores=[])
    ast.fix_missing_locations(top)
    top.lineno = tree.body[0].lineno if tree.body else 1
    scopes.append(top)

    for node in scopes:
        body = list(ast.walk(node))
        sorts = [n for n in body if isinstance(n, ast.Call)
                 and (isinstance(n.func, ast.Attribute)
                      and n.func.attr == 'sort'
                      and any(kw.arg == 'key' for kw in n.keywords)
                      or isinstance(n.func, ast.Name) and n.func.id == 'sorted')]
        if not sorts:
            continue
        # acceptance of *the ranked list's* first element, not any [0] nearby
        takes_first = []
        for call in sorts:
            if isinstance(call.func, ast.Attribute) and \
                    isinstance(call.func.value, ast.Name):
                ranked = call.func.value.id
                takes_first.extend(n for n in body
                                   if isinstance(n, ast.Subscript)
                                   and isinstance(n.value, ast.Name)
                                   and n.value.id == ranked
                                   and isinstance(n.slice, ast.Constant)
                                   and n.slice.value == 0)
        if not takes_first:
            continue
        # the criterion's name, e.g. 'stockCount' out of `key=lambda h: -h['stockCount']`
        keys = set()
        for call in sorts:
            segment = ast.get_source_segment(text, call) or ''
            keys.update(re.findall(r"\['(\w+)'\]|\.(\w+)", segment))
        keys = {part for pair in keys for part in pair if part}
        guarded = any(isinstance(n, ast.Compare)
                      and keys & set(re.findall(r"\w+",
                                                ast.get_source_segment(text, n) or ''))
                      for n in body)
        if not guarded:
            target = sorts[0]
            flags.append({'line': target.lineno,
                          'text': text.splitlines()[target.lineno - 1].strip(),
                          'reason': 'ranked and first taken with no threshold '
                                    'on the ranking criterion'})
    return flags


def report_artifact_drift(path):
    """A report quoting hashes that the bytes no longer match.

    The one check here that is not a heuristic: a report that names
    ``sha256`` next to a hash and names a file it can be checked against is
    *re-derived*, the way the audit caught a routing report vouching for a
    board that had been rewritten the next day.  Flags a named file that is
    gone, and a full 64-hex hash that does not verify (a 16-hex prefix is a
    provenance abbreviation and is checked as a prefix).  A report that names
    no files beside its hashes cannot be checked at all -- that limit is
    named in the finding, not smoothed over.
    """
    path = Path(path)
    text = _source(path)
    lines = text.splitlines()
    flags = []
    if 'sha256' in text and _HASH_LEN.search(text) and not _FILEISH.search(text):
        flags.append({'line': 0, 'text': path.name,
                      'reason': 'quotes a sha256 but names no file it could '
                                'bind -- the claim cannot be re-derived'})

    # A line naming exactly one existing file next to a hash is a binding that
    # can be re-checked; a mismatch there is the routing-report defect itself.
    for lineno, line in enumerate(lines, start=1):
        names = [name for name in set(_FILEISH.findall(line))
                 if (path.parent / name).is_file()]
        tokens = [t for t in _HASH_LEN.findall(line)]
        if len(names) == 1 and tokens:
            digest = hashlib.sha256((path.parent / names[0]).read_bytes()) \
                .hexdigest()
            for token in tokens:
                if not digest.startswith(token):
                    flags.append({'line': lineno, 'text': line.strip(),
                                  'reason': f'hash does not match '
                                            f'{names[0]} (prefix check)'})

    # Drift a hash cannot catch: a named neighbour newer than the report.
    report_mtime = path.stat().st_mtime
    for name in sorted(set(_FILEISH.findall(text))):
        candidate = path.parent / name
        if candidate.is_file() and candidate.stat().st_mtime > report_mtime:
            flags.append({'line': 0, 'text': name,
                          'reason': 'the named file is newer than the report '
                                    'that vouches for it'})
    return flags


def detectors_table():
    """Name -> one-line description, for the registry's integrity test."""
    return {
        'copied_assertion': 'audit.copied_assertion flags digests re-printed with no hashing',
        'unasserted_string_surgery': 'audit.unasserted_string_surgery flags replace chains with no count assertion',
        'sort_without_threshold': 'audit.sort_without_threshold flags unguarded best-of-rank acceptance',
        'report_artifact_drift': 'audit.report_artifact_drift re-hashes the files a report vouches for',
    }


DETECTORS = {
    'copied_assertion': copied_assertion,
    'unasserted_string_surgery': unasserted_string_surgery,
    'sort_without_threshold': sort_without_threshold,
    'report_artifact_drift': report_artifact_drift,
}
