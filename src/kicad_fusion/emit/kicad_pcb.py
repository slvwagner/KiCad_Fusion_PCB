"""Convert an EAGLE/Fusion board to a KiCad ``.kicad_pcb``.

Uses ``kicad-cli pcb import``, KiCad's own importer. That is a deliberate choice
over writing an emitter, and over the source project's ``build_native_drc_copy``:

* The source converter is a *seed rebuilder*, not an importer -- it loads a
  previously verified ``.kicad_pcb`` and mutates it to match the EAGLE source,
  reusing footprint geometry from that seed.  Its own docstring says "not a
  general importer".  A board with no KiCad ancestor cannot use it at all.
* KiCad's importer is maintained by the people who define the format, and it
  emits a machine-readable mapping report of every layer it translated.

The importer is only reachable through the CLI, and ``pcb import`` arrived in
KiCad 10 -- which is the pinned engine, so the board is imported and emitted in
the same version the rest of the pipeline runs against.  That matters here more
than elsewhere: a board imported by an older binary comes out in that older
format, so the tool that writes the board and the tool that later checks it must
be the same one.  :func:`kicad_fusion.env.kicad_cli` is that one tool.

The EAGLE importer exposed through ``pcbnew`` as a Python call is *not* used: on a
real board it terminates the interpreter outright (no exception, exit 127), which
is why the source project concluded "the standalone KiCad EAGLE importer failed".
"""

import json
import subprocess
from pathlib import Path

from .. import board_thickness, env, evidence, io, schematic_defaults
from ..ir.eagle_compat import EagleCompatError, normalize_for_kicad
from . import pours
from ..ir.sexpr import Node, Q, atoms, child, children, dumps, parse

__all__ = ['BoardImportError', 'import_board', 'apply_design_rules',
           'render_board', 'write_board', 'thickness_declaration', 'LAYERS']

# Where annotations land when the importer has no mapping for their EAGLE layer.
# EAGLE's "Info" layer is the documentation layer -- the source project's own
# convention is that notes and free text go there -- and KiCad's documentation
# layer is Dwgs.User. Mapping in the source document is not enough: the importer
# resolves layers by number against a fixed table, so a name it does not know is
# still UNDEFINED.
UNDEFINED_LAYER = 'UNDEFINED'
ANNOTATION_LAYER = 'Dwgs.User'


class BoardImportError(RuntimeError):
    """Raised when the board could not be imported or the result is unusable."""


