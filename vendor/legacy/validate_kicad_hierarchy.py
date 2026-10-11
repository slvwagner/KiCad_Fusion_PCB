"""Check sheet-instance paths/pages which electrical netlist parity can miss.

KiCad SCH_SHEET_PATH::GetPageNumber removes the sheet's own UUID before
looking up the instance. Symbol instances instead use their containing path.
Optionally compare the page table from a native kicadxml netlist after load.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from kicad_schematic_export import parse_sexpr


def children(node, tag):
    return [v for v in node if isinstance(v, list) and v and v[0] == tag]


def child(node, tag):
    return next(iter(children(node, tag)), None)


def value(node):
    return json.loads(node) if node.startswith('"') else node


def instance_paths(node, project):
    result = []
    for instances in children(node, 'instances'):
        for entry in children(instances, 'project'):
            if value(entry[1]) == project:
                result.extend(children(entry, 'path'))
    return result


def validate(root_file, netlist=None):
    root_file = Path(root_file).resolve()
    project = root_file.stem
    root = parse_sexpr(root_file.read_text(encoding='utf-8'))
    root_uuid = value(child(root, 'uuid')[1])
    table, pages = {}, set()

    def add_page(path, number):
        if not number or any(c.isspace() for c in number):
            raise ValueError('Blank or whitespace page number: ' + path)
        if number in pages:
            raise ValueError('Duplicate page number: ' + number)
        pages.add(number)
        table[path] = number

    roots = [p for section in children(root, 'sheet_instances')
             for p in children(section, 'path') if value(p[1]) == '/']
    if len(roots) != 1:
        raise ValueError('Expected one root page record')
    add_page('/', value(child(roots[0], 'page')[1]))

    def visit(tree, file, containing, ancestors):
        for symbol in children(tree, 'symbol'):
            if not child(symbol, 'lib_id'):
                continue
            paths = instance_paths(symbol, project)
            if len(paths) != 1 or value(paths[0][1]) != containing:
                raise ValueError('Symbol instance path mismatch in ' + str(file))
        for sheet in children(tree, 'sheet'):
            paths = instance_paths(sheet, project)
            if len(paths) != 1 or value(paths[0][1]) != containing:
                raise ValueError('Sheet page instance must use parent path in ' + str(file))
            full = containing + '/' + value(child(sheet, 'uuid')[1])
            relative = full[len('/' + root_uuid):] + '/'
            add_page(relative, value(child(paths[0], 'page')[1]))
            props = {value(p[1]): value(p[2]) for p in children(sheet, 'property')}
            subfile = (file.parent / props['Sheetfile']).resolve()
            if subfile in ancestors:
                raise ValueError('Recursive sheet hierarchy: ' + str(subfile))
            subtree = parse_sexpr(subfile.read_text(encoding='utf-8'))
            if children(subtree, 'sheet_instances'):
                raise ValueError('Linked subsheet contains a standalone root page: ' + str(subfile))
            visit(subtree, subfile, full, ancestors | {subfile})

    visit(root, root_file, '/' + root_uuid, {root_file})
    if netlist:
        design = ET.parse(netlist).getroot().find('design')
        native = {p.get('tstamps'): p.get('number') for p in design.findall('sheet')}
        if native != table:
            raise ValueError('Native load changed the assigned sheet page table')
    return {'pages': table, 'sheet_count': len(table),
            'unique_pages': True, 'parent_paths_valid': True,
            'native_page_table_matches': bool(netlist)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('schematic', type=Path)
    ap.add_argument('--netlist', type=Path)
    args = ap.parse_args()
    print(json.dumps(validate(args.schematic, args.netlist), indent=2))
