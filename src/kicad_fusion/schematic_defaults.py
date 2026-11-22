"""Schematic net-class defaults in a project file: written by every writer, repaired when missing.

A net class in a ``.kicad_pro`` carries two kinds of field.  The board fields
(clearance, track width, via size, differential pair) are design rules.  The
schematic fields (``wire_width``, ``bus_width``, ``line_style``) only say how a
wire of that class is drawn.  The engine writes both into every class of every
project it saves, and it does not fill a missing schematic field when it reads
one back: a class that lists only board fields is a class with no wire width.

Measured (docs/findings.md, "A net class without its schematic fields draws no
wires"): the schematic export of such a project puts every wire into a group
styled ``stroke:none`` and draws each junction with a radius of 0.0001 -- the
wires are in the file and the picture is empty.  A converter that wrote the
board rules of a net class and nothing else produced exactly that.

- ``load`` -- the defaults, read from ``schematic_defaults.json``: the values the
  engine's own shipped project files carry, with where they were read.  They
  are data, re-checked against the installed engine by
  ``tests/test_schematic_defaults_engine.py``; no value is written down here.
- ``fill`` -- what every writer of a net class calls: adds the absent schematic
  fields to each class of a project document, in place.  A field that is
  present keeps its value, whatever it is.
- ``missing`` -- what ``fill`` would add, without changing anything.
- ``repair`` -- an existing project file: adds only the missing schematic
  fields and proves the rest of the file stayed byte for byte.  The file is
  first re-serialised unchanged; unless that reproduces its bytes exactly,
  nothing is written (exit 2).  The new file is then the same serialisation
  with the added members, so every other byte -- every board rule among them --
  is the one that was there.
- ``defaults_from`` -- the same three fields read from the ``Default`` class of
  a project file the engine wrote (``--template``), for a caller that wants
  the installed engine's own file as the source rather than the recorded data.

Copies are not writers.  A step that copies a project file byte for byte
(a playground, a linked import, a return project) carries what its source
carries; the schematic evidence build reports a sheet whose export draws no
wire (``review/schematic.py``), and this command repairs the file.

CLI: ``python -m kicad_fusion.schematic_defaults repair <project.kicad_pro>
[--report <report.json>] [--template <engine-written.kicad_pro>] | check
<project.kicad_pro>``.  ``repair``: exit 0 nothing to add, 5 fields were added (a
finding was repaired, and the report says so), 2 bad input.  ``check`` writes
nothing: 0 nothing missing, 5 fields missing, 2 bad input.
"""

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

from . import io

__all__ = ['SchematicDefaultsError', 'FIELDS', 'load', 'defaults_from', 'missing', 'fill',
           'repair', 'check']

DEFAULTS = Path(__file__).with_name('schematic_defaults.json')
FIELDS = ('bus_width', 'line_style', 'wire_width')
EXIT_OK, EXIT_FINDINGS, EXIT_TOOLING = 0, 5, 2
REPORT_KIND = 'schematic_defaults_repair'


class SchematicDefaultsError(ValueError):
    """A defaults file or a project file that cannot be used as asked."""