def import_board(brd_path, output, cli=None):
    """Import ``brd_path`` and write a KiCad board to ``output``.

    Returns a report dict with the normalizations applied, the importer's own
    layer mapping, and the version of the tool that produced the result.
    """
    brd_path = Path(brd_path)
    output = Path(output)
    if not brd_path.is_file():
        raise BoardImportError(f'no board at {brd_path}')

    notes = {}
    try:
        normalized, colors_added, renamed, stack = normalize_for_kicad(
            brd_path.read_bytes(), notes)
    except EagleCompatError as error:
        raise BoardImportError(f'{brd_path}: {error}') from None

    # The normalized document is an intermediate, not a deliverable, but it is
    # written beside the output: a board that imports oddly is otherwise very hard
    # to tell apart from a board KiCad mis-read.
    staged = output.with_name(output.stem + '.import-source.brd')
    output.parent.mkdir(parents=True, exist_ok=True)
    io.write_bytes(staged, normalized)

    cli = Path(cli) if cli else env.kicad_cli()
    report_path = output.with_name(output.stem + '.import-report.json')
    output.parent.mkdir(parents=True, exist_ok=True)

    command = [str(cli), 'pcb', 'import', '--format', 'eagle',
               '-o', str(output),
               '--report-format', 'json', '--report-file', str(report_path),
               str(staged)]
    result = env.run_hidden(command, timeout=600)
    if result.returncode != 0 or not output.exists():
        raise BoardImportError(
            f'kicad-cli pcb import failed (exit {result.returncode}):\n'
            f'{result.stdout.strip()}\n{result.stderr.strip()}')

    importer = json.loads(report_path.read_text(encoding='utf-8')) \
        if report_path.exists() else {}
    if importer.get('errors'):
        raise BoardImportError(f'importer reported errors: {importer["errors"]}')

    placed = _place_unmapped_annotations(output)

    # A count the importer reports is not a count of what it kept. The EAGLE importer
    # dropped all 823 through vias of a real board while reporting `"vias": 0` and no
    # warning -- a wrong number, not a missing one, which is why this compares the
    # source's own via count against the board's. Vias are counted rather than tracks
    # because EAGLE layer 19 (unrouted airwires) is deliberately not imported, so a
    # track count legitimately differs.
    source_vias = _count_board_vias(staged)
    imported_vias = output.read_text(encoding='utf-8').count('\n\t(via\n')
    if source_vias != imported_vias:
        raise BoardImportError(
            f'{source_vias} vias in the source, {imported_vias} in the imported board; '
            f'the importer dropped copper without saying so')

    # The importer reads everything around a <polygonpour> and writes no
    # zone: every plane the design pours is gone, and its pads read as
    # open ratsnest links (a router then hand-routes copper the pour
    # already owns).  The zones come back from the normalized source,
    # before the board is declared loadable -- an import that only loads
    # because the pours are missing has not passed the check that counts.
    pour_report = pours.rebuild(staged, output)
    from ..cli import _board_load_problem
    problem = _board_load_problem(output)
    if problem:
        raise BoardImportError(
            f'the board with rebuilt pours does not load: {problem}')

    # The source's own layer stack is the design's (the owner's rule, 2026-11-28: "the Fusion
    # layer stack must be preserved"): written into the board layer for layer, and the board
    # thickness follows from it. A source without a readable stack table keeps the engine's
    # default, and the statement says so.
    stack_applied = None
    source_table = board_thickness.source_stack(brd_path.read_bytes())['layer_stack_table']
    if source_table['status'] == 'computed':
        try:
            text, stack_applied = board_thickness.with_source_stack(
                output.read_text(encoding='utf-8'), brd_path.read_bytes())
        except board_thickness.BoardThicknessError as error:
            raise BoardImportError(f'the source layer stack could not be carried over: {error}') from None
        io.write_bytes(output, text.encode('utf-8'))
        problem = _board_load_problem(output)
        if problem:
            raise BoardImportError(f'the board with the source layer stack does not load: {problem}')
    thickness = _thickness_statement(brd_path, output, stack_applied)

    return {
        'board_thickness': thickness,
        'source_board': str(brd_path),
        'output_board': str(output),
        'import_cli': str(cli),
        'colors_added': colors_added,
        'pours': pour_report,
        'layers_renamed': renamed,
        'stack_remapped': stack,
        'restricts_rewritten': notes.get('restricts', {}),
        'unmapped_annotations_placed': placed,
        'unmapped_source_layers': unmapped_source_layers(staged),
        'source_format': importer.get('source_format'),
        'statistics': importer.get('statistics', {}),
        'warnings': importer.get('warnings', []),
        'layer_mapping': importer.get('layer_mapping', {}),
    }


def _thickness_statement(brd_path, output, stack_applied=None):
    """What the importer wrote for the board thickness, beside what the source says.

    KiCad's importer does not read the source's layer stack and writes the engine
    default; when the source has a readable stack table, that stack is written into
    the board before this statement (``board_thickness.with_source_stack``) and the
    statement says so. Without one the default stays, and it is said,
    in the returned report and in ``<board>.import-thickness.json`` beside the
    board, so the default cannot be read later as a fact about the design.  The
    source is the document as it was handed in, not the normalized intermediate.
    """
    try:
        source = board_thickness.source_stack(brd_path.read_bytes())
        written = board_thickness.read(output)['general_mm']
    except board_thickness.BoardThicknessError as error:
        raise BoardImportError(f'board thickness could not be read: {error}') from None
    statement = board_thickness.import_statement(written, source)
    if stack_applied is not None:
        table = source['layer_stack_table']
        statement.update(
            board_carries='the source layer stack, layer for layer',
            status='source layer stack applied: copper + dielectric %s mm; KiCad thickness %s mm '
                   '(with solder mask)' % (board_thickness.format_mm(table['sum_mm']),
                                           board_thickness.format_mm(stack_applied['kicad_thickness_mm'])),
            source_sum_applied_to_board=True, source_stack_applied=stack_applied,
            note="the source layer stack is the design's and is carried over as it stands; a "
                 "fabricator's confirmation of it is a separate fact (verified: false)")
    statement['source_sha256'] = evidence.digest(brd_path)
    statement['board_sha256_at_import'] = evidence.digest(output)
    io.write_json(output.with_name(output.stem + '.import-thickness.json'), statement)
    return statement


