"""Convert a KiCad project that has no Fusion design yet into a Fusion board and schematic pair.

For a design that starts in KiCad (a supplier's project, a new board): the board and the
schematic are compiled by the same exporters the review uses (``fusion_board.build``,
``fusion_schematic.build``) into documents derived from a Fusion-saved template design:

- the template supplies what this format cannot invent -- layer table, design rules, the
  saved layer stack -- and nothing that describes another board (``new_board_template`` drops
  its parts, signals, outline, sketch link and outline cache; the schematic is rebuilt);
- the core thickness is set so copper plus core equals the KiCad board thickness
  (``fusion_stack.restack``, the template being its own reference: the stack's materials stay
  the template's, which the report says);
- the outline may hold lines, arcs and circular cut-outs.

Written: ``NAME.brd`` and ``NAME.sch`` (Fusion opens the pair; the board document alone is what
an upload of a new board should be -- a repacked ``.f3z`` would keep the template design's name,
schematic and 3D document, ``docs/findings.md``) and ``NAME.lbr`` (the generated library).

Checked: Fusion's schematic/board consistency (``verify.fusion_consistency``: values, library
identities, packages, parts on both sides) -- a finding refuses the conversion; the schematic
export verifies the terminal multiset against the KiCad netlist; the
written board is imported back by KiCad's own importer (vias counted, pours rebuilt) and every
pad must carry the same net as in the source, with the same number of tracks and vias.

``--f3z`` also writes ``NAME.f3z``: the template design's archive with both documents replaced
(read back and compared), renamed to NAME and without the template's 3D board
(``fresh_design``), so Fusion builds the 3D board from the written outline.

    python -m kicad_fusion.emit.kicad_to_fusion PROJECT.kicad_pro TEMPLATE.f3z OUT_DIR [--name NAME] [--f3z]

Exit codes: 0 written and checked, 5 written but a check differs, 2 bad input.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

from .. import env
from ..ir.sexpr import parse, children, child
from .fusion import FusionArchive
from .linked_import import _run
from . import fusion_board, fusion_schematic, fusion_library, fusion_stack


def _pad_nets(board_text):
    tree = parse(board_text); out = Counter()
    for fp in children(tree, 'footprint'):
        ref = next((str(p[2]) for p in children(fp, 'property') if p[1] == 'Reference'), '')
        for pad in children(fp, 'pad'):
            net = child(pad, 'net')
            name = str(net[-1]) if net is not None else ''
            if name and not name.rsplit('/', 1)[-1].startswith('unconnected-('):
                out[(ref, str(pad[1]), name)] += 1
    copper = Counter(str(n[0]) for kind in ('segment', 'arc', 'via') for n in children(tree, kind))
    return out, copper


def fresh_design(archive, name):
    """Make a bundle built on a template its own design: rename it, drop the template's 3D board.

    Rewrites ``DesignDescription.json`` only (``friendlyName``, ``displayName`` and the stem of
    ``rootFileName`` of every document become ``name``) and removes the 3D PCB document (``f3d``)
    with the board's link to it and the 2D/3D sync records, so Fusion builds a new 3D board from
    the written outline instead of showing the template's. Every image inside the document
    containers (previews, project renders) is replaced by a blank image of the same size, as they
    picture the template design. The board container's own link to the template's 3D design
    (``drop_3d_link``) is removed too: Fusion otherwise opens that cloud design under the
    template's name. Names in the binary streams are replaced by a same-length name
    (``replace_stream_name``); other members are copied byte for byte."""
    import zipfile
    archive = Path(archive); tmp = archive.with_suffix('.tmp')
    with zipfile.ZipFile(archive) as z:
        desc = json.loads(z.read('DesignDescription.json'))
        graphs = desc['designDescription']['designGraphs']
        if len(graphs) != 1:
            # renaming one graph would leave another graph's names and 3D objects behind
            raise ValueError('The template archive holds %d design graphs; one is expected' % len(graphs))
        graph = graphs[0]
        # The template's design name also sits in Fusion's binary streams (length-prefixed UTF-16,
        # next to offsets the streams keep); Fusion names a new 3D board after it. It is replaced
        # there by a name of exactly the same length, so no offset moves.
        template_name = next((o.get('friendlyName') for o in graph['designObjects'] if o.get('contentType') == 'fprj'), '')
        same_length = stream_name(name, len(template_name)) if template_name else ''
        gone = {o['id'] for o in graph['designObjects'] if o.get('contentType') == 'f3d'}
        dropped = [o['relativePath'] for o in graph['designObjects'] if o['id'] in gone]
        graph['designObjects'] = [o for o in graph['designObjects'] if o['id'] not in gone]
        for o in graph['designObjects']:
            o['references'] = [r for r in o.get('references', []) if not set(r.get('ids', [])) & gone]
            for key in ('Electron2d3dPcbSyncData', 'ElectronPCB3dBackLink'):
                o.get('metadata', {}).pop(key, None)
            label = name + (' Schematic' if o.get('contentType') == 'fsch' else '')
            o['friendlyName'] = o['displayName'] = label
            root_file = o.get('metadata', {}).get('rootFileName')
            if root_file:
                o['metadata']['rootFileName'] = label + Path(root_file).suffix
        blanked = []
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as out:
            for info in z.infolist():
                if info.filename in dropped:
                    continue
                data = json.dumps(desc).encode('utf-8') if info.filename == 'DesignDescription.json' else z.read(info)
                if info.filename.endswith(('.fsch', '.fbrd', '.fprj')):
                    data, images = _blank_images(data, (template_name, same_length))
                    blanked += ['%s/%s' % (info.filename, i) for i in images]
                out.writestr(info, data)
    tmp.replace(archive)
    return dict(renamed_to=name, dropped_3d=dropped, template_images_blanked=len(blanked),
                stream_name=dict(template=template_name, replaced_by=same_length))


def stream_name(name, length):
    """A name of exactly ``length`` characters for Fusion's binary streams, from ``name``."""
    letters = ''.join(c for c in name if c.isalnum()) or 'Design'
    return (letters[:length]).ljust(length, '_')


