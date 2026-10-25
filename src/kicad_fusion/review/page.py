"""Assemble the combined review page from the owned template.

Template + data blob, following the review-page doctrine in
``skills/design-review-page``: the placeholder marker lives on its own whole
line and is replaced by one complete statement; every claim comes from the
policy/evidence inputs bound by the preparation, nothing is computed in the
browser.  The page must also open from ``file://`` -- the download guard is
inlined, not referenced.
"""
import json
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
MODEL_MARKER = '/*__MODEL_LINE__*/'
GUARD_MARKER = '/*__GUARD_LINE__*/'
DOWNLOADS_MARKER = '/*__DOWNLOADS_LINE__*/'
BOARD_CSS_MARKER = '/*__BOARD_CSS_LINE__*/'
BOARD_BLOBS_MARKER = '/*__BOARD_BLOBS_LINE__*/'
BOARD_ASSETS_MARKER = '/*__BOARD_ASSETS_LINE__*/'
BOARD_ASSET_FILES = ('board_viewer.js', 'findings_display.js', 'findings_labels.js', 'display_controls.js')
BOARD_CSS_FILES = ('board_view.css', 'findings_display.css', 'display_controls.css')


def _load(name):
    text = (ASSETS / name).read_text(encoding='utf-8')
    if not text:
        raise ValueError('Template content is empty: ' + name)
    return text


def merged_findings(reports, board_sha256):
    """One display report across all bound findings roles.

    The findings panel consumes a single FINDING_REVIEW blob; role reports
    stay separate evidence in the preparation.  Ids must stay unique across
    roles -- a clash is a build error, not a rename, because assignment history
    is keyed by id.
    """
    findings = []
    for report in reports:
        for f in report.get('findings', []):
            findings.append(f)
    ids = [f['id'] for f in findings]
    if len(ids) != len(set(ids)):
        raise ValueError('Finding ids must be unique across bound reports')
    if not findings:
        return None
    from .tasks import review_id
    merged = {'schema_version': 1, 'board_sha256': board_sha256, 'findings': findings,
              'scope': 'Merged display report; per-role reports in this preparation are the evidence.'}
    merged['review_id'] = review_id(merged)
    return merged


def _esc(s):
    return str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;') \
        .replace('>', '&gt;').replace('"', '&quot;').replace("'", '&#39;')


def _downloads_html(downloads):
    if not downloads:
        return '<li class="muted">none declared</li>'
    return ''.join(f'<li><a download data-sha256="{_esc(d["sha256"])}" href="{_esc(d["href"])}">'
                   f'{_esc(d["name"])}</a> <code>{_esc(d["sha256"][:16])}…</code></li>'
                   for d in downloads)


def downloads_with_href(root, prep, downloads):
    rows = []
    depth = len(prep.relative_to(root).parts)
    for role, rec in downloads.items():
        rows.append({'role': role, 'path': rec['path'], 'sha256': rec['sha256'],
                     'name': Path(rec['path']).name,
                     'href': ('../' * depth) + rec['path']})
    return rows


def payload(root, prep, source, workflow, checks, findings, missing_inputs, downloads,
            board=None, findings_review=None):
    return {
        'schema_version': 1,
        'title': source.get('title') or ('Release review — ' + source['review_id']),
        'eyebrow': 'release review · ' + source['kind'] + ' · ' + source['review_id'],
        'scope': source.get('scope', ''),
        'missing_inputs': list(missing_inputs),
        'workflow': workflow,
        'checks': checks,
        'findings': findings,
        'previous_choices': None,
        'downloads': downloads_with_href(root, prep, downloads),
        'source': {'review_id': source['review_id'], 'kind': source['kind'],
                   'fingerprint': source.get('fingerprint', '')},
        'service': source.get('service', 'review-server'),
        'board': board,
        'findings_review': findings_review,
    }


def write(root, prep, data, alias_names=()):
    template = _load('release_review.html')
    for marker in (MODEL_MARKER, GUARD_MARKER, DOWNLOADS_MARKER,
                   BOARD_CSS_MARKER, BOARD_BLOBS_MARKER, BOARD_ASSETS_MARKER):
        if template.count(marker) != 1:
            raise ValueError('Review template lost or duplicated a whole-line marker: ' + marker)
    blob = json.dumps(data, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
    board_blob = data.get('board')
    blobs_lines = ''
    if board_blob is not None:
        board_json = json.dumps(board_blob, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
        blobs_lines = 'const DATA = ' + board_json + ';\nconst FINDING_REVIEW = ' \
            + (json.dumps(data.get('findings_review'), separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
               if data.get('findings_review') else 'null') + ';'
    assets_lines = ''
    if board_blob is not None:
        assets_lines = '\n'.join(_load(name) for name in BOARD_ASSET_FILES)
    css_lines = '\n'.join(_load(name) for name in BOARD_CSS_FILES)
    page = (template
            .replace(MODEL_MARKER, 'D = ' + blob + ';')
            .replace(BOARD_CSS_MARKER, css_lines)
            .replace(BOARD_BLOBS_MARKER, blobs_lines)
            .replace(BOARD_ASSETS_MARKER, assets_lines)
            .replace(DOWNLOADS_MARKER, _downloads_html(data['downloads'])))
    for marker in (MODEL_MARKER, BOARD_CSS_MARKER, BOARD_BLOBS_MARKER,
                   BOARD_ASSETS_MARKER, DOWNLOADS_MARKER):
        if page.count(marker):
            raise ValueError('A template marker survived substitution: ' + marker)
    guard = _load('download_guard.js')
    page = page.replace(GUARD_MARKER, guard)
    if page.count(GUARD_MARKER):
        raise ValueError('Guard marker substituted more than once or not at all')
    if '<iframe' in page.lower():
        raise ValueError('The combined page must never embed another page')
    out = prep / 'review.html'
    out.write_text(page, encoding='utf-8')
    for alias in alias_names:
        if alias == 'review.html':
            continue
        stub = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=review.html">'
                '<link rel="canonical" href="review.html"><p><a href="review.html">Open the current review</a></p>')
        (prep / alias).write_text(stub, encoding='utf-8')
    return out
