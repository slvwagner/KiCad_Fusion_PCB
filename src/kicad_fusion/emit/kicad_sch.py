"""Write a synthesized schematic: the sheet KiCad loads and netlists.

The dialect is not ours to choose.  These sheets are written at
``(version 20250114)`` / ``generator_version "9.0"`` -- the grammar the 19 template
schematics in the pinned install are written in, and the grammar a hand-written
fixture was **measured** to load, netlist and ERC cleanly under KiCad 10.  The
pinned libraries, meanwhile, are written at ``(version 20251024)``.  So a library
symbol cannot be copied through: it has to be re-serialized into the sheet's older
dialect, which is why :func:`sheet_symbol` exists and why the resolver hands over
parsed nodes rather than text.

What that rewriting has to remove was measured rather than guessed, by diffing the
tags that occur under ``lib_symbols`` in the 36 KiCad-authored template sheets
against the tags in the whole pinned library corpus.  Four tags occur in the
libraries and never in a sheet: ``in_pos_files``,
``duplicate_pin_numbers_are_jumpers``, ``show_name`` and ``body_styles`` -- the
10-dialect additions.  They are dropped.  Nothing else is: ``do_not_autoplace`` and
the rest of the 10-dialect vocabulary do occur in real 20250114 sheets, so dropping
them would be inventing a rule rather than following one.

Every ``uuid`` is content-addressed through ``uuid5``, so regenerating from the same
spec and seed reproduces the same bytes -- which is what makes the output hashable
evidence rather than merely similar to the last run.
"""

import json
import uuid
from pathlib import Path

from .. import io
from ..ir.sexpr import Node, Q, dumps

__all__ = ['SchEmitError', 'SHEET_VERSION', 'GENERATOR_VERSION', 'FONT_SIZE',
           'sheet_symbol', 'render_sheet', 'render_lib_table', 'write_project', 'mm']

SHEET_VERSION = '20250114'
GENERATOR_VERSION = '9.0'
FONT_SIZE = 1.27

# Tags the pinned 10-dialect libraries carry that no KiCad-authored 20250114 sheet
# has.  Measured; see the module docstring for the command that re-checks it.
_DIALECT_DROP = frozenset((
    'in_pos_files',
    'duplicate_pin_numbers_are_jumpers',
    'show_name',
    'body_styles',
))

# At the top of a symbol entry, these are also spent: `extends` because the units
# below are already the base's, and `symbol`/`property` because both are re-emitted
# from the flattened view.  `_strip` filters children, so the top level needs its own
# guard -- and did not have one until a test caught `in_pos_files` going straight
# through while the docstring claimed it was dropped.
_SYMBOL_SKIP = _DIALECT_DROP | frozenset(('extends', 'symbol', 'property'))

_NAMESPACE = uuid.UUID('6d3f1b1e-3d7a-4a2f-9d5e-2f7c0a4b8e11')


class SchEmitError(RuntimeError):
    """Raised when a design cannot be written as a schematic."""


def mm(value):
    """A coordinate as KiCad spells it: fixed decimals, no trailing zeros.

    Six decimals is far finer than the 1.27 mm grid, and the trailing-zero trim
    keeps ``99.06`` from becoming ``99.060000``, which would still load but would
    make a byte-level diff against KiCad's own output unreadable.
    """
    text = f'{float(value):.6f}'.rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def _uuid(*parts):
    return str(uuid.uuid5(_NAMESPACE, '/'.join(str(part) for part in parts)))


def _strip(node):
    """A copy of ``node`` without the 10-dialect tags, at any depth."""
    if not isinstance(node, Node):
        return node
    copy = Node([node[0]])
    for item in node[1:]:
        if isinstance(item, Node):
            if item.tag in _DIALECT_DROP:
                continue
            copy.append(_strip(item))
        else:
            copy.append(item)
    return copy


