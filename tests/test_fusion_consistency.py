"""Fusion's schematic/board consistency, checked on what the exporters write."""
import unittest
import xml.etree.ElementTree as ET

from kicad_fusion.verify.fusion_consistency import check
from kicad_fusion.emit.fusion_board import kicad_value

SCH = """<eagle><drawing><schematic><libraries><library name="L" urn="{urn}"><devicesets>
 <deviceset name="D"><devices><device name="" package="P"><technologies><technology name="">{tech}</technology></technologies></device></devices></deviceset>
 <deviceset name="PWR"><devices><device name=""/></devices></deviceset></devicesets></library></libraries>
 <parts><part name="U1" library="L" library_urn="{urn}" deviceset="D" device="" value="{sv}"/>
        <part name="SUPPLY1" library="L" library_urn="{urn}" deviceset="PWR" device="" value="GND"/></parts></schematic></drawing></eagle>"""
BRD = """<eagle><drawing><board><elements>{elements}</elements></board></drawing></eagle>"""


def docs(sv='10k', bv='10k', urn='', tech='', element=True, attrs=''):
    el = '<element name="U1" library="L" library_urn="%s" package="P" value="%s">%s</element>' % (urn, bv, attrs) if element else ''
    return ET.fromstring(SCH.format(urn=urn, sv=sv, tech=tech)), ET.fromstring(BRD.format(elements=el))


class ConsistencyTest(unittest.TestCase):
    def test_consistent_design_has_no_findings(self):
        self.assertEqual(check(*docs()), [])

    def test_value_difference_is_reported_as_fusion_does(self):
        self.assertEqual([f['kind'] for f in check(*docs(sv='', bv='~'))], ['value'])

    def test_kicad_empty_value_marker_is_written_empty(self):
        self.assertEqual(kicad_value('~'), '')
        self.assertEqual(kicad_value('10k'), '10k')

    def test_part_missing_on_board_and_packageless_parts_ignored(self):
        self.assertEqual([f['kind'] for f in check(*docs(element=False))], ['missing_on_board'])

    def test_attributes_from_the_device_and_from_the_owners_design(self):
        self.assertEqual([f['kind'] for f in check(*docs(tech='<attribute name="MPN" value="X"/>'))], ['attribute'])
        sch, brd = docs(urn='urn:lib')
        ref = ET.fromstring(BRD.format(elements='<element name="U1" library_urn="urn:lib"><attribute name="VENDOR" value="V"/>'
                                                '<attribute name="VALUE" value="10k"/></element>'))
        self.assertEqual([f['message'] for f in check(sch, brd, ref)], ['Attribute VENDOR of part U1 not found in board'])


if __name__ == '__main__':
    unittest.main()
