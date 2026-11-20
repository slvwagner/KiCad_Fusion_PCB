"""Return projections preserve geometry, connectivity and native cache identity."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion.ir.fusion_native import projection
from kicad_fusion.emit.fusion_intake import cache_definitions
from kicad_fusion.emit.legacy_sch import split_wire_landings
from kicad_fusion.ir.sexpr import parse, child, children
from kicad_fusion.emit.pours import read_pours, _zone
from kicad_fusion.emit.fusion_managed import substitute
from kicad_fusion.emit.fusion_intake import terminals
from kicad_fusion.emit.fusion_bindings import footprint_records


class ReturnProjectionTests(unittest.TestCase):
    def test_library_guard_checks_artwork_not_only_pad_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'design.kicad_sch';board=root.with_suffix('.kicad_pcb')
            template='''(kicad_pcb (footprint "L:P" (layer "F.Cu") (at {x} 20 0)
            (property "Reference" "R1") (fp_line (start -1 0) (end 1 0) (stroke (width {stroke})) (layer "F.Mask"))
            (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu") (net "{net}"))))'''
            board.write_text(template.format(x=10,stroke=.1,net='A'));baseline=footprint_records(root)
            board.write_text(template.format(x=12,stroke=.1,net='B'));self.assertEqual(footprint_records(root),baseline)
            board.write_text(template.format(x=12,stroke=.2,net='B'));self.assertNotEqual(footprint_records(root),baseline)

    def test_managed_variant_preserves_terminal_roles_and_is_idempotent(self):
        def lib(name,urn,span):
            return ET.fromstring(f'''<library name="{name}" urn="{urn}"><packages><package name="P"><smd name="1"/><smd name="2"/></package></packages>
            <packages3d><package3d name="M" urn="model:test"><packageinstances><packageinstance name="P"/></packageinstances></package3d></packages3d>
            <symbols><symbol name="S"><pin name="A" x="-{span}" y="0"/><pin name="B" x="{span}" y="0"/></symbol></symbols>
            <devicesets><deviceset name="R"><gates><gate name="G" symbol="S"/></gates><devices><device name="V" package="P"><connects><connect gate="G" pin="A" pad="1"/><connect gate="G" pin="B" pad="2"/></connects><package3dinstances><package3dinstance package3d_urn="model:test"/></package3dinstances><att_sets><att_set name="_"/></att_sets></device></devices></deviceset></devicesets></library>''')
        old=lib('Old','test:old',1);new=lib('Standard','test:standard',2)
        sch=ET.fromstring('''<eagle><drawing><schematic><libraries/><parts><part name="R1" library="Old" library_urn="test:old" deviceset="R" device="V" value="12k"/></parts><sheets><sheet name="Circuit"><instances><instance part="R1" gate="G" x="10" y="10"/></instances><nets><net name="A"><segment><pinref part="R1" gate="G" pin="A"/></segment></net><net name="B"><segment><pinref part="R1" gate="G" pin="B"/></segment></net></nets></sheet></sheets></schematic></drawing></eagle>''')
        board=ET.fromstring('''<eagle><drawing><board><libraries/><elements><element name="R1" library="Old" library_urn="test:old" package="P" x="3" y="4" rot="R90" value="12k"/></elements><signals/></board></drawing></eagle>''')
        import copy
        sch.find('.//libraries').append(copy.deepcopy(old));board.find('.//libraries').append(copy.deepcopy(old))
        docs=dict(sch=sch,brd=board);selection=[dict(reference='R1',library='Standard',deviceset='R',device='V')]
        result,changes=substitute(docs,selection,{'Standard':new})
        self.assertEqual(terminals(docs),terminals(result));self.assertEqual(len(changes[0]['schematic_extensions']),2)
        self.assertEqual(result['sch'].find('.//part').get('technology'),'_')
        self.assertEqual(result['brd'].find('.//element').get('rot'),'R90')
        again,changes=substitute(result,selection,{'Standard':new})
        self.assertEqual(len(again['sch'].findall('.//library[@name="Standard"]')),1)
        self.assertEqual(changes[0]['schematic_extensions'],[])
        self.assertEqual(docs['sch'].find('.//part').get('library'),'Old')

    def test_cache_order_and_revision_stamp_only(self):
        a=ET.fromstring('<symbols><symbol name="A" library_version="3"><pin name="1" x="2"/></symbol><symbol name="B"/></symbols>')
        b=ET.fromstring('<symbols><symbol name="B"/><symbol name="A"><pin name="1" x="2"/></symbol></symbols>')
        self.assertEqual(cache_definitions(a),cache_definitions(b))
        b.find("symbol[@name='A']/pin").set('x','3')
        self.assertNotEqual(cache_definitions(a),cache_definitions(b))
        self.assertEqual(a[0].get('library_version'),'3')

    def test_native_polygon_boundary_and_apertures(self):
        original=ET.fromstring('<eagle><drawing><library><packages><package name="P"><smd name="1" solderMask="off" solderPaste="on"/><polygonshape layer="29"><polygonoutlineobjects><vertex x="0" y="0"/><vertex x="1" y="0" curve="90"/><vertex x="0" y="1"/></polygonoutlineobjects></polygonshape></package></packages></library></drawing></eagle>')
        result,_=projection(original);poly=result.find('.//polygon')
        self.assertEqual(poly.get('width'),'0');self.assertEqual(poly[1].get('curve'),'90')
        self.assertEqual(result.find('.//smd').get('stop'),'no')
        self.assertIsNotNone(original.find('.//polygonshape'))
        ET.SubElement(ET.SubElement(original.find('.//polygonshape'),'polygonholelist'),'polygonhole')
        with self.assertRaisesRegex(ValueError,'holes'):projection(original)

    def test_wire_interior_pin_is_an_endpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sheet.kicad_sch'
            path.write_text('(kicad_sch (wire (pts (xy 5 70) (xy 5 90)) (stroke (width 0) (type default)) (uuid "abc")))')
            self.assertEqual(split_wire_landings(path,[(5,76),(5,84)]),2)
            wires=children(parse(path.read_text()),'wire')
            self.assertEqual([[tuple(map(float,p[1:])) for p in children(child(w,'pts'),'xy')] for w in wires],
                             [[(5,70),(5,76)],[(5,76),(5,84)],[(5,84),(5,90)]])
            self.assertEqual(split_wire_landings(path,[(5,76),(5,84)]),0)

    def test_source_pour_settings_survive(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'board.brd'
            path.write_text('<eagle><drawing><board><designrules><param name="slThermalIsolate" value="10mil"/></designrules><signals><signal name="GND"><polygonpour layer="1" width="0.15" thermalwidth="0.2" isolate="0.4" rank="5" orphans="yes"><polygonoutlineobjects><vertex x="0" y="0"/><vertex x="2" y="0"/><vertex x="0" y="2"/></polygonoutlineobjects></polygonpour></signal></signals></board></drawing></eagle>')
            p=read_pours(path)[0];z=_zone(p)
            self.assertEqual(p['thermal_gap'],.254);self.assertEqual(p['priority'],1)
            self.assertEqual(child(child(z,'connect_pads'),'clearance')[1],.4)
            self.assertEqual(child(child(z,'fill'),'island_removal_mode')[1],1)


if __name__=='__main__':unittest.main()