def replace_stream_name(data, old, new):
    """Replace the design name where a binary stream holds it as a name string: UTF-16LE text
    preceded by its character count (4-byte little-endian), either the name alone or a document
    name that opens with it ("<name> Schematic"). Paths and text that merely contains the same
    characters are left alone. ``new`` must have the same length, so no offset moves."""
    import struct
    if len(old) != len(new):
        raise ValueError('The replacement name must have the same length')
    target, out = old.encode('utf-16-le'), bytearray(data)
    pos = data.find(target)
    while pos >= 0:
        if pos >= 4:
            count = struct.unpack('<I', data[pos - 4:pos])[0]
            text = data[pos:pos + 2 * count].decode('utf-16-le', 'replace') if count < 1024 else ''
            # the name string itself, or one that opens with it ("<name> Schematic"); never a path
            if (text == old or text.startswith(old + ' ')) and not any(c in text for c in ('/', chr(92))):
                out[pos:pos + len(target)] = new.encode('utf-16-le')
        pos = data.find(target, pos + 1)
    return bytes(out)


def drop_3d_link(manifest):
    """Remove the link to a 3D PCB document from a board container's ``Manifest.dat``.

    The manifest lists the document's ids, then a flag byte: ``0`` when the document links to no
    other document (a schematic container), ``1`` followed by the link records. A board made from
    a template links to the template's 3D design in the cloud (``LinkToPCB3DDocument`` with its
    lineage URN), and Fusion opens that design -- under the template's name -- instead of building
    a new one. The link records run from the flag to the document asset's own id, which is
    followed by ``1`` and the asset name (``PCB Document Asset``). They are replaced by a ``0``
    flag, the form a container without links has. Returns the manifest unchanged when there is no
    link; refuses when the layout is not the one described."""
    import re, struct
    if 'LinkToPCB3DDocument'.encode('utf-16-le') not in manifest:
        return manifest, False
    asset = 'PCB Document Asset'.encode('utf-16-le')
    at = manifest.find(struct.pack('<I', 1) + struct.pack('<I', len('PCB Document Asset')) + asset)
    uuid = re.compile(rb'\x24\x00\x00\x00(?:[0-9a-f-]\x00){36}')
    ids = [m for m in uuid.finditer(manifest) if m.end() <= at]
    if at < 0 or not ids or ids[-1].end() != at:
        raise ValueError('Board manifest layout not recognised; the 3D link was not removed')
    asset_id = ids[-1].start()
    links = manifest.find(b'\x01' + struct.pack('<I', 1) + b'\x24\x00\x00\x00')
    head = [m for m in uuid.finditer(manifest) if m.end() == links]
    if links < 0 or not head or links >= asset_id:
        raise ValueError('Board manifest layout not recognised; the 3D link was not removed')
    out = manifest[:links] + b'\x00' + manifest[asset_id:]
    if 'LinkToPCB3DDocument'.encode('utf-16-le') in out or '.f3d'.encode('utf-16-le') in out:
        raise ValueError('The 3D link survived in the board manifest')
    return out, True


