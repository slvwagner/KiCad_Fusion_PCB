"""Tests for per-ball exterior access.

The construction is validated against cases its answer is known for,
because a gate that reports a plausible number is not evidence until its own
construction has been checked against a case it must win: a ball joined by a
T-junction the endpoint-only model misses, a pour whose *outline* leaves the
package, and a stub that never does.
"""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute.access import access_map

try:  # ``python -m unittest tests.test_access``
    from tests.test_maze import _board  # the invented mini-board builder
except ImportError:  # ``python -m unittest discover -s tests``
    from test_maze import _board


class AccessTest(unittest.TestCase):

    def _map(self, **kw):
        return access_map(_board(**kw))

    def test_a_track_to_an_outside_via_is_access(self):
        pads = [('1', -1, 0, 1, 1, 'LED_RED', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))],
            tracks=[{'a': (11, 12), 'b': (25, 4), 'width': 0.25,
                     'layer': 'F.Cu', 'net': 'LED_RED'}],
            vias=[{'x': 25, 'y': 4, 'diameter': 0.8, 'drill': 0.4,
                   'net': 'LED_RED'}])
        self.assertEqual(results['U9']['U9.1'].state, 'access')
        self.assertEqual(results['U9']['U9.1'].witness, (25, 4))

    def test_a_t_junction_joins_what_endpoints_do_not(self):
        # pad 2 reaches the outside only where its track crosses pad 1's,
        # mid-segment -- an endpoint-only join calls this trapped
        pads = [('1', -1, 0, 1, 1, 'LED_RED', 'rect', 0, 0),
                ('2', 1, 0, 1, 1, 'LED_RED', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))],
            tracks=[
                {'a': (11, 12), 'b': (30, 12), 'width': 0.25,
                 'layer': 'F.Cu', 'net': 'LED_RED'},
                {'a': (13, 12), 'b': (15, 12), 'width': 0.25,
                 'layer': 'F.Cu', 'net': 'LED_RED'},
            ])
        self.assertEqual(results['U9']['U9.2'].state, 'access')

    def test_a_stub_inside_the_package_is_trapped(self):
        pads = [('3', 0, 0, 1, 1, 'TEMP_ALERT', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))],
            tracks=[{'a': (12, 12), 'b': (13.5, 13.5), 'width': 0.25,
                     'layer': 'F.Cu', 'net': 'TEMP_ALERT'}])
        self.assertEqual(results['U9']['U9.3'].state, 'trapped')
        self.assertIsNone(results['U9']['U9.3'].witness)

    def test_a_bare_pad_is_single(self):
        pads = [('4', 0, 0, 1, 1, 'VUSB', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))])
        self.assertEqual(results['U9']['U9.4'].state, 'single')

    def test_a_pour_counts_at_its_outline_never_as_a_blob(self):
        # the fill touches the pad and its outline leaves the package: access
        pads = [('5', 0, 0, 1, 1, 'XTAL_IN', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))],
            zones=[{'net': 'XTAL_IN', 'layer': 'F.Cu',
                    'points': [(11, 11), (12, 11), (30, 20), (30, 22),
                               (11, 13)]}])
        self.assertEqual(results['U9']['U9.5'].state, 'access')
        self.assertIn(results['U9']['U9.5'].witness,
                      [(30, 20), (30, 22)])

    def test_a_pour_wholly_inside_the_package_proves_nothing(self):
        pads = [('5', 0, 0, 1, 1, 'XTAL_IN', 'rect', 0, 0)]
        results = self._map(
            footprints=[
                ('U9', 12, 12, pads, 0.0, (-2.5, -2.5, 2.5, 2.5))],
            zones=[{'net': 'XTAL_IN', 'layer': 'F.Cu',
                    'points': [(11, 11), (13, 11), (13, 13), (11, 13)]}])
        self.assertEqual(results['U9']['U9.5'].state, 'trapped')


if __name__ == '__main__':
    unittest.main()
