"""The remap must restore the native form, and refuse anything it cannot trust.

This transform rewrites a board's layer references and lifts its declarations from a
reference document. Both halves are load-bearing: references alone leave a document
that still fails the import, and declarations alone put the native stack over the wrong
geometry. Neither failure raises on its own, so the assertions here are about the
finished document's declared stack rather than about the edits that produced it.
"""

import unittest

from kicad_fusion.emit.native_layers import (
    SIGNATURE, NativeLayerError, signature, to_native)

ANALYSIS = """<eagle><drawing><board>
  <settings><setting alwaysvectorfont="no" /><setting verticaltext="up" /></settings>
  <layers>
    <layer number="1" name="Top" fill="1" visible="yes" active="yes" color="7" />
    <layer number="2" name="GND" fill="1" visible="yes" active="yes" color="7" />
    <layer number="3" name="Power" fill="1" visible="yes" active="yes" color="7" />
    <layer number="14" name="Route14" fill="1" visible="no" active="no" color="7" />
    <layer number="15" name="Route15" fill="1" visible="no" active="no" color="7" />
    <layer number="16" name="Bottom" fill="1" visible="yes" active="yes" color="7" />
  </layers>
  <designrules name="normalised"><rules /></designrules>
  <signals>
    <signal name="A"><wire x1="0" y1="0" x2="1" y2="0" width="0.15" layer="16" /></signal>
    <signal name="B"><via x="1" y="1" extent="1-16" drill="0.2" diameter="0.4" /></signal>
    <signal name="C"><wire x1="0" y1="0" x2="1" y2="1" width="0.15" layer="15" /></signal>
  </signals>
  <plain><wire x1="0" y1="0" x2="2" y2="0" width="0.1" layer="14" /></plain>
</board></drawing></eagle>"""

NATIVE = """<eagle><drawing><board>
  <settings><setting alwaysvectorfont="no" /><setting extendedlayers="yes" /></settings>
  <layers>
    <layer number="1" name="Top" />
    <layer number="2" name="GND" />
    <layer number="3" name="Power" />
    <layer number="302" name="Signal 1" />
    <layer number="303" name="Signal 2" />
    <layer number="304" name="Bottom" />
  </layers>
  <designrules name="native" version="V2_ExtendedLayers">
    <layerstackup name="6 Layer Stack" type="Standard Stackup" version="V2" />
  </designrules>
</board></drawing></eagle>"""


class ToNativeTest(unittest.TestCase):
    def setUp(self):
        self.out = to_native(ANALYSIS, NATIVE)

    def test_every_reference_is_renamed(self):
        for old in ('14', '15', '16'):
            self.assertNotIn(f'layer="{old}"', self.out,
                             f'layer {old} survived the remap')
        for new in ('302', '303', '304'):
            self.assertIn(f'layer="{new}"', self.out)

    def test_via_extents_widen_to_the_native_range(self):
        self.assertIn('extent="1-64"', self.out)
        self.assertNotIn('extent="1-16"', self.out)

    def test_the_declaration_is_restored(self):
        self.assertIn('<setting extendedlayers="yes"', self.out)
        self.assertIn('V2_ExtendedLayers', self.out)
        self.assertIn('<layerstackup', self.out)
        self.assertNotIn('name="normalised"', self.out,
                         'the analysis design rules were not replaced')

    def test_the_declared_stack_is_the_native_one(self):
        self.assertEqual(signature(self.out), SIGNATURE)

    def test_geometry_and_net_names_survive(self):
        self.assertIn('name="A"', self.out)
        self.assertIn('name="B"', self.out)
        self.assertIn('drill="0.2"', self.out)
        self.assertIn('width="0.15"', self.out)

    def test_a_non_native_reference_is_refused(self):
        with self.assertRaises(NativeLayerError):
            to_native(ANALYSIS, ANALYSIS)

    def test_a_reference_with_the_wrong_stack_is_refused(self):
        wrong = NATIVE.replace('name="Signal 1"', 'name="Route14"')
        with self.assertRaises(NativeLayerError):
            to_native(ANALYSIS, wrong)

    def test_a_reference_without_a_stackup_is_refused(self):
        wrong = NATIVE.replace('<layerstackup name="6 Layer Stack" type="Standard Stackup" '
                               'version="V2" />', '')
        with self.assertRaises(NativeLayerError):
            to_native(ANALYSIS, wrong)

    def test_accepts_bytes_as_well_as_text(self):
        out = to_native(ANALYSIS.encode(), NATIVE.encode())
        self.assertEqual(signature(out), SIGNATURE)


if __name__ == '__main__':
    unittest.main()
