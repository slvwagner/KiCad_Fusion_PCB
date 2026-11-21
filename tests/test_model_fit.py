"""The model fit pre-check, on synthetic boards and synthetic STEP solids.

Every model is made of boxes written here; every board is text written here.
One part is deliberately asymmetric (three leads, no mirror or turn maps its
pads onto themselves) and sits once on top and once, flipped, on the bottom,
so each law is exercised on both sides.  Each mismatch kind has a positive
control: a fixture that differs from the passing one in exactly that respect
and must be reported as that mismatch.

The geometry tests need the OCP bindings (``toolchain fetch ocp_bindings``);
the tests of the verdict logic and the exit codes run without them.
"""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import ocp
from kicad_fusion.verify import model_fit

HEADER = '''(kicad_pcb (version 20241229) (generator "pcbnew") (generator_version "9.0")
 (general (thickness %s) (legacy_teardrops no)) (paper "A4")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user) (7 "B.SilkS" user)
  (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user)
  (29 "B.CrtYd" user) (35 "F.Fab" user) (33 "B.Fab" user))
 (setup (pad_to_mask_clearance 0))
 (net 0 "")
 (gr_rect (start 0 0) (end 40 30) (stroke (width 0.05) (type solid)) (fill no)
  (layer "Edge.Cuts"))
'''

# The asymmetric part.  Pads in the TOP footprint's file-local frame (y down):
PADS = [('1', -1.5, 0.8), ('2', -1.5, -0.2), ('3', 1.5, -0.8)]
PAD_SIZE = (0.8, 0.5)
COURTYARD = (-2.15, -1.25, 2.15, 1.25)
BODY = (-0.6, -1.0, 0.0, 0.6, 1.0, 1.0)


def flipped(pads):
    """The same part's pads as a bottom footprint stores them: mirrored in y."""
    return [(name, x, -y) for name, x, y in pads]


def part_boxes(leads=True, pads=PADS, body=BODY):
    """The body and one lead per pad, in the model's own frame (y UP): a top
    pad at file-local (x, y) is met by a lead at model (x, -y), running from
    the nominal body edge to the pad's outer edge."""
    boxes = [body]
    for _, x, y in pads if leads else ():
        boxes.append((x - 0.4 if x < 0 else BODY[3], -y - 0.2, 0.0,
                      BODY[0] if x < 0 else x + 0.4, -y + 0.2, 0.2))
    return boxes


def write_step(path, boxes):
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopoDS import TopoDS_Compound
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for x0, y0, z0, x1, y1, z1 in boxes:
        builder.Add(compound, BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape())
    writer = STEPControl_Writer()
    writer.Transfer(compound, STEPControl_AsIs)
    with contextlib.redirect_stdout(io.StringIO()):
        assert int(writer.Write(str(path))) == 1
    return path


def footprint(reference, side, at, theta=0, pads=None, outline=COURTYARD, family='PKG3',
              model=None, kind='smd', outline_layer='CrtYd', drill=None):
    front = 'B' if side == 'bottom' else 'F'
    pads = (flipped(PADS) if side == 'bottom' else PADS) if pads is None else pads
    text = ['(footprint "%s" (layer "%s.Cu") (at %s %s %s)' % (family, front, at[0], at[1], theta),
            '(property "Reference" "%s" (at 0 0) (layer "%s.SilkS"))' % (reference, front)]
    if outline is not None:
        text.append('(fp_rect (start %s %s) (end %s %s) (stroke (width 0.05) (type solid)) '
                    '(fill no) (layer "%s.%s"))' % (outline + (front, outline_layer)))
    for name, x, y in pads:
        hole = '(drill %s) ' % drill if drill else ''
        layers = '"*.Cu" "*.Mask"' if drill else '"%s.Cu" "%s.Mask"' % (front, front)
        text.append('(pad "%s" %s rect (at %s %s %s) (size %s %s) %s(layers %s))'
                    % (name, kind, x, y, theta, PAD_SIZE[0], PAD_SIZE[1], hole, layers))
    if model is not None:
        text.append(model)
    return '\n  '.join(text) + ')'


