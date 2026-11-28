"""Audit full schematic paths and repair a copy using KiCad netlist evidence.

The predecessor's repair uses the engine-exported sheetpath plus symbol UUID,
excluding the root schematic UUID (vendor/PROVENANCE.md). A structural audit
does not prove that an actual native Update PCB operation has been exercised.
"""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from ..ir.sexpr import parse, children, child, value
from ..autoroute.text import matching_paren
from ..evidence import digest, digest_bytes


def _properties(node):
    return {str(p[1]): str(p[2]) for p in children(node, 'property')}


def _root(project):
    files = {p.resolve() for p in project.rglob('*.kicad_sch')}
    referenced = set()
    for path in files:
        for sheet in children(parse(path.read_text(encoding='utf-8-sig')), 'sheet'):
            name = _properties(sheet).get('Sheetfile') or _properties(sheet).get('Sheet file')
            if not name:
                raise ValueError('Sheet has no Sheetfile')
            target = (path.parent / name).resolve()
            target.relative_to(project.resolve())
            if target not in files:
                raise ValueError('Missing child schematic: ' + name)
            referenced.add(target)
    roots = files - referenced
    if len(roots) != 1:
        raise ValueError('Expected exactly one root schematic')
    return roots.pop()


def schematic_paths(project):
    """Enumerate occurrences, including a child sheet instantiated more than once."""
    project = Path(project).resolve()
    paths = set()
    def walk(path, chain, ancestors):
        if path in ancestors:
            raise ValueError('Schematic hierarchy cycle')
        tree = parse(path.read_text(encoding='utf-8-sig'))
        for symbol in children(tree, 'symbol'):
            uid = value(symbol, 'uuid')
            if uid:
                full = '/' + '/'.join(chain + [str(uid)])
                if full in paths:
                    raise ValueError('Duplicate symbol identity')
                paths.add(full)
        for sheet in children(tree, 'sheet'):
            props = _properties(sheet)
            target = (path.parent / (props.get('Sheetfile') or props.get('Sheet file'))).resolve()
            target.relative_to(project)
            uid = value(sheet, 'uuid')
            if not uid:
                raise ValueError('Sheet has no UUID')
            walk(target, chain + [str(uid)], ancestors | {path})
    walk(_root(project), [], set())
    return paths


def audit(board_path, project_dir):
    files = [Path(board_path), *Path(project_dir).rglob('*.kicad_sch')]
    pins = {str(p.resolve()): digest(p) for p in files}
    paths = schematic_paths(project_dir)
    board = parse(Path(board_path).read_text(encoding='utf-8-sig'))
    footprints = children(board, 'footprint')
    actual = [str(value(fp, 'path')) for fp in footprints if value(fp, 'path')]
    unresolved = [p for p in actual if p not in paths]
    duplicates = sorted({p for p in actual if actual.count(p) > 1})
    if {str(p.resolve()) for p in [Path(board_path), *Path(project_dir).rglob('*.kicad_sch')]} != set(pins) or any(digest(p) != pin for p, pin in pins.items()):
        raise ValueError('Project changed during identity audit')
    return dict(footprints=len(footprints), path_tokens=len(actual), symbols=len(paths),
                unresolved=unresolved, duplicate_paths=duplicates,
                live_update_paths=bool(actual) and len(actual) == len(footprints)
                and not unresolved and not duplicates,
                native_update_verified=False, inputs={
                    'board': pins[str(Path(board_path).resolve())],
                    'schematics': {str(p.resolve().relative_to(Path(project_dir).resolve())): pins[str(p.resolve())]
                                   for p in files[1:]}})


def repair(board_path, netlist_path, project_dir, output):
    """Write a new board; change only footprint path spans, preserve other bytes.

    The XML must be an engine-exported netlist from this project. Its complete
    path/reference multiset must match the board and schematic hierarchy.
    """
    board_path, netlist_path, output = map(Path, (board_path, netlist_path, output))
    if output.exists():
        raise ValueError('Repair output must be new')
    sch_files = list(Path(project_dir).rglob('*.kicad_sch'))
    inputs = {p: digest(p) for p in [board_path, netlist_path, *sch_files]}
    raw = board_path.read_bytes()
    text = raw.decode('utf-8')
    expected = {}
    for comp in ET.fromstring(netlist_path.read_bytes()).findall('components/comp'):
        if any(p.get('name') == 'exclude_from_board' for p in comp.findall('property')):
            continue
        ref = comp.get('ref')
        sheet = comp.find('sheetpath')
        stamps = (comp.findtext('tstamps') or '').split()
        if not ref or ref in expected or sheet is None or not stamps:
            raise ValueError('Ambiguous or incomplete netlist component identity')
        expected[ref] = '/' + '/'.join(filter(None, (sheet.get('tstamps', '') + '/' + stamps[0]).split('/')))
    valid = schematic_paths(project_dir)
    if set(expected.values()) - valid or len(set(expected.values())) != len(expected):
        raise ValueError('Netlist paths do not match the schematic hierarchy')
    # Only direct children of the board can be footprints. Walk complete groups.
    root_start = text.index('(')
    pos = root_start + 1
    edits, seen = [], set()
    while pos < len(text):
        if text[pos] != '(':
            pos += 1
            continue
        end = matching_paren(text, pos)
        node = parse(text[pos:end])
        if node[0] == 'footprint':
            ref = _properties(node).get('Reference')
            if ref not in expected and ref and ref.startswith('UNK') and ref[3:] in expected:
                # KiCad's EAGLE importer names schematic symbol "9" "UNK9" on the board
                # (``fusion_bindings.native_name``): the same part, linked to its symbol
                ref = ref[3:]
            if ref not in expected or ref in seen:
                raise ValueError('Board/netlist reference coverage differs')
            seen.add(ref)
            start, found = pos + 1, []
            while start < end - 1:
                if text[start] == '(':
                    stop = matching_paren(text, start)
                    if parse(text[start:stop])[0] == 'path':
                        found.append((start, stop))
                    start = stop
                elif text[start] == '"':
                    from ..autoroute.text import read_token
                    _, start = read_token(text, start)
                else:
                    start += 1
            if len(found) > 1:
                raise ValueError('Duplicate footprint path fields')
            a, b = found[0] if found else (end-1, end-1)
            edits.append((a, b, '(path ' + json.dumps(expected[ref]) + ')'))
        pos = end
    if seen != set(expected):
        raise ValueError('Board/netlist reference coverage differs')
    for a, b, replacement in reversed(edits):
        text = text[:a] + replacement + text[b:]
    for path, pin in inputs.items():
        if digest(path) != pin:
            raise ValueError('Input changed during identity repair')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        stream.write(text.encode('utf-8'))
    result = audit(output, project_dir)
    if not result['live_update_paths']:
        raise ValueError('Repaired identity audit failed')
    return dict(result, inputs={str(p): h for p, h in inputs.items()},
                output_sha256=digest(output), changed_footprints=len(edits))