def _round(value, places=4):
    """Round a millimetre value, because 6 mil is 0.15239999999999998 as a float."""
    return None if value is None else round(value, places)


def apply_design_rules(project_path, eagle_board):
    """Write the source design rules into the KiCad project file.

    KiCad's importer brings geometry and placement across but not the design
    rules, so the board arrives with KiCad's defaults -- 0.2 mm clearance on a
    design built to 0.125 mm.  The result is hundreds of violations that are not
    real: on the first board this was run against, 691 clearance errors, every one
    of them "clearance 0.2000 mm; actual 0.1250 mm".

    Rules come from the EAGLE ``designrules`` parameters, converted from mil where
    that is how EAGLE records them.
    """
    import xml.etree.ElementTree as ET
    board = ET.parse(str(eagle_board)).getroot().find('drawing/board')
    if board is None:
        raise BoardImportError(f'{eagle_board} has no <board>')
    rules = {n.get('name'): n.get('value') for n in board.findall('designrules/param')}

    def mm(name, default=None):
        value = rules.get(name)
        if value is None:
            return default
        value = value.strip()
        if value.endswith('mil'):
            return float(value[:-3]) * 0.0254
        if value.endswith('mm'):
            return float(value[:-2])
        return float(value)

    project_path = Path(project_path)
    project = json.loads(project_path.read_text(encoding='utf-8'))
    settings = project.setdefault('board', {}).setdefault('design_settings', {})
    settings.setdefault('rules', {}).update({
        'min_clearance': _round(mm('mdWireWire')),
        'min_track_width': _round(mm('msWidth')),
        'min_through_hole_diameter': _round(mm('msDrill')),
        'min_hole_to_hole': _round(mm('mdDrill')),
        'min_copper_edge_clearance': _round(mm('mdCopperDimension')),
        'min_via_annular_width': _round(mm('rlMinViaOuter')),
    })
    # Two rules the source states that KiCad otherwise fills with its own,
    # stricter defaults (0.5 mm via, 0.25 mm hole clearance) -- measured: the
    # designer's own 0.4 mm BGA dogbone vias then failed DRC by the hundred,
    # and no BGA escape could pass.  Both are the design's own numbers:
    # EAGLE's smallest via is its minimum drill with its minimum annular ring
    # on each side, and ``mdDrill`` is its copper-to-drill distance.  Carried
    # on the owner's decision of 2026-11-18 (docs/findings.md).
    drill, ring, hole_gap = mm('msDrill'), mm('rlMinViaOuter'), mm('mdDrill')
    if drill is not None and ring is not None:
        settings['rules']['min_via_diameter'] = _round(drill + 2 * ring)
    if hole_gap is not None:
        settings['rules']['min_hole_clearance'] = _round(hole_gap)

    # EAGLE classes carry their own width/drill and per-class clearances.  Class 0
    # is the base class in both formats, but EAGLE spells it "default" and KiCad
    # spells it "Default" -- and KiCad matches that name literally, so a class left
    # as "default" is not recognised and the board silently falls back to KiCad's
    # own 0.2 mm, which is what makes the converted board report clearance errors on
    # a design built to 0.125 mm.
    classes = []
    for number, source in enumerate(board.findall('classes/class')):
        clearances = [float(c.get('value')) for c in source.findall('clearance')]
        width = float(source.get('width') or 0)
        drill = float(source.get('drill') or 0)
        name = source.get('name') or 'Default'
        if number == 0 or name.lower() == 'default':
            name = 'Default'
        classes.append({
            'name': name,
            'clearance': _round(max([mm('mdWireWire')] + clearances)),
            'track_width': _round(max(mm('msWidth'), width)),
            'via_diameter': _round(drill * 2) if drill else 0.6,
            'via_drill': _round(drill) if drill else 0.3,
            'diff_pair_width': 0.2,
            'diff_pair_gap': 0.25,
        })
    project.setdefault('net_settings', {})['classes'] = classes
    # A class that states only its board fields is a class with no wire width:
    # the engine then plots every schematic wire with no stroke.
    schematic_defaults.fill(project)

    io.write_json(project_path, project)
    return {'rules': settings['rules'], 'classes': [c['name'] for c in classes]}