def model_node(path, offset=(0, 0, 0), rotate=(0, 0, 0), scale=(1, 1, 1)):
    return '(model "%s" (offset (xyz %s %s %s)) (scale (xyz %s %s %s)) (rotate (xyz %s %s %s)))' \
        % ((path,) + tuple(offset) + tuple(scale) + tuple(rotate))


def write_board(path, footprints, thickness=1.6):
    path.write_text(HEADER % thickness + '\n'.join(' ' + fp for fp in footprints) + '\n)\n',
                    encoding='utf-8')
    return path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Project:
    """A temp project: models/, a board, a model map with recorded hashes."""

    def __init__(self, case):
        holder = tempfile.TemporaryDirectory()
        case.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        (self.root / 'models').mkdir()
        self.board = self.root / 'board.kicad_pcb'
        self.map = self.root / 'model-map.json'
        self.entries, self.missing = {}, []

    def model(self, name, boxes):
        return write_step(self.root / 'models' / name, boxes)

    def assign(self, key, name, **extra):
        path = self.root / 'models' / name
        entry = {'path': 'models/' + name, 'offset': [0, 0, 0], 'rotate': [0, 0, 0],
                 'scale': [1, 1, 1]}
        if path.is_file():
            entry['sha256'] = digest(path)
        entry.update(extra)
        self.entries[key] = entry

    def run(self, footprints, thickness=1.6, **options):
        write_board(self.board, footprints, thickness)
        self.map.write_text(json.dumps({'schema_version': 1, 'models': self.entries,
                                        'missing_models': self.missing}))
        options.setdefault('height_limits', {'top': 5.0, 'bottom': 5.0})
        options.setdefault('stated_thickness', {'stated': thickness})
        return model_fit.run(self.board, root=self.root, model_map=self.map, **options)


def statuses(report, reference):
    part = next(p for p in report['parts'] if p['reference'] == reference)
    return {name: check['status'] for name, check in part['checks'].items()}


def mismatched(report, reference):
    return sorted(name for name, status in statuses(report, reference).items()
                  if status == model_fit.MISMATCH)


