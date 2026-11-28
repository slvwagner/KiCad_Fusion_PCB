"""3D package references are linked only to footprints whose pads match the managed library."""
import unittest
import xml.etree.ElementTree as ET

from kicad_fusion.emit.fusion_models3d import apply

LIB = '''<library><packages>
  <package name="PKG"><smd name="1" x="0" y="0" dx="1" dy="0.5"/><smd name="2" x="2" y="0" dx="1" dy="0.5"/></package>
  <package name="OTHER"><smd name="1" x="0" y="0" dx="1" dy="1"/></package></packages>
  <packages3d><package3d name="PKG_3D" urn="" wip_urn="urn:example:pkg?version=2" type="model">
    <packageinstances><packageinstance name="PKG"/></packageinstances></package3d>
  <package3d name="OTHER_3D" urn="" wip_urn="urn:example:other?version=1" type="model">
    <packageinstances><packageinstance name="OTHER"/></packageinstances></package3d></packages3d></library>'''


def design(other_dx='1'):
    pkgs = ('<packages><package name="PKG"><smd name="1" x="0" y="0" dx="1" dy="0.5"/><smd name="2" x="2" y="0" dx="1" dy="0.5"/></package>'
            f'<package name="OTHER"><smd name="1" x="0" y="0" dx="{other_dx}" dy="1"/></package>'
            '<package name="LOCAL"><smd name="1" x="0" y="0" dx="1" dy="1"/></package></packages>')
    sch = ET.fromstring('<eagle><drawing><schematic><libraries><library name="L">' + pkgs +
                        '<devicesets><deviceset name="D"><devices><device name="" package="PKG"><connects/></device>'
                        '<device name="B" package="OTHER"><connects/></device></devices></deviceset></devicesets>'
                        '</library></libraries><parts><part name="U1" library="L" deviceset="D" device=""/>'
                        '<part name="U2" library="L" deviceset="D" device="B"/></parts></schematic></drawing></eagle>')
    brd = ET.fromstring('<eagle><drawing><board><libraries><library name="L">' + pkgs + '</library></libraries><elements>'
                        '<element name="U1" library="L" package="PKG"/><element name="U2" library="L" package="OTHER"/>'
                        '<element name="U3" library="L" package="LOCAL"/></elements></board></drawing></eagle>')
    return sch, brd


class Models3dTest(unittest.TestCase):
    def test_matching_footprints_are_linked_in_schematic_and_board(self):
        sch, brd = design()
        report = apply(sch, brd, ET.fromstring(LIB))
        self.assertEqual(report['linked_packages'], {'OTHER': 'urn:example:other?version=1', 'PKG': 'urn:example:pkg?version=2'})
        self.assertEqual(report['packages_without_managed_3d'], ['LOCAL'])
        dev = sch.find(".//device[@package='PKG']/package3dinstances/package3dinstance")
        self.assertEqual(dev.get('package3d_urn'), 'urn:example:pkg?version=2')
        self.assertEqual(brd.find(".//element[@name='U1']").get('package3d_urn'), 'urn:example:pkg?version=2')
        self.assertIsNone(brd.find(".//element[@name='U3']").get('package3d_urn'))
        # the schematic part names the same 3D package as its board element
        self.assertEqual(sch.find(".//part[@name='U1']").get('package3d_urn'), brd.find(".//element[@name='U1']").get('package3d_urn'))
        self.assertEqual(len(brd.findall('.//library/packages3d/package3d')), 2)

    def test_a_footprint_with_different_pads_is_never_linked(self):
        sch, brd = design(other_dx='1.2')
        report = apply(sch, brd, ET.fromstring(LIB))
        self.assertEqual(report['packages_with_different_pads'], ['OTHER'])
        self.assertIsNone(brd.find(".//element[@name='U2']").get('package3d_urn'))
        self.assertIsNone(sch.find(".//device[@package='OTHER']/package3dinstances"))
        self.assertIsNone(sch.find(".//part[@name='U2']").get('package3d_urn'))


    def test_the_same_package_name_in_another_library_is_not_linked(self):
        sch, brd = design()
        other = ('<library name="M"><packages><package name="PKG"><smd name="1" x="0" y="0" dx="3" dy="3"/></package>'
                 '</packages></library>')
        brd.find('drawing/board/libraries').append(ET.fromstring(other))
        brd.find('drawing/board/elements').append(ET.fromstring('<element name="U9" library="M" package="PKG"/>'))
        report = apply(sch, brd, ET.fromstring(LIB))
        self.assertEqual(brd.find(".//element[@name='U1']").get('package3d_urn'), 'urn:example:pkg?version=2')
        self.assertIsNone(brd.find(".//element[@name='U9']").get('package3d_urn'))
        self.assertIn('PKG', report['packages_with_different_pads'])
        self.assertNotIn('U9', report['linked_elements'])


if __name__ == '__main__':
    unittest.main()