def sheet_symbol(definition):
    """The ``lib_symbols`` entry for a resolved symbol, in the sheet's dialect.

    The entry is named ``"Library:Name"`` while its nested unit sub-symbols keep the
    bare ``Name_<unit>_<style>`` -- which is what KiCad writes, and the reason the
    name has to be rewritten here rather than at the index: the index works in
    library terms, only the sheet cares about the nickname.
    """
    node = definition.node
    if len(node) < 2 or isinstance(node[1], Node):
        raise SchEmitError(f'{definition.lib_id}: symbol node has no name')

    entry = Node([node[0], Q(definition.lib_id)])
    for item in node[1:]:
        if not isinstance(item, Node) or item.tag in _SYMBOL_SKIP:
            continue
        entry.append(_strip(item))

    for prop in definition.property_nodes:
        entry.append(_strip(prop))
    for _, unit in definition.unit_nodes:
        entry.append(_strip(unit))
    return entry


def _effects(hidden=False, justify=None):
    effect = Node(['effects', Node(['font', Node(['size', mm(FONT_SIZE), mm(FONT_SIZE)])])])
    if justify:
        effect.append(Node(['justify', justify]))
    if hidden:
        effect.append(Node(['hide', 'yes']))
    return effect


def _property(name, value, x, y, hidden=False):
    return Node(['property', Q(name), Q('' if value is None else str(value)),
                 Node(['at', mm(x), mm(y), '0']),
                 _effects(hidden=hidden)])


def _symbol_instance(entry, project, root_uuid):
    """One placed part: identity, position, fields, pin uuids, project instance."""
    ref = entry['ref']
    x, y = entry['at'][0], entry['at'][1]
    angle = int(entry.get('angle') or 0)
    node = Node(['symbol', Node(['lib_id', Q(entry['lib_id'])])])
    at = Node(['at', mm(x), mm(y), str(angle)])
    if entry.get('mirror'):
        at.append(entry['mirror'])
    node.append(at)
    node.append(Node(['unit', str(entry.get('unit', 1))]))
    node.append(Node(['exclude_from_sim', 'no']))
    node.append(Node(['in_bom', 'yes']))
    node.append(Node(['on_board', 'yes']))
    node.append(Node(['dnp', 'no']))
    node.append(Node(['uuid', Q(_uuid(project, 'symbol', ref))]))

    node.append(_property('Reference', ref, x, y - 2.54))
    node.append(_property('Value', entry.get('value') or '', x, y - 5.08))
    node.append(_property('Footprint', entry.get('footprint') or '', x, y, hidden=True))
    node.append(_property('Datasheet', entry.get('datasheet') or '', x, y, hidden=True))
    node.append(_property('Description', entry.get('description') or '', x, y, hidden=True))

    for number in sorted(entry['pin_numbers'], key=_pin_sort):
        node.append(Node(['pin', Q(number),
                          Node(['uuid', Q(_uuid(project, 'pin', ref, number))])]))

    node.append(Node(['instances', Node([
        'project', Q(project),
        Node(['path', Q('/' + root_uuid),
              Node(['reference', Q(ref)]),
              Node(['unit', str(entry.get('unit', 1))])])])]))
    return node


def _pin_sort(number):
    """Numeric order where the number is numeric, lexicographic where it is not.

    Pin numbers are opaque strings (``EP``, ``A``, ``K``), so a plain ``sorted``
    would put ``10`` before ``2`` and an ``int()`` would raise on the regulator.
    """
    try:
        return (0, int(number), '')
    except (TypeError, ValueError):
        return (1, 0, str(number))