@unittest.skipUnless(ocp.available(), 'needs the OCP bindings (toolchain fetch ocp_bindings)')
class BothSidesTests(unittest.TestCase):
    """The same asymmetric part on top and, flipped, on the bottom."""

    def setUp(self):
        self.project = Project(self)
        self.project.model('part.step', part_boxes())
        self.project.assign('PKG3', 'part.step')
        self.top = footprint('U1', 'top', (10, 10), 90)
        self.bottom = footprint('U2', 'bottom', (25, 12), 270)

    def test_a_correct_part_passes_every_check_on_top_and_on_the_bottom(self):
        before = {p: digest(p) for p in (self.project.root / 'models').iterdir()}
        report = self.project.run([self.top, self.bottom])
        for reference in ('U1', 'U2'):
            self.assertEqual(set(statuses(report, reference).values()), {model_fit.PASS},
                             statuses(report, reference))
        summary = report['summary']
        self.assertEqual(summary['exit_code'], 0)
        self.assertEqual(summary['sides']['top']['references'], ['U1'])
        self.assertEqual(summary['sides']['bottom']['references'], ['U2'])
        self.assertEqual(summary['sides']['bottom']['pass'], 1)
        self.assertEqual(report['board']['sha256'], digest(self.project.board))
        self.assertEqual(report['bindings']['source'], 'toolchain')
        # measured values, not only verdicts
        seat = next(p for p in report['parts'] if p['reference'] == 'U2')['checks']['seat']
        self.assertEqual(seat['z_board_mm'], [-2.6, -1.6])       # under a 1.6 mm board
        self.assertEqual({p: digest(p) for p in (self.project.root / 'models').iterdir()}, before)

    def test_the_command_writes_only_its_report(self):
        self.project.run([self.top, self.bottom])
        board_before = digest(self.project.board)
        out = self.project.root / 'evidence' / 'fit.json'
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = model_fit.main([
                '--board', str(self.project.board), '--root', str(self.project.root),
                '--model-map', str(self.project.map), '--height-limit-top-mm', '5',
                '--height-limit-bottom-mm', '5', '--stated-thickness', 'stated=1.6',
                '--output', str(out)])
        self.assertEqual(code, 0, printed.getvalue())
        self.assertEqual(json.loads(out.read_text())['summary']['exit_code'], 0)
        self.assertEqual(digest(self.project.board), board_before)
        self.assertEqual(sorted(p.name for p in self.project.root.iterdir()),
                         ['board.kicad_pcb', 'evidence', 'model-map.json', 'models'])

    def test_a_bottom_footprint_is_checked_by_the_bottom_law(self):
        # positive control for the side law itself: a bottom footprint whose
        # pads were NOT mirrored is a different land pattern, and the same
        # model no longer reaches it
        wrong = footprint('U2', 'bottom', (25, 12), 270, pads=PADS)
        report = self.project.run([self.top, wrong])
        self.assertEqual(statuses(report, 'U1')['pads'], model_fit.PASS)
        self.assertEqual(statuses(report, 'U2')['pads'], model_fit.MISMATCH)
        self.assertEqual(report['summary']['exit_code'], 5)

    def test_a_changed_file_and_a_missing_file(self):
        self.project.assign('@U1', 'part.step', sha256='0' * 64)
        self.project.assign('@U2', 'absent.step', sha256='1' * 64)
        report = self.project.run([self.top, self.bottom])
        self.assertEqual(mismatched(report, 'U1'), ['file'])
        self.assertEqual(mismatched(report, 'U2'), ['file'])
        self.assertEqual(statuses(report, 'U2')['seat'], 'not checked: the model file is missing')
        self.assertEqual(report['summary']['exit_code'], 5)

    def test_a_file_that_is_not_a_step_model(self):
        (self.project.root / 'models' / 'junk.step').write_text('not a model')
        self.project.assign('@U1', 'junk.step')
        report = self.project.run([self.top])
        self.assertEqual(mismatched(report, 'U1'), ['file'])
        self.assertIn('cannot be read', next(iter(report['parts']))['checks']['file']['detail'])

    def test_units_errors_are_named(self):
        for scale, words in ((10, 'too large by about 10'), (25.4, 'too large by about 25.4'),
                             (1 / 25.4, 'too small by about 25.4')):
            for side, reference in ((self.top, 'U1'), (self.bottom, 'U2')):
                self.project.assign('PKG3', 'part.step', scale=[scale] * 3)
                report = self.project.run([side])
                check = report['parts'][0]['checks']['scale']
                self.assertEqual(check['status'], model_fit.MISMATCH, (scale, reference))
                self.assertEqual(check['nearest_unit_factor'], words)
                self.assertEqual(report['summary']['exit_code'], 5)

    def test_a_displaced_body_misses_its_centre_and_leaves_its_outline(self):
        # the leads stay on their pads; only the body sits 1.2 mm off
        self.project.model('offcentre.step', part_boxes(body=(-0.6, 0.2, 0.0, 0.6, 2.2, 1.0)))
        for side, reference in ((self.top, 'U1'), (self.bottom, 'U2')):
            self.project.assign('PKG3', 'offcentre.step')
            report = self.project.run([side])
            self.assertEqual(mismatched(report, reference), ['centre', 'outline'])
            centre = report['parts'][0]['checks']['centre']
            self.assertAlmostEqual(centre['offset_mm'], 0.6, places=3)
            self.assertAlmostEqual(report['parts'][0]['checks']['outline']
                                   ['body_inside_reference'], 0.525, places=3)
            self.assertEqual(centre['tolerance_mm'], 0.5)
            # the tolerance is an input: a wider one accepts the same measurement
            report = self.project.run([side], tolerances={'centre_tolerance_mm': 1.0,
                                                           'min_outline_overlap': 0.5})
            self.assertEqual(mismatched(report, reference), [])

    def test_a_model_without_its_leads_does_not_reach_the_pads(self):
        self.project.model('bare.step', part_boxes(leads=False))
        self.project.assign('PKG3', 'bare.step')
        report = self.project.run([self.top, self.bottom])
        for reference in ('U1', 'U2'):
            self.assertEqual(mismatched(report, reference), ['pads'])
            self.assertEqual(report['parts'][0]['checks']['pads']['reached'], 0)

    def test_a_model_turned_into_the_board_is_on_the_wrong_side(self):
        self.project.assign('PKG3', 'part.step', rotate=[180, 0, 0])
        report = self.project.run([self.top, self.bottom])
        for reference in ('U1', 'U2'):
            self.assertIn('side', mismatched(report, reference))
            self.assertIn('seat', mismatched(report, reference))

    def test_sunk_floating_and_a_recorded_standoff(self):
        for side, reference in ((self.top, 'U1'), (self.bottom, 'U2')):
            self.project.assign('PKG3', 'part.step', offset=[0, 0, -0.3])
            report = self.project.run([side])
            self.assertEqual(mismatched(report, reference), ['seat'])
            seat = report['parts'][0]['checks']['seat']
            self.assertIn('sunk 0.3000 mm', seat['detail'])
            self.assertIn('below_surface_plan_bounds_mm', seat)
            self.project.assign('PKG3', 'part.step', offset=[0, 0, 0.3])
            report = self.project.run([side])
            self.assertEqual(mismatched(report, reference), ['seat'])
            self.assertIn('floating 0.3000 mm', report['parts'][0]['checks']['seat']['detail'])
            # a standoff recorded for the assignment allows exactly that much
            self.project.assign('PKG3', 'part.step', offset=[0, 0, 0.3], standoff_mm=0.3)
            self.assertEqual(mismatched(self.project.run([side]), reference), [])
            self.project.assign('PKG3', 'part.step', offset=[0, 0, 0.4], standoff_mm=0.3)
            self.assertEqual(mismatched(self.project.run([side]), reference), ['seat'])

    def test_height_is_reported_and_judged_per_side(self):
        report = self.project.run([self.top, self.bottom],
                                  height_limits={'top': 0.9, 'bottom': None})
        self.assertEqual(mismatched(report, 'U1'), ['height'])
        self.assertEqual(statuses(report, 'U2')['height'],
                         'not checked: no height limit supplied for the bottom side')
        heights = [p['checks']['height']['height_above_surface_mm'] for p in report['parts']]
        self.assertEqual(heights, [1.0, 1.0])
        self.assertEqual(report['summary']['exit_code'], 5)
        report = self.project.run([self.bottom], height_limits={'bottom': 0.9})
        self.assertEqual(mismatched(report, 'U2'), ['height'])

    def test_a_quarter_turn_is_found_on_an_asymmetric_part(self):
        for side, reference in ((self.top, 'U1'), (self.bottom, 'U2')):
            self.project.assign('PKG3', 'part.step', rotate=[0, 0, 90])
            report = self.project.run([side])
            check = report['parts'][0]['checks']['orientation']
            self.assertEqual(check['status'], model_fit.MISMATCH, reference)
            self.assertRegex(check['detail'], r'reaches more pads turned by (90|270) degrees')
            self.assertIn('pads', mismatched(report, reference))

    def test_a_symmetric_part_has_no_orientation_feature(self):
        pads = [('1', -1.5, 0), ('2', 1.5, 0)]
        self.project.model('chip.step', part_boxes(pads=pads))
        self.project.assign('CHIP', 'chip.step')
        for side in ('top', 'bottom'):
            report = self.project.run([footprint('R1', side, (10, 10), 0, pads=pads,
                                                 family='CHIP')])
            self.assertEqual(statuses(report, 'R1')['orientation'],
                             'not checked: no orientation feature: the contact pattern fits '
                             'equally turned by 180 degrees')
            self.assertEqual(report['parts'][0]['checks']['orientation']
                             ['pads_reached_by_turn_deg'], {'0': 2, '90': 0, '180': 2, '270': 0})
            self.assertEqual(mismatched(report, 'R1'), [])
            self.assertEqual(report['summary']['exit_code'], 6)

    def test_the_fab_body_is_the_reference_when_there_is_no_courtyard(self):
        fab = footprint('U1', 'top', (10, 10), 90, outline_layer='Fab')
        report = self.project.run([fab])
        self.assertEqual(report['parts'][0]['checks']['outline']['reference'],
                         'Fab body graphics (F.Fab)')
        self.assertEqual(mismatched(report, 'U1'), [])
        bare = footprint('U1', 'top', (10, 10), 90, outline=None)
        report = self.project.run([bare])
        self.assertTrue(statuses(report, 'U1')['outline'].startswith('not checked: footprint has no'))
        self.assertTrue(statuses(report, 'U1')['centre'].startswith('not checked'))
        self.assertEqual(report['summary']['exit_code'], 6)

    def test_leads_through_holes_are_not_a_sunk_body(self):
        pads = [('1', -1.5, 0.8), ('2', -1.5, -0.2), ('3', 1.5, -0.8)]
        pins = [(x - 0.2, -y - 0.2, -2.0, x + 0.2, -y + 0.2, 0.2) for _, x, y in pads]
        self.project.model('tht.step', part_boxes() + pins)
        self.project.assign('THT3', 'tht.step')
        holed = footprint('J1', 'top', (10, 10), 0, pads=pads, family='THT3',
                          kind='thru_hole', drill=0.6)
        report = self.project.run([holed])
        seat = report['parts'][0]['checks']['seat']
        self.assertEqual((seat['status'], seat['seat_mm'], seat['lowest_point_mm']),
                         (model_fit.PASS, 0.0, -2.0))
        self.assertAlmostEqual(seat['beyond_far_face_mm'], 0.4)
        # the same model on a footprint WITHOUT holes is sunk
        report = self.project.run([footprint('J1', 'top', (10, 10), 0, pads=pads, family='THT3')])
        self.assertEqual(mismatched(report, 'J1'), ['seat'])
        # leads far out of the far face
        report = self.project.run([holed], tolerances={'max_lead_protrusion_mm': 0.2})
        self.assertEqual(mismatched(report, 'J1'), ['seat'])

    def test_thickness_is_compared_and_moves_only_the_bottom_parts(self):
        report = self.project.run([self.top, self.bottom],
                                  stated_thickness={'owner': 1.0, 'assembly': 1.037})
        check = report['board_checks']['thickness']
        self.assertEqual(check['status'], model_fit.MISMATCH)
        self.assertEqual([(s['label'], s['board_minus_stated_mm']) for s in check['stated']],
                         [('owner', 0.6), ('assembly', 0.563)])
        self.assertEqual(mismatched(report, 'U1') + mismatched(report, 'U2'), [])
        self.assertEqual(report['summary']['exit_code'], 5)
        self.assertEqual(report['summary']['mismatches'],
                         [{'reference': '(board)', 'check': 'thickness'}])

    def test_coverage_names_every_part_without_a_model(self):
        extra = footprint('H1', 'bottom', (30, 20), family='HOLE', pads=[])
        report = self.project.run([self.top, self.bottom, extra])
        self.assertEqual(report['summary']['exit_code'], 6)
        self.assertEqual(report['summary']['not_checked'],
                         [{'reference': 'H1', 'check': 'model', 'reason': 'no model is assigned'}])
        self.project.missing = ['H1']
        report = self.project.run([self.top, self.bottom, extra])
        self.assertEqual(report['summary']['exit_code'], 0)
        self.assertEqual(report['board_checks']['coverage']['declared_without_model'], ['H1'])
        self.project.missing = ['U1']
        report = self.project.run([self.top, self.bottom])
        self.assertEqual(report['board_checks']['coverage']['status'], model_fit.MISMATCH)

    def test_the_boards_own_model_entry_wins_and_needs_a_recorded_hash(self):
        own = footprint('U1', 'top', (10, 10), 90,
                        model=model_node('${KIPRJMOD}/models/part.step'))
        self.project.assign('@U1', 'absent.step')
        report = self.project.run([own])
        part = report['parts'][0]
        self.assertEqual(part['source'], 'board (model ...) entry')
        self.assertEqual(part['checks']['file']['status'],
                         'not checked: no sha256 is recorded for this assignment')
        self.assertEqual(report['summary']['exit_code'], 6)
        pins = self.project.root / 'pins.json'
        pins.write_text(json.dumps({'@U1': digest(self.project.root / 'models' / 'part.step')}))
        report = self.project.run([own], pins=pins)
        self.assertEqual(set(statuses(report, 'U1').values()), {model_fit.PASS})


