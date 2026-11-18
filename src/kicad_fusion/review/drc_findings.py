"""Preserve fresh DRC evidence and expose every engine row in the board review.

One finding per violation, unconnected row or schematic-parity row, including
duplicates and unknown types. UUIDs identify board objects without parsing
localized descriptions. Markers locate reported items, not inferred clearance
intersection points. Zone anchors are not reliable island locations.
"""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from ..fab.gate import parse_drc_report
from ..ir.sexpr import parse, child, children
from .tasks import review_id, TaskStore


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)+'\n').encode('utf-8')


def object_index(board):
    """Native UUID -> owning reference, object kind and declared layers."""
    index = {}
    def visit(node, reference=None):
        if not isinstance(node, list) or not node:
            return
        if node[0] == 'footprint':
            reference = next((str(p[2]) for p in children(node, 'property') if p[1] == 'Reference'), None)
        uid = child(node, 'uuid')
        if uid:
            layer = child(node, 'layer') or child(node, 'layers')
            index[str(uid[1])] = {'reference': reference, 'kind': node[0],
                                 'layers': list(map(str, layer[1:])) if layer else []}
        for item in node[1:]:
            if isinstance(item, list):
                visit(item, reference)
    visit(parse(Path(board).read_text(encoding='utf-8')))
    return index


def from_report(document, board, board_sha, prefix, source_report):
    if hashlib.sha256(Path(board).read_bytes()).hexdigest() != board_sha:
        raise ValueError('Native findings board does not match its check')
    index = object_index(board)
    rows, seen = [], Counter()
    for category in ('violations', 'unconnected_items', 'schematic_parity'):
        for ordinal, record in enumerate(document.get(category) or []):
            key = hashlib.sha256(encode([category, record])).hexdigest()[:24]
            seen[key] += 1
            refs, layers, points = set(), set(), []
            for item in record.get('items') or []:
                obj = index.get(item.get('uuid'), {})
                if obj.get('reference'):
                    refs.add(obj['reference'])
                layers.update(obj.get('layers') or [])
                pos = item.get('pos') or {}
                if document.get('coordinate_units') == 'mm' and obj.get('kind') != 'zone' \
                        and all(isinstance(pos.get(k), (int, float)) and math.isfinite(pos[k]) for k in ('x','y')):
                    points.append((pos['x'], pos['y']))
            faces = {face for face, label in (('top','F.'), ('bottom','B.'))
                     if any(layer.startswith(label) or layer.startswith('*.') for layer in layers)}
            both = len(faces) != 1 or any(layer.startswith('In') for layer in layers)
            kind = record.get('type') or category
            row = {'id': prefix+'-'+key+'-'+str(seen[key]), 'stable_key': prefix+'-'+key,
                   'kind': 'native_drc', 'status': 'open', 'severity': record.get('severity','error'),
                   'title': record.get('description') or str(kind), 'references': sorted(refs),
                   'description': '\n'.join([record.get('description','')]
                                             + [i.get('description','') for i in record.get('items') or []]),
                   'native_drc': {'category': category, 'type': kind, 'ordinal': ordinal,
                                  'layers': sorted(layers), 'record': record,
                                  'position_scope': 'reported_item_positions' if points else 'not_verified'}}
            if points:
                row.update(side=next(iter(faces)) if not both else 'top', both_faces=both,
                           bounds=[min(x for x,y in points)-.5, min(y for x,y in points)-.5,
                                   max(x for x,y in points)+.5, max(y for x,y in points)+.5])
                row['location'] = {'side': row['side'], 'both_faces': both,
                                   'markers': [{'x':x,'y':y,'label':str(n+1)} for n,(x,y) in enumerate(points)]}
            rows.append(row)
    parsed = parse_drc_report(json.dumps(document))
    report = {'schema_version': 1, 'board_sha256': board_sha, 'engine': document.get('kicad_version'),
              'source_report': source_report, 'findings': rows,
              'counts': {'native_drc_violations': len(document.get('violations') or []),
                         'native_drc_items': parsed['count'], 'native_drc_unconnected': parsed['unconnected_count'],
                         'native_drc_parity': len(document.get('schematic_parity') or [])},
              'native_drc_coverage': {'counts_reliable': parsed['counts_reliable'],
                                      'types_at_cap': parsed['types_at_cap'],
                                      'unconnected_at_cap': parsed['unconnected_at_cap']},
              'scope': 'All listed native DRC rows. Execution timestamp omitted from saved report. '
                       'Markers identify reported items; exact conflict points are not inferred. No rule changes or waivers.'}
    report['review_id'] = review_id(report)
    return report


def persist(root, prep, checks, board, board_sha):
    """Write generated check evidence inside the immutable preparation manifest."""
    names, downloads = [], {}
    for check in checks:
        evidence = check.pop('_native_drc', None)
        if evidence is None:
            continue
        if evidence['board_sha256'] != board_sha:
            raise ValueError('Native DRC evidence belongs to another board')
        key = hashlib.sha256(check['id'].encode()).hexdigest()[:12]
        name = 'native-drc-'+key+'.json'
        raw = encode(evidence['report'])
        (Path(prep)/name).write_bytes(raw)
        rec = {'path': (Path(prep)/name).relative_to(root).as_posix(),
               'sha256': hashlib.sha256(raw).hexdigest()}
        report = from_report(evidence['report'], board, board_sha, 'drc-'+key, rec)
        TaskStore.validate(report)
        finding_name = 'native-drc-'+key+'-findings.json'
        (Path(prep)/finding_name).write_bytes(encode(report))
        names.append(finding_name)
        downloads['native_drc_'+key] = rec
        check['evidence'] = rec
    return names, downloads
