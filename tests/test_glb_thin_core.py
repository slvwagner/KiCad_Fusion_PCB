"""The 3D view finds the substrate of a board thinner than 0.5 mm (a flex print)."""
import unittest

from kicad_fusion.review.glb_features import thin_core

DOC = {'materials': [
    {'pbrMetallicRoughness': {'metallicFactor': 0.0}},                    # 0 substrate-like
    {'pbrMetallicRoughness': {'metallicFactor': 1.0}},                    # 1 metal (pads)
    {'pbrMetallicRoughness': {'metallicFactor': 0.0}, 'alphaMode': 'BLEND'},  # 2 translucent mask
]}


def slab(thickness, material):
    """One triangle spanning the given height (y is up in the board scene)."""
    return [dict(points=[(0, 0, 0), (1, thickness, 0), (0, thickness, 1)], material=material)]


class ThinCore(unittest.TestCase):
    def test_the_one_thickest_opaque_non_metal_part_is_the_substrate(self):
        parts = {0: slab(0.11, 0), 1: slab(0.3, 1), 2: slab(0.4, 2), 3: slab(0.02, 0)}
        self.assertEqual(thin_core(DOC, parts), [0])

    def test_two_equally_thick_candidates_are_ambiguous(self):
        self.assertEqual(thin_core(DOC, {0: slab(0.11, 0), 1: slab(0.11, 0)}), [])

    def test_nothing_above_the_minimum_finds_nothing(self):
        self.assertEqual(thin_core(DOC, {0: slab(0.03, 0), 1: slab(0.3, 1)}), [])


if __name__ == '__main__':
    unittest.main()