#: EAGLE layer numbers KiCad 10's EAGLE importer maps to a KiCad layer (``pcb_io_eagle.cpp``,
#: ``defaultKicadLayer``, read in the KiCad 10.0.6 source): copper 1..16, then the non-copper
#: cases of its switch. Every other number lands on UNDEFINED, which ``_place_unmapped_annotations``
#: moves to the documentation layer; ``unmapped_source_layers`` names those source layers.
IMPORTER_MAPPED_LAYERS = frozenset(range(1, 17)) | frozenset(
    (19, 20, 21, 22, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 39, 40, 48, 49, 50, 51, 52,
     160, 161, 162, 163, *range(170, 179)))


def unmapped_source_layers(brd_path):
    """``[{number, name, items}]``: source layers outside the importer's table that carry drawn
    items (board plain items and package graphics), with how many each carries."""
    import xml.etree.ElementTree as ET
    root = ET.parse(brd_path).getroot()
    names = {l.get('number'): l.get('name') for l in root.findall('.//layers/layer')}
    counts = {}
    for scope in root.findall('.//board/plain') + root.findall('.//packages/package'):
        for item in scope:
            number = item.get('layer')
            if number and number.isdigit() and int(number) not in IMPORTER_MAPPED_LAYERS:
                counts[number] = counts.get(number, 0) + 1
    return [dict(number=int(n), name=names.get(n, ''), items=k) for n, k in sorted(counts.items(), key=lambda x: int(x[0]))]


def _count_board_vias(brd_path):
    """Vias in the source's signals, not in package definitions.

    A ``<via>`` under ``<signals>`` is a board via; the libraries describe footprints
    and do not carry them, but counting the whole document would make that assumption
    silently, so the count is taken where the definition says it lives.
    """
    import xml.etree.ElementTree as ET

    root = ET.parse(brd_path).getroot()
    return len(root.findall('.//signals/signal/via'))


def _place_unmapped_annotations(board_path):
    """Move items off the importer's UNDEFINED layer onto the documentation layer.

    KiCad refuses to *load* a board containing items on an undefined layer, so this
    is not cosmetic: without it the import produces a file KiCad itself will not
    open.  The affected items are annotations -- board notes and hole labels.

    A textual substitution rather than a parse-and-rewrite: the board is megabytes
    of KiCad-authored formatting, and reserializing it through our own writer would
    risk changing far more than the one token this needs to change.  The token is
    unambiguous, and the count is asserted against the number found so a silent
    partial edit cannot pass.
    """
    board_path = Path(board_path)
    text = board_path.read_text(encoding='utf-8')
    found = text.count(f'(layer "{UNDEFINED_LAYER}")')
    if not found:
        return 0
    io.write_bytes(board_path,
                   text.replace(f'(layer "{UNDEFINED_LAYER}")',
                                f'(layer "{ANNOTATION_LAYER}")').encode('utf-8'))
    remaining = board_path.read_text(encoding='utf-8').count(f'"{UNDEFINED_LAYER}"')
    if remaining:
        raise BoardImportError(
            f'{remaining} reference(s) to an undefined layer survived placement; '
            f'the board will not load')
    return found


# The standard KiCad 10 layer table for a two-copper-layer board.  Layer numbers
# are part of the format -- a footprint references "F.SilkS" by name, but KiCad
# resolves the name through this table, so the numbers must be the real ones.
LAYERS = (
    (0, 'F.Cu', 'signal'),
    (31, 'B.Cu', 'signal'),
    (32, 'B.Adhes', 'user'),
    (33, 'F.Adhes', 'user'),
    (34, 'B.Paste', 'user'),
    (35, 'F.Paste', 'user'),
    (36, 'B.SilkS', 'user'),
    (37, 'F.SilkS', 'user'),
    (38, 'B.Mask', 'user'),
    (39, 'F.Mask', 'user'),
    (40, 'Dwgs.User', 'user'),
    (41, 'Cmts.User', 'user'),
    (42, 'Eco1.User', 'user'),
    (43, 'Eco2.User', 'user'),
    (44, 'Edge.Cuts', 'user'),
    (45, 'Margin', 'user'),
    (46, 'B.CrtYd', 'user'),
    (47, 'F.CrtYd', 'user'),
    (48, 'B.Fab', 'user'),
    (49, 'F.Fab', 'user'),
)