def fake_measure(bounds=(-1.9, -1.0, 0.0, 1.9, 1.0, 1.0)):
    from shapely.geometry import box

    def measure(path, offset, rotate, scale):
        x0, y0, z0, x1, y1, z1 = bounds
        shadow = box(x0 + offset[0], y0 + offset[1], x1 + offset[0], y1 + offset[1])
        return {'bounds': (x0 + offset[0], y0 + offset[1], z0 + offset[2],
                           x1 + offset[0], y1 + offset[1], z1 + offset[2]),
                'bulk_z': (z0 + z1) / 2 + offset[2], 'solids': 1, 'body_solids': 1,
                'other_solids': 0, 'separable': False, 'body_z': None,
                'shadow_all': shadow, 'shadow_body': shadow, 'low_nodes': [],
                'body_rule': 'fake'}
    return measure


class VerdictTests(unittest.TestCase):
    """The verdict logic and the exit codes, with the geometry reader replaced."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.board = self.root / 'board.kicad_pcb'
        self.model = self.root / 'part.step'
        self.model.write_text('stand-in bytes')
        self.map = self.root / 'map.json'

    def write(self, footprints, **entry):
        write_board(self.board, footprints)
        spec = {'path': 'part.step', 'sha256': digest(self.model)}
        spec.update(entry)
        self.map.write_text(json.dumps({'schema_version': 1, 'models': {'PKG3': spec}}))

    def run_fit(self, measure=None, **options):
        options.setdefault('height_limits', {'top': 5.0, 'bottom': 5.0})
        options.setdefault('stated_thickness', {'stated': 1.6})
        return model_fit.run(self.board, root=self.root, model_map=self.map,
                             measure=measure or fake_measure(), **options)

    def test_the_board_reader_places_pads_and_outlines_on_both_sides(self):
        write_board(self.board, [footprint('U1', 'top', (10, 10), 90),
                                 footprint('U2', 'bottom', (25, 12), 0)], thickness=1.0)
        board = model_fit.read_board(self.board)
        self.assertEqual(board['thickness_mm'], 1.0)
        top, bottom = board['footprints']
        self.assertEqual((top['side'], bottom['side']), ('top', 'bottom'))
        # clockwise-positive: file 90 maps local (x, y) to (y, -x)
        pad = top['pads'][0]
        self.assertAlmostEqual(pad['x'], 10 + 0.8)
        self.assertAlmostEqual(pad['y'], 10 + 1.5)
        outline, name, closed = model_fit.reference_outline(top)
        self.assertEqual((name, closed), ('courtyard (F.CrtYd)', True))
        self.assertEqual([round(v, 3) for v in outline.bounds], [8.75, 7.85, 11.25, 12.15])
        self.assertEqual(model_fit.reference_outline(bottom)[1], 'courtyard (B.CrtYd)')
        self.assertEqual([p['y'] for p in bottom['pads']], [12 - 0.8, 12 + 0.2, 12 + 0.8])

    def test_top_takes_minus_y_and_bottom_takes_y(self):
        from shapely.geometry import box
        board = {'at': (10.0, 20.0), 'theta': 0.0}
        shape = box(1, 2, 3, 5)
        self.assertEqual(model_fit.to_board(shape, dict(board, side='top')).bounds,
                         (11.0, 15.0, 13.0, 18.0))
        self.assertEqual(model_fit.to_board(shape, dict(board, side='bottom')).bounds,
                         (11.0, 22.0, 13.0, 25.0))
        self.assertEqual(model_fit.to_board_point(1, 2, dict(board, side='top')), (11.0, 18.0))

    def test_the_placement_matrix_is_scale_then_rotation_then_offset(self):
        rows = model_fit.placement_matrix([1, 2, 3], [0, 0, 90], [2, 2, 2])
        point = [sum(rows[i][j] * v for j, v in enumerate((1, 0, 0))) + rows[i][3]
                 for i in range(3)]
        # rotate z = 90 turns clockwise seen from above: +x goes to -y
        self.assertEqual([round(v, 9) for v in point], [1.0, 0.0, 3.0])

    def test_exit_codes(self):
        self.write([footprint('U1', 'top', (10, 10), 0)])
        report = self.run_fit()
        # the stand-in is a featureless box: every pad is reached in a half turn too
        self.assertEqual(report['summary']['exit_code'], 6)
        self.assertEqual([r['check'] for r in report['summary']['not_checked']], ['orientation'])
        report = self.run_fit(fake_measure((-19, -10, 0, 19, 10, 1)))
        self.assertEqual(report['summary']['exit_code'], 5)
        self.assertEqual(report['parts'][0]['checks']['scale']['nearest_unit_factor'],
                         'too large by about 10')

    def test_missing_bindings_are_not_verified_and_changed_bindings_are_a_failure(self):
        self.write([footprint('U1', 'top', (10, 10), 0)])

        def absent(*args):
            raise ocp.Missing('not installed')
        report = self.run_fit(absent)
        self.assertEqual(report['summary']['exit_code'], 6)
        self.assertEqual(report['parts'][0]['checks']['file']['status'], model_fit.PASS)
        self.assertEqual(report['parts'][0]['checks']['seat']['status'],
                         'not checked: the OCP bindings are unavailable: not installed')

        def changed(*args):
            raise ocp.Changed('a library no longer matches its RECORD')
        with self.assertRaises(ocp.Changed):
            self.run_fit(changed)

    def test_tooling_failures_exit_2(self):
        self.write([footprint('U1', 'top', (10, 10), 0)])
        quiet = contextlib.redirect_stdout(io.StringIO())
        with quiet:
            self.assertEqual(model_fit.main(['--board', str(self.root / 'absent.kicad_pcb')]), 2)
            self.assertEqual(model_fit.main(['--board', str(self.board), '--model-map',
                                             str(self.map)]), 2)       # relative paths, no root
            self.assertEqual(model_fit.main(['--board', str(self.board), '--set', 'nothing=1']), 2)
            self.assertEqual(model_fit.main(['--board', str(self.board), '--stated-thickness',
                                             'thin']), 2)
            self.map.write_text('{"schema_version": 7, "models": {}}')
            self.assertEqual(model_fit.main(['--board', str(self.board), '--root', str(self.root),
                                             '--model-map', str(self.map)]), 2)
        (self.root / 'other.kicad_pcb').write_text('(kicad_sch)')
        with self.assertRaises(model_fit.ModelFitError):
            model_fit.read_board(self.root / 'other.kicad_pcb')

    def test_two_models_on_one_footprint_are_not_judged(self):
        node = model_node('${KIPRJMOD}/part.step')
        write_board(self.board, [footprint('U1', 'top', (10, 10), 0, model=node + ' ' + node)])
        report = model_fit.run(self.board, measure=fake_measure())
        self.assertEqual(report['parts'][0]['checks']['file']['status'],
                         'not checked: 2 (model ...) entries on one footprint is not supported')
        self.assertEqual(report['summary']['exit_code'], 6)


if __name__ == '__main__':
    unittest.main()