def render_sheet(model):
    """Render one sheet to text.  Pure: the same model gives the same bytes."""
    project = model['project']
    root_uuid = _uuid(project, 'root')
    root = Node(['kicad_sch'])
    root.append(Node(['version', SHEET_VERSION]))
    root.append(Node(['generator', Q('kfr')]))
    root.append(Node(['generator_version', Q(GENERATOR_VERSION)]))
    root.append(Node(['uuid', Q(root_uuid)]))
    root.append(Node(['paper', Q(model.get('paper') or 'A4')]))
    if model.get('title'):
        root.append(Node(['title_block', Node(['title', Q(model['title'])])]))

    library = Node(['lib_symbols'])
    for definition in model['lib_symbols']:
        library.append(sheet_symbol(definition))
    root.append(library)

    for wire in model['wires']:
        (x1, y1), (x2, y2) = wire['start'], wire['end']
        root.append(Node(['wire',
                          Node(['pts', Node(['xy', mm(x1), mm(y1)]),
                                      Node(['xy', mm(x2), mm(y2)])]),
                          Node(['stroke', Node(['width', '0']), Node(['type', 'solid'])]),
                          Node(['uuid', Q(_uuid(project, 'wire', wire['key']))])]))
    for point in model.get('junctions') or ():
        x, y = point
        root.append(Node(['junction', Node(['at', mm(x), mm(y)]),
                          Node(['diameter', '0']), Node(['color', '0', '0', '0', '0']),
                          Node(['uuid', Q(_uuid(project, 'junction', mm(x), mm(y)))])]))
    for label in model['labels']:
        x, y = label['at']
        root.append(Node(['label', Q(label['net']),
                          Node(['at', mm(x), mm(y), str(int(label.get('angle') or 0))]),
                          _effects(justify='left bottom'),
                          Node(['uuid', Q(_uuid(project, 'label', label['key']))])]))
    for entry in model['symbols']:
        root.append(_symbol_instance(entry, project, root_uuid))

    root.append(Node(['sheet_instances', Node(['path', Q('/'), Node(['page', Q('1')])])]))
    root.append(Node(['embedded_fonts', 'no']))
    return dumps(root) + '\n'


def render_lib_table(libraries):
    """A project ``sym-lib-table`` registering ``{nickname: source file}``.

    Kept here rather than fetched from a template: the grammar is three lines and was
    read off the table KiCad 10 writes for itself.  ``${KIPRJMOD}`` and not an absolute
    path, so the project moves with its library.
    """
    rows = ''.join(
        f'\t(lib (name "{name}") (type "KiCad") '
        f'(uri "${{KIPRJMOD}}/{Path(source).name}") (options "") (descr ""))\n'
        for name, source in sorted(libraries.items()))
    return f'(sym_lib_table\n\t(version 7)\n{rows})\n'


def write_project(model, outdir):
    """Write the sheet, its project file, and the libraries it names.  Returns the paths.

    The project file is deliberately near-empty: KiCad fills every unset option from
    its own defaults, and anything asserted here -- netclasses, DRC rules, board
    setup -- would be a design decision this pipeline has no basis for.  No ``erc``
    block is written either, so KiCad's default severity set is what the ERC clause
    is measured against rather than a set we picked to pass it.

    The libraries *are* written, because the sheet's symbols name them.  Nothing here
    needs them -- every symbol is embedded, which is why the sheet loads, netlists and
    ERC-checks without them -- but a project that names a library it does not hold is a
    project nobody can edit, and KiCad reports exactly that.  Copying the file in and
    pointing the table at it is the whole fix.
    """
    outdir = Path(outdir)
    project = model['project']
    libraries = model.get('libraries') or {}
    paths = {'schematic': outdir / f'{project}.kicad_sch',
             'project': outdir / f'{project}.kicad_pro'}
    try:
        # A shared project also owns board constraints. Regenerating a sheet
        # must not replace those settings before the board writer validates them.
        existing_project = paths['project'].is_file()
        if existing_project:
            payload = json.loads(paths['project'].read_text(encoding='utf-8'))
            if not isinstance(payload, dict):
                raise ValueError('project settings must be a JSON object')
        outdir.mkdir(parents=True, exist_ok=True)
        io.write_bytes(paths['schematic'], render_sheet(model).encode('utf-8'))
        defaults = {
            'meta': {'filename': paths['project'].name, 'version': 1},
            'schematic': {},
            'sheets': [],
            'libraries': {'pinned_footprint_libs': [], 'pinned_symbol_libs': []},
            'text_variables': {},
        }
        if not existing_project:
            io.write_bytes(paths['project'],
                           (json.dumps(defaults, indent=2, sort_keys=True) + '\n').encode('utf-8'))
        if libraries:
            paths['lib_table'] = outdir / 'sym-lib-table'
            io.write_bytes(paths['lib_table'], render_lib_table(libraries).encode('utf-8'))
            for name, source in sorted(libraries.items()):
                target = outdir / Path(source).name
                paths[f'library:{name}'] = target
                io.write_bytes(target, Path(source).read_bytes())
    except (OSError, RuntimeError, ValueError) as error:
        raise SchEmitError(f'{outdir}: {error}') from None
    return paths