def _mm(value):
    """A coordinate as KiCad spells it: fixed decimals, no trailing zeros."""
    text = f'{float(value):.4f}'.rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def _strip(node):
    """A copy of ``node`` without the per-instance or external bits.

    ``uuid`` is regenerated per placed instance, and ``model`` is a 3D-model
    reference that is irrelevant to fabrication and would drag a path into the
    board.  Dropping both leaves the geometry -- pads, graphics, courtyard --
    byte-for-byte the same as the library's, which is what keeps DRC's
    ``lib_footprint_mismatch`` quiet: the embedded copy still matches.
    """
    if not isinstance(node, Node):
        return node
    if node.tag in ('uuid', 'model'):
        return None
    copy = Node([node[0]])
    for item in node[1:]:
        if isinstance(item, Node):
            kept = _strip(item)
            if kept is not None:
                copy.append(kept)
        else:
            copy.append(item)
    return copy


def _embed_footprint(lib_id, ref, value, x, y, angle, pad_nets, source_text):
    """The library footprint as a placed board footprint.

    The library's ``.kicad_mod`` is embedded verbatim except for the instance
    specifics: the name gains its library prefix, the Reference and Value fields
    carry the placed part's, and each pad gains its net.
    """
    node = _strip(parse(source_text))
    node[1] = Q(lib_id)
    node.insert(2, Node(['tstamp', Q('ts-' + ref)]))
    node.insert(3, Node(['at', _mm(x), _mm(y), str(int(angle))]))
    for prop in children(node, 'property'):
        names = atoms(prop)
        if names and names[0] == 'Reference':
            prop[2] = Q(ref)
        elif names and names[0] == 'Value':
            prop[2] = Q(value)
    for pad in children(node, 'pad'):
        number = atoms(pad)[0] if atoms(pad) else None
        net = pad_nets.get(number)
        if net:
            pad.append(Node(['net', Q(net)]))
    return node


def thickness_declaration(model):
    """The thickness ``model`` is written with, and where that value came from.

    The model carries ``board_thickness_mm`` as the spec stated it.  A model
    without one -- the spec stated none -- is still written, with the engine
    default spelled out, and the declaration says ``not_verified``: the engine
    would apply the same default to a silent file anyway, so writing it changes
    nothing about the board and labelling it changes what a reader may believe.
    """
    return board_thickness.declaration(model.get('board_thickness_mm'))


def render_board(model):
    """Serialize a board model to ``.kicad_pcb`` text.  Pure: same model, same bytes."""
    root = Node(['kicad_pcb'])
    root.append(Node(['version', '20260206']))
    root.append(Node(['generator', 'kfr']))
    thickness = board_thickness.format_mm(thickness_declaration(model)['value_mm'])
    root.append(Node(['general', Node(['thickness', thickness])]))
    layers = Node(['layers'])
    for number, name, kind in LAYERS:
        layers.append(Node([str(number), Q(name), kind]))
    root.append(layers)
    root.append(Node(['setup', Node(['pad_to_mask_clearance', '0']),
                      Node(['solder_mask_min_width', '0.25'])]))
    root.append(Node(['net', '0', Q('')]))
    codes = {name: index for index, name in enumerate(sorted(model['nets']), start=1)}
    for name in sorted(model['nets']):
        root.append(Node(['net', str(codes[name]), Q(name)]))

    for footprint in model['footprints']:
        pad_nets = {num: net for num, net in footprint['pads'].items() if net}
        root.append(_embed_footprint(
            footprint['lib_id'], footprint['ref'], footprint['value'],
            footprint['x'], footprint['y'], footprint['angle'], pad_nets,
            Path(footprint['source']).read_text(encoding='utf-8')))

    for track in model['tracks']:
        root.append(Node(['segment',
                          Node(['start', _mm(track['start'][0]), _mm(track['start'][1])]),
                          Node(['end', _mm(track['end'][0]), _mm(track['end'][1])]),
                          Node(['width', _mm(track['width'])]),
                          Node(['layer', Q(track['layer'])]),
                          Node(['net', str(codes[track['net']])])]))

    for via in model['vias']:
        root.append(Node(['via',
                          Node(['at', _mm(via['x']), _mm(via['y'])]),
                          Node(['size', _mm(model['via_diameter'])]),
                          Node(['drill', _mm(model['via_drill'])]),
                          Node(['layers', Q('F.Cu'), Q('B.Cu')]),
                          Node(['net', str(codes[via['net']])])]))

    outline = model['outline']
    x0, y0, x1, y1 = outline['x0'], outline['y0'], outline['x1'], outline['y1']
    for a, b, c, d in ((x0, y0, x1, y0), (x1, y0, x1, y1),
                       (x1, y1, x0, y1), (x0, y1, x0, y0)):
        root.append(Node(['gr_line', Node(['start', _mm(a), _mm(b)]),
                          Node(['end', _mm(c), _mm(d)]),
                          Node(['layer', Q('Edge.Cuts')]), Node(['width', '0.1'])]))

    return dumps(root) + '\n'


