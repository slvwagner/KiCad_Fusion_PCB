"""Library families are reusable definitions, not placed values or references."""
import copy
import unittest
import xml.etree.ElementTree as E
from kicad_fusion.emit.fusion_catalog import consolidate,equivalent


def fixture():
    sch=E.fromstring('<eagle><drawing><schematic><libraries><library name="Shared"><packages/><symbols/><devicesets/></library></libraries><parts/><sheets><sheet><instances/><nets/></sheet></sheets></schematic></drawing></eagle>')
    board=E.fromstring('<eagle><drawing><board><libraries><library name="Shared"><packages/></library></libraries><elements/><signals/><plain/></board></drawing></eagle>')
    lib=sch.find('.//library');catalog=dict(instances=[],devices={})
    for ref,val,x in [('R1','10k',10),('R2','22k',20)]:
        package=E.SubElement(lib.find('packages'),'package',name=ref)
        E.SubElement(package,'smd',name='1',x='-1',y='0',dx='1',dy='2',layer='1',rot='R0' if ref=='R1' else 'R180')
        E.SubElement(package,'smd',name='2',x='1',y='0',dx='1',dy='2',layer='1')
        board.find('.//packages').append(copy.deepcopy(package))
        symbol=E.SubElement(lib.find('symbols'),'symbol',name=ref)
        E.SubElement(symbol,'pin',name='A',x='-2',y='0',direction='pas')
        E.SubElement(symbol,'pin',name='B',x='2',y='0',direction='pas')
        ds=E.SubElement(lib.find('devicesets'),'deviceset',name=ref,uservalue='yes')
        E.SubElement(E.SubElement(ds,'gates'),'gate',name='G$1',symbol=ref,x='0',y='0')
        dev=E.SubElement(E.SubElement(ds,'devices'),'device',name='',package=ref)
        links=E.SubElement(dev,'connects')
        for pin,pad in [('A','1'),('B','2')]:E.SubElement(links,'connect',gate='G$1',pin=pin,pad=pad)
        E.SubElement(sch.find('.//parts'),'part',name=ref,library='Shared',deviceset=ref,device='',value=val)
        E.SubElement(sch.find('.//instances'),'instance',part=ref,gate='G$1',x=str(x),y='20')
        E.SubElement(board.find('.//elements'),'element',name=ref,library='Shared',package=ref,value=val,x=str(x),y='20')
        catalog['instances'].append(dict(reference=ref,symbol='Parts:Resistor'))
        catalog['devices'][ref]=dict(footprint='Parts:R_0402')
    return sch,board,catalog


class ReuseTests(unittest.TestCase):
    def test_values_and_references_do_not_create_library_entries(self):
        sch,board,catalog=fixture();report=consolidate(sch,board,catalog)
        self.assertEqual(report['after'],dict(symbols=1,packages=1,devicesets=1))
        self.assertEqual(report['device_variants'],1)
        self.assertEqual(report['references']['R1'],report['references']['R2'])
        self.assertEqual([(p.get('name'),p.get('value')) for p in sch.findall('.//parts/part')],[('R1','10k'),('R2','22k')])

    def test_changed_footprint_creates_package_variant_not_new_symbol(self):
        sch,board,catalog=fixture()
        for doc in (sch,board):doc.find(".//package[@name='R2']/smd").set('dx','1.2')
        report=consolidate(sch,board,catalog)
        self.assertEqual(report['after'],dict(symbols=1,packages=2,devicesets=1))
        self.assertEqual(report['device_variants'],2)
        self.assertNotEqual(report['references']['R1']['device'],report['references']['R2']['device'])

    def test_pin_mapping_difference_is_not_merged(self):
        sch,board,catalog=fixture()
        links=sch.findall(".//deviceset[@name='R2']/devices/device/connects/connect")
        links[0].set('pad','2');links[1].set('pad','1')
        report=consolidate(sch,board,catalog)
        self.assertEqual(report['after']['packages'],1)
        self.assertEqual(report['device_variants'],2)

    def test_unused_library_definitions_are_pruned(self):
        sch,board,catalog=fixture();lib=sch.find('.//library')
        E.SubElement(lib.find('symbols'),'symbol',name='Unused')
        E.SubElement(lib.find('packages'),'package',name='Unused')
        report=consolidate(sch,board,catalog)
        self.assertEqual(report['after']['symbols'],1);self.assertEqual(report['after']['packages'],1)

    def test_managed_library_identity_is_not_replaced(self):
        sch,board,catalog=fixture();sch.find('.//library').set('urn','managed-identity')
        with self.assertRaisesRegex(ValueError,'Managed library identities'):
            consolidate(sch,board,catalog)

    def test_distinct_logical_parts_are_not_merged_by_shape_alone(self):
        sch,board,catalog=fixture()
        catalog['instances'][0]['symbol']='Parts:SpecificPartA'
        catalog['instances'][1]['symbol']='Parts:SpecificPartB'
        report=consolidate(sch,board,catalog)
        self.assertEqual(report['after']['symbols'],1)
        self.assertEqual(report['after']['packages'],1)
        self.assertEqual(report['after']['devicesets'],2)

    def test_same_named_parts_of_two_libraries_stay_apart(self):  # LIB-3
        sch,board,catalog=fixture()
        catalog['instances'][0]['symbol']='VendorA:Resistor'
        catalog['instances'][1]['symbol']='VendorB:Resistor'
        report=consolidate(sch,board,catalog)
        self.assertEqual(report['after']['devicesets'],2)
        self.assertNotEqual(report['references']['R1']['deviceset'],report['references']['R2']['deviceset'])

    def test_primitive_order_and_straight_wire_direction_are_irrelevant(self):
        a=E.fromstring('<symbol><wire x1="0" y1="0" x2="1" y2="0" width=".1" layer="94"/><circle x="2" y="3" radius="1" width=".1" layer="94"/></symbol>')
        b=E.fromstring('<symbol><circle x="2" y="3" radius="1" width=".1" layer="94"/><wire x1="1" y1="0" x2="0" y2="0" width=".1" layer="94"/></symbol>')
        self.assertEqual(equivalent(a),equivalent(b))
        b.find('wire').set('width','.2');self.assertNotEqual(equivalent(a),equivalent(b))

    def test_polygon_start_vertex_is_not_a_geometry_change(self):
        a=E.fromstring('<polygon layer="1"><vertex x="0" y="0"/><vertex x="1" y="0" curve="90"/><vertex x="1" y="1"/></polygon>')
        b=copy.deepcopy(a);b[:]=list(b)[1:]+list(b)[:1]
        self.assertEqual(equivalent(a),equivalent(b))
        b[0].set('curve','-90');self.assertNotEqual(equivalent(a),equivalent(b))


if __name__=='__main__':unittest.main()