def _plain_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load(path=DEFAULTS):
    """``{'values': {field: value}, 'source': {...}}`` from the recorded defaults."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    values = data.get('net_class')
    if not isinstance(values, dict) or set(values) != set(FIELDS) \
            or not all(_plain_number(values[key]) for key in FIELDS):
        raise SchematicDefaultsError('the recorded schematic defaults must state exactly '
                                     + ', '.join(FIELDS) + ' as numbers')
    return {'values': {key: values[key] for key in FIELDS},
            'source': dict(data.get('source') or {}, file=Path(path).name)}


def defaults_from(project_file):
    """The schematic fields of the ``Default`` class of an engine-written project file."""
    path = Path(project_file)
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode('utf-8-sig'))
    except (OSError, ValueError) as error:
        raise SchematicDefaultsError(f'unreadable template {path}: {error}') from None
    classes = doc.get('net_settings', {}).get('classes') if isinstance(doc, dict) else None
    default = next((c for c in classes or [] if isinstance(c, dict)
                    and c.get('name') == 'Default'), None)
    if default is None:
        raise SchematicDefaultsError(f'template {path} has no Default net class to read')
    lacking = [key for key in FIELDS if not _plain_number(default.get(key))]
    if lacking:
        raise SchematicDefaultsError(f'template {path}: its Default net class states no '
                                     + ', '.join(lacking))
    return {'values': {key: default[key] for key in FIELDS},
            'source': {'read_from': 'the Default net class of the template project file',
                       'file': path.name, 'sha256': hashlib.sha256(raw).hexdigest()}}


def _classes(doc):
    """The net classes of a project document, or raise when the shape is not one."""
    if not isinstance(doc, dict):
        raise SchematicDefaultsError('a project file is a JSON object')
    settings = doc.get('net_settings')
    if settings is None:
        return []
    if not isinstance(settings, dict):
        raise SchematicDefaultsError('net_settings is not an object')
    classes = settings.get('classes')
    if classes is None:
        return []
    if not isinstance(classes, list) or not all(isinstance(c, dict) for c in classes):
        raise SchematicDefaultsError('net_settings.classes is not a list of objects')
    return classes


def missing(doc, defaults=None):
    """``[{'class', 'field', 'value'}]``: what :func:`fill` would add.  Nothing changes."""
    values = (defaults or load())['values']
    return [{'class': cls.get('name'), 'field': key, 'value': values[key]}
            for cls in _classes(doc) for key in FIELDS if key not in cls]


def _sorted_insert(cls, additions):
    """``cls`` with ``additions``, in key order when it was in key order, else appended."""
    keys = list(cls)
    if keys == sorted(keys):
        merged = dict(cls, **additions)
        return {key: merged[key] for key in sorted(merged)}
    return dict(cls, **additions)


def fill(doc, defaults=None):
    """Add the absent schematic fields to every net class of ``doc``, in place.

    Returns what was added (the shape of :func:`missing`).  A present field is
    never touched, a class is never added, and a project with no net class
    stays without one: the engine then builds its own Default class, which
    carries these fields.
    """
    values = (defaults or load())['values']
    classes = _classes(doc)
    added = []
    for position, cls in enumerate(classes):
        additions = {key: values[key] for key in FIELDS if key not in cls}
        if not additions:
            continue
        classes[position] = _sorted_insert(cls, additions)
        added.extend({'class': cls.get('name'), 'field': key, 'value': additions[key]}
                     for key in FIELDS if key in additions)
    return added


# The ways a project file is laid out on disk.  The engine writes two-space
# indentation with its keys in order; this package's own writers add sorted or
# unsorted variants.  A file must be reproduced by one of them before it is
# rewritten -- that reproduction is the proof that only the additions differ.
_LAYOUTS = tuple({'indent': indent, 'sort_keys': sort_keys, 'ensure_ascii': ensure_ascii}
                 for indent in (2, 4, 1, '\t', None)
                 for sort_keys in (False, True)
                 for ensure_ascii in (False, True))


def _render(doc, layout, newline, final_newline, bom):
    text = json.dumps(doc, **layout)
    if newline != '\n':
        text = text.replace('\n', newline)
    return (b'\xef\xbb\xbf' if bom else b'') + (text + (newline if final_newline else '')) \
        .encode('utf-8')


def _layout_of(raw, doc):
    """The serialisation that reproduces ``raw`` from ``doc`` exactly, or ``None``."""
    bom = raw.startswith(b'\xef\xbb\xbf')
    body = raw[3:] if bom else raw
    newline = '\r\n' if b'\r\n' in body else '\n'
    final_newline = body.endswith(newline.encode('ascii'))
    for layout in _LAYOUTS:
        try:
            if _render(doc, layout, newline, final_newline, bom) == raw:
                return lambda value, layout=layout: _render(value, layout, newline,
                                                            final_newline, bom)
        except (TypeError, ValueError):
            continue
    return None


def _read_project(path):
    path = Path(path)
    if not path.is_file():
        raise SchematicDefaultsError(f'no project file at {path}')
    raw = path.read_bytes()
    try:
        doc = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raise SchematicDefaultsError(f'{path} is not a readable project file: {error}') from None
    _classes(doc)
    return path, raw, doc


def check(project, defaults=None):
    """``(exit_code, report)`` -- which schematic fields a project file lacks.  Read-only."""
    defaults = defaults or load()
    path, raw, doc = _read_project(project)
    lacking = missing(doc, defaults)
    report = {'schema_version': 1, 'kind': 'schematic_defaults_check', 'project': str(path),
              'sha256': hashlib.sha256(raw).hexdigest(),
              'net_classes': [cls.get('name') for cls in _classes(doc)],
              'missing': lacking, 'defaults_source': defaults['source'],
              'verdict': 'missing' if lacking else 'complete'}
    if lacking:
        report['statement'] = ('%d schematic field(s) of %d net class(es) are absent; the '
                               'engine draws the wires of such a class with no stroke'
                               % (len(lacking), len({item['class'] for item in lacking})))
    return (EXIT_FINDINGS if lacking else EXIT_OK), report


def repair(project, defaults=None):
    """``(exit_code, report)`` -- add the missing schematic fields to a project file.

    Exit 0 and no write when nothing is missing.  Exit 5 when fields were
    added: the file was deficient, and the report says what was added, with
    the sha256 before and after.  Everything else in the file is proven
    unchanged twice: the unchanged document reproduces the old bytes through
    the serialisation that then writes the new ones, and the new file read
    back equals the old document once the added fields are taken out again.
    """
    defaults = defaults or load()
    path, raw, doc = _read_project(project)
    before = hashlib.sha256(raw).hexdigest()
    report = {'schema_version': 1, 'kind': REPORT_KIND, 'project': str(path),
              'sha256_before': before, 'sha256_after': before, 'added': [],
              'defaults_source': defaults['source'],
              'net_classes': [cls.get('name') for cls in _classes(doc)],
              'board_rules_touched': False}
    lacking = missing(doc, defaults)
    if not lacking:
        report.update(verdict='nothing_to_add',
                      statement='every net class already states its schematic fields; '
                                'the file was not written')
        return EXIT_OK, report
    render = _layout_of(raw, doc)
    if render is None:
        raise SchematicDefaultsError(
            f'{path} is not laid out in a way this command can reproduce byte for byte; '
            'nothing was written, because the rest of the file could not be proven '
            'unchanged')
    repaired = copy.deepcopy(doc)
    added = fill(repaired, defaults)
    data = render(repaired)
    # The proof, before anything is written: take the additions out of what
    # will be written and the original document must come back, whole.
    restored = json.loads(data.decode('utf-8-sig'))
    for item in added:
        cls = next(c for c in _classes(restored) if c.get('name') == item['class']
                   and item['field'] in c)
        del cls[item['field']]
    if restored != doc or render(restored) != raw:
        raise SchematicDefaultsError('the rewrite would change more than the added fields; '
                                     'nothing was written')
    io.write_bytes(path, data)
    report.update(sha256_after=hashlib.sha256(data).hexdigest(), added=added,
                  verdict='repaired',
                  statement='a finding was repaired: %d schematic field(s) were absent from %d '
                            'net class(es) and have been added; no value that was present '
                            'changed, and every other byte of the file is the one that was '
                            'there' % (len(added), len({item['class'] for item in added})),
                  unchanged_proof='the unchanged document reproduces the old file byte for '
                                  'byte through the serialisation that wrote the new one; '
                                  'the new file with the added fields removed equals the old '
                                  'document and the old bytes')
    return EXIT_FINDINGS, report


def _write_report(report, target, project):
    target = Path(target)
    if target.resolve() == Path(project).resolve():
        raise SchematicDefaultsError('--report names the project file itself')
    if not target.parent.is_dir():
        raise SchematicDefaultsError(f'--report {target}: the directory does not exist')
    io.write_bytes(target, (json.dumps(report, indent=2, ensure_ascii=False) + '\n')
                   .encode('utf-8'))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Schematic net-class defaults of a KiCad project file.')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('repair', 'add only the missing schematic fields of each net class; '
                                  'exit 0 nothing to add, 5 added, 2 bad input'),
                       ('check', 'report the missing schematic fields; writes nothing')):
        command = commands.add_parser(name, help=text)
        command.add_argument('project', help='the .kicad_pro file')
        command.add_argument('--template', help='an engine-written project file to read the '
                                                'defaults from, instead of the recorded ones')
        command.add_argument('--report', help='write the report to this file as well')
    args = parser.parse_args(argv)
    try:
        defaults = defaults_from(args.template) if args.template else load()
        if args.report and Path(args.report).resolve() == Path(args.project).resolve():
            raise SchematicDefaultsError('--report names the project file itself')
        code, report = (repair if args.command == 'repair' else check)(args.project, defaults)
        if args.report:
            _write_report(report, args.report, args.project)
    except (SchematicDefaultsError, OSError, RuntimeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
