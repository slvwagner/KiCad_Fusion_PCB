"""Tests for the footprint index.

Small module, small surface -- but it carries the pin-subset assertion's input, and
that assertion is the one that catches an unsolderable part which DRC cannot see.
So the details that matter are the ones that decide *which terminals exist*: an
empty pad number is an aperture rather than a terminal, and stacked pads repeat a
number without being a second terminal.
"""
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.libs.footprint_index import FootprintIndex, FootprintIndexError

RESISTOR = '''(footprint "R_0805_2012Metric"
\t(version 20240108)
\t(generator "pcbnew")
\t(generator_version "8.0")
\t(layer "F.Cu")
\t(descr "Resistor SMD 0805 (2012 Metric)")
\t(pad "1" smd roundrect
\t\t(at -0.9125 0)
\t\t(size 1.025 1.4)
\t\t(layers "F.Cu" "F.Paste" "F.Mask")
\t\t(roundrect_rratio 0.243902)
\t)
\t(pad "2" smd roundrect
\t\t(at 0.9125 0)
\t\t(size 1.025 1.4)
\t\t(layers "F.Cu" "F.Paste" "F.Mask")
\t\t(roundrect_rratio 0.243902)
\t)
\t(model "R_0805_2012Metric.wrl"
\t\t(offset (xyz 0 0 0))
\t)
)
'''

MASKED = '''(footprint "WithApertures"
\t(version 20240108)
\t(layer "F.Cu")
\t(pad "1" thru_hole circle
\t\t(at 0 0)
\t\t(size 1.7 1.7)
\t\t(layers "*.Cu" "*.Mask")
\t)
\t(pad "" smd circle
\t\t(at 0 0)
\t\t(size 0.5 0.5)
\t\t(layers "F.Paste")
\t)
\t(pad "1" smd circle
\t\t(at 2.54 0)
\t\t(size 0.5 0.5)
\t\t(layers "F.Cu")
\t)
)
'''


class IndexCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def library(self, nickname, **footprints):
        directory = self.root / f'{nickname}.pretty'
        directory.mkdir(exist_ok=True)
        for name, text in footprints.items():
            (directory / f'{name}.kicad_mod').write_text(text, encoding='utf-8')
        return directory

    def index(self, *directories):
        return FootprintIndex(directories=list(directories))


class PadTest(IndexCase):

    def test_a_footprint_reports_its_pads(self):
        index = self.index(self.library('Resistor_SMD', R_0805_2012Metric=RESISTOR))
        self.assertEqual(index.pads('Resistor_SMD:R_0805_2012Metric'), ('1', '2'))

    def test_an_empty_pad_number_is_an_aperture_not_a_terminal(self):
        index = self.index(self.library('Odd', WithApertures=MASKED))
        self.assertEqual(index.pads('Odd:WithApertures'), ('1',))

    def test_a_repeated_pad_number_is_one_terminal(self):
        # Stacked pads are a real construction; the question here is which
        # terminals exist, not how many lands carry them.
        index = self.index(self.library('Odd', WithApertures=MASKED))
        self.assertEqual(index.pads('Odd:WithApertures').count('1'), 1)

    def test_the_definition_carries_its_lib_id(self):
        index = self.index(self.library('Resistor_SMD', R_0805_2012Metric=RESISTOR))
        definition = index.get('Resistor_SMD:R_0805_2012Metric')
        self.assertEqual(definition.lib_id, 'Resistor_SMD:R_0805_2012Metric')
        self.assertEqual(definition.library, 'Resistor_SMD')
        self.assertEqual(definition.name, 'R_0805_2012Metric')


class LookupTest(IndexCase):

    def test_an_unknown_library_or_footprint_is_absent_not_an_error(self):
        index = self.index(self.library('Resistor_SMD', R_0805_2012Metric=RESISTOR))
        self.assertTrue(index.has('Resistor_SMD:R_0805_2012Metric'))
        self.assertFalse(index.has('Resistor_SMD:NotThere'))
        self.assertFalse(index.has('Nowhere:R_0805_2012Metric'))
        self.assertIsNone(index.get('Nowhere:R_0805_2012Metric'))
        self.assertEqual(index.pads('Nowhere:R_0805_2012Metric'), ())

    def test_the_nickname_is_the_pretty_directory_stem(self):
        index = self.index(self.library('Resistor_SMD', R_0805_2012Metric=RESISTOR))
        self.assertEqual(list(index.library_names()), ['Resistor_SMD'])
        self.assertEqual(index.library_count, 1)

    def test_names_lists_a_library(self):
        index = self.index(self.library('Odd', WithApertures=MASKED))
        self.assertEqual(index.names('Odd'), ['WithApertures'])
        self.assertEqual(index.names('Nowhere'), [])

    def test_a_non_footprint_file_is_refused(self):
        directory = self.library('Odd', Thing=RESISTOR)
        (directory / 'Thing.kicad_mod').write_text('(kicad_pcb (version 1))', encoding='utf-8')
        index = self.index(directory)
        with self.assertRaises(FootprintIndexError) as caught:
            index.get('Odd:Thing')
        self.assertIn('not footprint', str(caught.exception))

    def test_a_broken_library_is_not_read_until_it_is_asked_for(self):
        good = self.library('Resistor_SMD', R_0805_2012Metric=RESISTOR)
        broken = self.library('Broken', Thing=RESISTOR)
        (broken / 'Thing.kicad_mod').write_text('(footprint "Thing"', encoding='utf-8')
        index = self.index(good, broken)
        self.assertEqual(len(index.get('Resistor_SMD:R_0805_2012Metric').pads), 2)
        with self.assertRaises(FootprintIndexError):
            index.get('Broken:Thing')


if __name__ == '__main__':
    unittest.main()