#: The rules a synthesized board declares when its spec names no rule profile: the
#: synthesis tool's own choice, which the gate reports as not verified (R1_rule_source).
TOOL_CHOSEN_RULES = {'min_through_hole_diameter': 0.3, 'min_hole_to_hole': 0.25,
                     'min_copper_edge_clearance': 0.3, 'min_via_annular_width': 0.1}


class SynthesisRuleError(ValueError):
    """Generated dimensions violate the selected or retained project rules."""


def synthesis_rules(model):
    """The design rules a synthesized board declares.

    With a ``rule_profile`` the profile's minimums are written, and the router's own
    sizes must meet them: a board routed below its profile is refused, never relaxed to
    fit. Without one, the tool's own choice (``TOOL_CHOSEN_RULES``) is written and the
    gate marks the rule source not verified."""
    if not model.get('rule_profile'):
        return dict(TOOL_CHOSEN_RULES, min_clearance=model['clearance'], min_track_width=model['track_width'])
    from .. import rules as rule_module
    profile = json.loads(rule_module.PROFILES.read_text(encoding='utf-8'))['profiles'][model['rule_profile']]
    minimums = {key: profile['rules'][key]['value'] for key in rule_module.RULE_KEYS}
    routed = {'min_track_width': model['track_width'], 'min_clearance': model['clearance'],
              'min_through_hole_diameter': model['via_drill'], 'min_via_diameter': model['via_diameter'],
              'min_via_annular_width': (model['via_diameter'] - model['via_drill']) / 2}
    below = ['%s %.4g < %.4g' % (k, v, minimums[k]) for k, v in routed.items() if v < minimums[k] - 1e-9]
    if below:
        raise SynthesisRuleError('the synthesized board is routed below rule profile %s: %s'
                         % (model['rule_profile'], '; '.join(below)))
    return minimums


def _design_rule_payload(model, outdir):
    """Prepare and validate project settings without writing any output.

    KiCad's DRC reads clearance and track width from the project's netclasses and
    design rules; a board whose rules are only in the file's defaults is a board
    checked against whatever KiCad happened to pick.  The rules here are the same
    ones the router routed with, so DRC is judging the design against the rules it
    was built to.
    """
    project_path = Path(outdir) / f'{model["project"]}.kicad_pro'
    payload = json.loads(project_path.read_text(encoding='utf-8')) \
        if project_path.is_file() else {}
    rules = payload.setdefault('board', {}).setdefault('design_settings', {}) \
        .setdefault('rules', {})
    for key, value in synthesis_rules(model).items():
        rules[key] = max(value, rules.get(key, value))
    desired = {
        'name': 'Default',
        'clearance': model['clearance'],
        'track_width': model['track_width'],
        # the router's own via sizes (a model without them keeps the earlier 0.8 / 0.4)
        'via_diameter': model.get('via_diameter', 0.8),
        'via_drill': model.get('via_drill', 0.4),
        'diff_pair_width': 0.2,
        'diff_pair_gap': 0.25,
    }
    classes = payload.setdefault('net_settings', {}).setdefault('classes', [])
    default = next((c for c in classes if c['name'] == 'Default'), None)
    if default is None:
        default = {}
        classes.append(default)
    for key, value in desired.items():
        if key == 'name':
            default[key] = value
        elif default.get(key) is None:
            default[key] = value
        else:
            default[key] = max(value, default[key])
    # Retained settings are constraints too: refuse incompatible generated
    # dimensions before replacing the previous board or project.
    drill, diameter = model.get('via_drill', 0.4), model.get('via_diameter', 0.8)
    measured = {'min_track_width': model['track_width'], 'min_clearance': model['clearance'],
                'min_through_hole_diameter': drill, 'min_via_diameter': diameter,
                'min_via_annular_width': (diameter - drill) / 2}
    below = [key for key, value in measured.items() if value < rules.get(key, 0) - 1e-9]
    for key, value in (('track_width', model['track_width']), ('clearance', model['clearance']),
                       ('via_drill', drill), ('via_diameter', diameter)):
        if value < default[key] - 1e-9:
            below.append('Default.' + key)
    if below:
        raise SynthesisRuleError('the synthesized board is below retained project rules: ' + ', '.join(below))
    # The schematic fields of the class belong to it as much as its board
    # fields: without them the engine plots every schematic wire with no stroke.
    schematic_defaults.fill(payload)
    return project_path, payload