def _blank_png(width, height):
    """A white PNG of the given size (stdlib only)."""
    import struct, zlib
    row = b'\x00' + b'\xff' * (3 * width)
    raw = zlib.compress(row * height, 9)
    chunk = lambda kind, body: struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', raw) + chunk(b'IEND', b''))


def _blank_images(document, rename=None):
    """Replace every image inside a Fusion document container (previews, project renders of the
    template design) by a white image of the same size: the template's pictures would otherwise
    show the other design in Fusion's previews."""
    import io, struct, zipfile
    src = zipfile.ZipFile(io.BytesIO(document)); buf = io.BytesIO(); names = []
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            data = src.read(info)
            if info.filename.lower().endswith('.png') and data[:8] == b'\x89PNG\r\n\x1a\n':
                width, height = struct.unpack('>II', data[16:24])
                data = _blank_png(width, height); names.append(info.filename)
            elif rename and rename[0] and len(rename[0]) == len(rename[1]):
                data = replace_stream_name(data, rename[0], rename[1])
            if info.filename == 'Manifest.dat':
                data, dropped = drop_3d_link(data)
                if dropped:
                    names.append('Manifest.dat: link to the template 3D design removed')
            out.writestr(info, data)
    return buf.getvalue(), names


def convert(project, template, out_dir, name=None, bundle=False):
    from ..review.fusion_sync import net_names, board_net_names
    from .kicad_pcb import import_board
    project = Path(project); out_dir = Path(out_dir)
    board_path = project.with_suffix('.kicad_pcb'); sch_path = project.with_suffix('.kicad_sch')
    if not board_path.is_file() or not sch_path.is_file():
        raise ValueError('The project needs a .kicad_pcb and a .kicad_sch beside the .kicad_pro')
    name = name or project.stem
    if out_dir.exists():
        raise ValueError('Output folder must be new')
    out_dir.mkdir(parents=True)
    # native tools write view settings even when reading: work on a copy
    work = out_dir / 'work'; shutil.copytree(project.parent, work / 'project')
    board = work / 'project' / board_path.name; sch = work / 'project' / sch_path.name
    tree = parse(board.read_text(encoding='utf-8-sig'))
    with FusionArchive(template) as archive:
        tbrd = ET.fromstring(archive.board_bytes()); tsch = ET.fromstring(archive.schematic_bytes())
    derived, derivation = fusion_board.new_board_template(tbrd, tree)
    thickness = float(child(child(tree, 'general'), 'thickness')[1])
    derived, stack = fusion_stack.restack(derived, derived, thickness)
    _run([env.kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', work / 'netlist.xml', sch], work / 'netlist.log')
    netlist = ET.parse(work / 'netlist.xml').getroot(); names = net_names(netlist)
    settings = json.loads(project.read_text(encoding='utf-8')) if project.is_file() else {}
    net_map = board_net_names(board, netlist, names)
    brd, packages, built = fusion_board.build(derived, board, net_map, settings)
    schematic, sch_report = fusion_schematic.build(tsch, sch, packages, netlist, names, built['mechanical_pad_aliases'])
    from ..verify.fusion_consistency import require as require_consistent
    consistency = require_consistent(schematic, brd, 'the converted design')
    outputs = {}
    for suffix, doc in (('.brd', brd), ('.sch', schematic)):
        path = out_dir / (name + suffix)
        path.write_bytes(ET.tostring(doc, encoding='utf-8', xml_declaration=True)); outputs[path.name] = str(path)
    library = fusion_library.build(schematic, brd, out_dir / (name + '.lbr'))
    # check: KiCad's importer reads the written board back
    forward = work / 'forward' / (name + '.kicad_pcb'); forward.parent.mkdir()
    imported = import_board(out_dir / (name + '.brd'), forward)
    src_pads, src_copper = _pad_nets(board_path.read_text(encoding='utf-8-sig'))
    # the board was written with native net names (``net_map``: a sheet path such as ``/SENSE+`` becomes
    # ``SENSE+``); the source is compared under the same names, so only a real difference remains
    src_pads = Counter({(r, n, net_map.get(net, net)): k for (r, n, net), k in src_pads.items()})
    back_pads, back_copper = _pad_nets(forward.read_text(encoding='utf-8'))
    # repeated pad numbers were written under unique names (fusion_board ``mechanical_pad_aliases``)
    alias = {(a['reference'], a['native_pad']): a['kicad_pad'] for a in built['mechanical_pad_aliases']}
    renamed = Counter()
    for (r, n, net), k in back_pads.items():
        renamed[(r, alias.get((r, n), n), net)] += k
    back_pads = renamed
    checks = dict(pad_nets_equal=src_pads == back_pads, pads=sum(src_pads.values()),
                  tracks_and_vias=dict(source=dict(src_copper), imported=dict(back_copper)),
                  copper_counts_equal=src_copper == back_copper,
                  schematic_terminals_verified=bool(sch_report.get('terminal_multiset_verified')))
    if not checks['pad_nets_equal']:
        checks['pad_net_differences'] = [list(k) for k in list((src_pads - back_pads) + (back_pads - src_pads))[:10]]
    report = dict(source=str(project), template=str(template), outputs=outputs, frame=derivation, stack=stack,
                  stack_materials='the template\'s (only the core thickness is set); not the source stackup materials',
                  board=dict(frame_mm=built.get('frame_mm'), limitations=built.get('limitations')),
                  schematic=dict(components=sch_report.get('components'), connected_terminals=sch_report.get('connected_terminals')),
                  library=dict(packages=library.get('packages'), devices=library.get('devices')),
                  forward_import=dict(statistics=imported.get('statistics'), warnings=imported.get('warnings')),
                  checks=checks, fusion_consistency=consistency, not_verified=['Fusion opening the files', 'the boardshape cache was written by the exporter'])
    if bundle:
        # One Fusion archive: the template design's container with its board and schematic
        # documents replaced by the ones checked above. Its project, name and 3D document stay
        # the template's; the outline's sketch link was dropped, so Fusion rebuilds the 3D board.
        from .fusion import repack
        archive = out_dir / (name + '.f3z')
        repack(template, archive, schematic=(out_dir / (name + '.sch')).read_bytes(), board=(out_dir / (name + '.brd')).read_bytes())
        with FusionArchive(archive) as packed:
            same = (packed.board_bytes() == (out_dir / (name + '.brd')).read_bytes() and
                    packed.schematic_bytes() == (out_dir / (name + '.sch')).read_bytes())
        if not same:
            raise ValueError('The packed archive does not hold the checked documents')
        fresh = fresh_design(archive, name)
        with FusionArchive(archive) as packed:
            if packed.board_bytes() != (out_dir / (name + '.brd')).read_bytes():
                raise ValueError('The renamed archive does not hold the checked board')
        report['outputs'][archive.name] = str(archive)
        report['bundle'] = dict(container='the template archive, renamed; its 3D board removed so Fusion builds a new one',
                                documents_verified=True, **fresh)
    (out_dir / 'conversion-report.json').write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('project'); ap.add_argument('template'); ap.add_argument('out_dir'); ap.add_argument('--name')
    ap.add_argument('--f3z', action='store_true', help='also write one Fusion archive (.f3z) built on the template design')
    a = ap.parse_args(argv)
    try:
        report = convert(a.project, a.template, a.out_dir, a.name, a.f3z)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)})); return 2
    print(json.dumps(report['checks'], indent=2))
    c = report['checks']
    return 0 if c['pad_nets_equal'] and c['copper_counts_equal'] and c['schematic_terminals_verified'] else 5


if __name__ == '__main__':
    sys.exit(main())
