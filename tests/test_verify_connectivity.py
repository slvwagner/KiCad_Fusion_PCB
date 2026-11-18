"""The audit trio, over synthetic boards (the port's tests, task 2.3).

Each fixture is a literal `.kicad_pcb` s-expression the real reader parses;
every detector's finding class is driven through a known good case AND its
finding case (an instrument that can never say yes is a bug — the
verification-evidence-discipline law). Nets are name-valued like this
repo's boards.
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.verify import pad_anchors, endpoints, connection_findings
from kicad_fusion.verify.copper import copper, WIRE, VIA, PAD, FILL
from kicad_fusion.ir import sexpr


def board(*elements):
    return ('(kicad_pcb (version 20240108) (generator test)\n' + '\n'.join(elements) + ')\n')


def pad(x, y, *, size=1.0, net='GND', layer='F.Cu', ref='R1', name='1',
        shape='rect', frot=0.0, offset=(0, 0)):
    rot_txt = (' ' + str(frot)) if frot else ''
    return (f'(footprint "T:P" (layer "{layer}") (at {x} {y}{rot_txt})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" smd {shape} (at {offset[0]} {offset[1]}) (size {size} {size})'
            f' (layer "{layer}") (net "{net}")))\n')


def segment(x1, y1, x2, y2, *, net='GND', layer='F.Cu', width=0.2):
    return (f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {width})'
            f' (layer "{layer}") (net "{net}"))\n')


def via(x, y, *, net='GND', size=0.6, drill=0.3):
    return (f'(via (at {x} {y}) (size {size}) (drill {drill})'
            f' (layers "F.Cu" "B.Cu") (net "{net}"))\n')


def zone_fill(net, layer, pts, holes=()):
    holes_text = ''
    for ring in holes:
        holes_text += ('(holes (hole (pts %s)))'
                       % ' '.join('(xy %s %s)' % pt for pt in ring))
    return (f'(zone (net 0) (net_name "{net}") (layer "{layer}")\n'
            f' (filled_polygon (layer "{layer}") '
            f'(pts {" ".join(f"(xy {pt[0]} {pt[1]})" for pt in pts)}){holes_text}))\n')


def parse(text):
    return copper(sexpr.parse(text))


class CopperReaderTests(unittest.TestCase):
    def test_name_valued_nets(self):
        objs = parse(board(segment(0, 0, 5, 0), pad(10, 10)))
        self.assertEqual({o['net'] for o in objs}, {'GND'})

    def test_via_is_projected_once_per_layer(self):
        objs = parse(board(via(3, 4)))
        vias = [o for o in objs if o['kind'] == VIA]
        self.assertEqual(sorted(v['layer'] for v in vias), ['B.Cu', 'F.Cu'])
        self.assertEqual(vias[0]['layers'], ['F.Cu', 'B.Cu'])
        self.assertEqual(vias[0]['size'], 0.6)

    def test_pad_transform_composes_footprint_rotation(self):
        # KiCad's y-down frame, measured against the engine's own pad positions
        # (worker op "pads", all 2,075 pads of a six-layer board with 90/270
        # degree parts): x' = fx + ox*cos + oy*sin ; y' = fy - ox*sin + oy*cos.
        # The earlier y-up law was read off a 2D view that was itself drawn
        # upside down at the time, which hid the sign (docs/findings.md).
        objs = parse(board(pad(10, 10, frot=90, offset=(2, 0))))
        pads = [o for o in objs if o['kind'] == PAD]
        self.assertEqual(len(pads), 1)
        self.assertAlmostEqual(pads[0]['x'], 10.0)
        self.assertAlmostEqual(pads[0]['y'], 8.0)
        # the pad's own angle in the file is absolute (it already includes
        # the footprint's rotation); this pad carries none
        self.assertEqual(pads[0]['degrees'], 0.0)
        self.assertEqual(pads[0]['reference'], 'R1')

    def test_curved_tracks_are_refused_not_dropped(self):
        text = board(segment(0, 0, 5, 0),
                     '(arc (start 8 8) (mid 9 9) (end 10 8) (width 0.2)'
                     ' (layer "F.Cu") (net "GND"))')
        with self.assertRaises(ValueError) as caught:
            parse(text)
        self.assertIn('curved track segment', str(caught.exception))

    def test_zone_fill_read_with_hole(self):
        zone = zone_fill('GND', 'F.Cu', [(0, 0), (20, 0), (20, 20), (0, 20)],
                         holes=[[(4, 4), (6, 4), (6, 6), (4, 6)]])
        objs = parse(board(zone))
        fills = [o for o in objs if o['kind'] == FILL]
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]['net'], 'GND')
        self.assertEqual(len(fills[0]['points']), 4)
        self.assertEqual(len(fills[0]['holes'][0]), 4)


class PadAnchorTests(unittest.TestCase):
    def test_centre_endpoint(self):
        objs = parse(board(pad(10, 10), segment(10, 10, 13, 10)))
        report = pad_anchors.audit(objs)
        row = {r['anchor']: r for r in report['anchors']}['R1.1']
        self.assertEqual(row['status'], 'centre_endpoint')
        self.assertEqual(report['pads_without_centre_endpoint'], [])

    def test_through_track_without_endpoint(self):
        # THE source law: a through-fed pad still lacks its centre ENDPOINT —
        # it is a finish-review candidate, listed, not silently passed.
        objs = parse(board(pad(10, 10), segment(6, 10, 14, 10)))
        report = pad_anchors.audit(objs)
        row = {r['anchor']: r for r in report['anchors']}['R1.1']
        self.assertEqual(row['status'], 'centre_on_trace_without_endpoint')
        self.assertEqual([r['status'] for r in report['pads_without_centre_endpoint']],
                         ['centre_on_trace_without_endpoint'])

    def test_edge_touch_without_centre_is_the_finding(self):
        objs = parse(board(pad(10, 10), segment(6, 10.55, 14, 10.55)))
        report = pad_anchors.audit(objs)
        row = {r['anchor']: r for r in report['anchors']}['R1.1']
        self.assertEqual(row['status'], 'copper_contact_without_centre_endpoint')
        self.assertEqual([r['anchor'] for r in report['pads_without_centre_endpoint']],
                         ['R1.1'])

    def test_no_contact_is_observed_not_claimed(self):
        objs = parse(board(pad(10, 10)))
        report = pad_anchors.audit(objs)
        row = {r['anchor']: r for r in report['anchors']}['R1.1']
        self.assertEqual(row['status'], 'no_explicit_track_contact')
        self.assertEqual(report['pads_without_centre_endpoint'],
                         [], 'a fill-fed or unconnected pad is not this audit finding')

    def test_via_anchor_charged_from_either_layer(self):
        objs = parse(board(via(5, 5), segment(5, 5, 9, 5)))
        report = pad_anchors.audit(objs)
        vias = [r for r in report['anchors'] if r['kind'] == 'via']
        self.assertEqual(len(vias), 2)
        self.assertEqual({r['status'] for r in vias},
                         {'centre_endpoint', 'no_explicit_track_contact'})


class EndpointTests(unittest.TestCase):
    def test_off_centre_pad_end_is_a_finding(self):
        objs = parse(board(pad(10, 10), segment(20, 10, 10.35, 10)))
        report = endpoints.audit(objs)
        self.assertEqual(report['finding_counts'], {'off_centre_pad': 1})
        self.assertAlmostEqual(report['findings'][0]['offset_mm'], 0.35, places=6)
        self.assertEqual(report['findings'][0]['target'], 'R1.1')

    def test_exact_pad_centre_is_not_a_finding(self):
        objs = parse(board(pad(10, 10), segment(20, 10, 10, 10)))
        report = endpoints.audit(objs)
        self.assertEqual(report['findings'], [])
        # both terminal ends were classified; the free one is the plane-connection count
        self.assertEqual(report['terminal_ends_checked'], 2)
        self.assertEqual(report['ends_without_explicit_anchor'], 1)

    def test_exact_t_junction_passes(self):
        objs = parse(board(segment(0, 0, 20, 0), segment(10, 8, 10, 0)))
        report = endpoints.audit(objs)
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['terminal_ends_checked'], 4)

    def test_track_edge_overlap_is_a_finding(self):
        objs = parse(board(segment(0, 0, 20, 0), segment(10, 0.12, 10, 8)))
        report = endpoints.audit(objs)
        self.assertEqual(report['finding_counts'], {'track_edge_overlap': 1})
        self.assertEqual(report['findings'][0]['net'], 'GND')

    def test_sole_free_end_is_counted_not_claimed_open(self):
        objs = parse(board(pad(0, 0), segment(30, 30, 40, 40)))
        report = endpoints.audit(objs)
        self.assertEqual(report['ends_without_explicit_anchor'], 2)
        self.assertEqual(report['findings'], [])


class ConnectionFindingTests(unittest.TestCase):
    def test_missed_pad_hypothesis(self):
        # the loose end sits 0.1 mm from the pad OUTLINE (inside NEAR_PAD)
        objs = parse(board(pad(10, 10), segment(0, 0, 9.6, 10)))
        report = connection_findings.analyze(objs)
        # their law: the loose end reviews as missed_pad AND, separately, the
        # pad's own classification reports off-centre contact; the other end
        # of the segment is free (a stub). The same pad may appear in both.
        self.assertEqual(report['counts'],
                         {'missed_pad': 1, 'wire_stub': 1, 'pad_anchor': 1})
        finding = next(f for f in report['findings'] if f['kind'] == 'missed_pad')
        self.assertEqual(finding['references'], ['R1'])
        self.assertFalse(finding['connection']['auto_delete_allowed'])
        self.assertTrue(finding['bounds'])

    def test_free_end_stub(self):
        objs = parse(board(segment(0, 0, 40, 40)))
        report = connection_findings.analyze(objs)
        # a lone segment has two terminal ends: both are stubs
        self.assertEqual(report['counts'], {'wire_stub': 2})
        self.assertAlmostEqual(report['findings'][0]['connection']['segment_length_mm'],
                               40 * 2 ** 0.5, places=6)

    def test_junction_contact_without_shared_vertex(self):
        # the long track's ends sit ON pads (anchored); only the touching
        # cross-track reviews as the junction
        objs = parse(board(pad(0, 0, ref='A'), pad(20, 0, ref='B'),
                          segment(0, 0, 20, 0), segment(10, 0.09, 10, -8)))
        report = connection_findings.analyze(objs)
        # the touching end reviews as the junction; the other end is a free stub
        self.assertEqual(report['counts'],
                         {'junction_contact': 1, 'wire_stub': 1})

    def test_endpoint_on_fill_is_suppressed(self):
        zone = zone_fill('GND', 'F.Cu', [(0, 0), (30, 0), (30, 30), (0, 30)])
        # BOTH ends inside the fill: nothing can be a stub
        objs = parse(board(zone, segment(5, 5, 10, 10)))
        report = connection_findings.analyze(objs)
        self.assertEqual(report['counts'], {})
        # BOTH ends sit inside the fill: two honest suppressions, no findings
        self.assertEqual(report['suppressed'].get('endpoint_on_saved_fill'), 2)

    def test_off_centre_pad_contact_is_the_pad_anchor_finding(self):
        objs = parse(board(pad(10, 10), segment(0, 10.55, 20, 10.55)))
        report = connection_findings.analyze(objs)
        self.assertTrue(report['counts'].get('pad_anchor'))
        rows = [r for r in report['pad_attachments'] if r['pad'] == '1']
        self.assertEqual(rows[0]['status'], 'off_centre_contact')

    def test_pad_centred_by_an_endpoint_holds_without_finding(self):
        # their classify_pad is ENDPOINT-based: a track ENDING at the pad
        # centre reads 'centred' with no finding. (A pad merely passed
        # THROUGH is off-centre contact — advisory pad_anchor, by their law.)
        objs = parse(board(pad(10, 10), segment(0, 10, 10, 10)))
        report = connection_findings.analyze(objs)
        self.assertNotIn('pad_anchor', report['counts'])
        centred = [r for r in report['pad_attachments'] if r['status'] == 'centred']
        self.assertEqual([r['pad'] for r in centred], ['1'])
        self.assertEqual(report['counts'], {'wire_stub': 1})  # the free end

    def test_through_fed_pad_is_an_advisory_pad_anchor_finding(self):
        objs = parse(board(pad(10, 10), segment(0, 10, 20, 10)))
        report = connection_findings.analyze(objs)
        self.assertEqual(report['counts'].get('pad_anchor'), 1)
        self.assertEqual(report['pad_attachments'][0]['status'], 'off_centre_contact')


class CliExitLawTests(unittest.TestCase):
    def run_cli(self, module_cli, text, token):
        path = self.tmp / (token + '.kicad_pcb')
        path.write_text(text, encoding='utf-8')
        with mock.patch.object(sys, 'argv', ['audit', str(path)]),                 contextlib.redirect_stdout(io.StringIO()):
            return module_cli()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='verify-cli-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pad_anchors_exit(self):
        dirty = self.run_cli(pad_anchors._cli,
                             board(pad(10, 10), segment(0, 10.55, 20, 10.55)), 'a')
        self.assertEqual(dirty, 5)
        clean = self.run_cli(pad_anchors._cli,
                             board(pad(10, 10), segment(10, 10, 13, 10)), 'b')
        self.assertEqual(clean, 0)


if __name__ == '__main__':
    unittest.main()