def _write_design_rules(model, outdir):
    """Write validated settings while retaining stricter rules and other netclasses."""
    project_path, payload = _design_rule_payload(model, outdir)
    io.write_json(project_path, payload)


def _write_board_facts(model, outdir):
    """Write a factual board-facts file; the decisions are left for a human.

    The facts state what the board *is* -- layers, thickness, rules, counts -- and
    flag the fabrication *decisions* (finish, mask colour, copper weight) as open,
    so a generated board never silently asserts a choice only a human can make.
    The thickness is printed as the board file carries it, with its origin: the
    spec's own value, or the engine default labelled as not_verified.
    This file is a review aid: it is ``board-facts.md``, never ``fab-notes.md``.
    The gate's F9 clause reads ``fab-notes.md``, and a file this writer produced
    on its own would make that clause unfailable -- the defect this split exists
    to close.  Designer notes come only from the spec, via :func:`write_board`'s
    ``fabnotes``.
    """
    thickness = thickness_declaration(model)
    thickness_line = (f'- board thickness: {board_thickness.format_mm(thickness["value_mm"])}'
                      f' mm ({thickness["label"]})')
    if thickness['status'] != 'stated':
        thickness_line += (' -- not_verified: nobody decided this value; state '
                           'board_thickness_mm in the spec')
    notes = [
        f'# Board facts -- {model["project"]}',
        '',
        'Generated; review before sending to a fabricator.  These are the facts',
        'the emitter can state, not the designer\'s fabrication notes.',
        '',
        '## Board',
        f'- copper layers: 2 (F.Cu, B.Cu)',
        thickness_line,
        f'- clearance: {model["clearance"]:.2f} mm',
        f'- track width: {model["track_width"]:.2f} mm',
        '',
        '## Contents',
        f'- footprints placed: {len(model["footprints"])}',
        f'- nets: {len(model["nets"])}',
        f'- copper tracks: {len(model["tracks"])}',
        '',
        '## Decisions a human must make (not asserted here)',
        '- surface finish (ENIG / HASL / ...)',
        '- solder mask colour',
        '- copper weight',
        '- silkscreen colour',
        '',
    ]
    io.write_bytes(Path(outdir) / 'board-facts.md',
                   ('\n'.join(notes)).encode('utf-8'))


def write_board(model, outdir, fabnotes=None):
    """Write a synthesized board, its project rules and the human's fab notes.

    ``fabnotes`` is the designer's markdown from the spec, written verbatim as
    ``fab-notes.md`` -- the artifact the gate's F9 clause checks.  When it is
    absent the file is removed, so a stale note from an earlier run can never
    stand in for an intent nobody stated.  The facts the emitter may state on
    its own go to ``board-facts.md``, which nothing gates on.
    """
    outdir = Path(outdir)
    project_path, payload = _design_rule_payload(model, outdir)
    board_bytes = render_board(model).encode('utf-8')
    outdir.mkdir(parents=True, exist_ok=True)
    board = outdir / f'{model["project"]}.kicad_pcb'
    io.write_bytes(board, board_bytes)
    io.write_json(project_path, payload)
    _write_board_facts(model, outdir)
    notes_path = outdir / 'fab-notes.md'
    if fabnotes is None:
        try:
            notes_path.unlink()
        except FileNotFoundError:
            pass
    else:
        io.write_bytes(notes_path, fabnotes.encode('utf-8'))
    return {'board': board, 'project': outdir / f'{model["project"]}.kicad_pro',
            'board_thickness': thickness_declaration(model)}
