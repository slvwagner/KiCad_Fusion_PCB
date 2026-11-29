"""Owner read-back pieces: native part names, sheet drawing groups, the page's job runner."""
import tempfile
import time
import unittest
from pathlib import Path

from kicad_fusion.emit.fusion_bindings import native_name
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.review.fusion_readback import sheet_groups, _pin, _short
from kicad_fusion.review.return_jobs import ReturnJobs, newest


SHEET = '''(kicad_sch
  (wire (pts (xy 0 0) (xy 10 0)) (uuid "w1"))
  (wire (pts (xy 10 0) (xy 10 5)) (uuid "w2"))
  (label "NET_A" (at 10 5 0) (uuid "l1"))
  (wire (pts (xy 0 20) (xy 10 20)) (uuid "w3"))
  (wire (pts (xy 5 -5) (xy 5 25)) (uuid "w4"))
  (label "NET_B" (at 10 20 0) (uuid "l2")))'''


class NativeNameTest(unittest.TestCase):
    def test_same_name_prefix_dropped_and_importer_rename(self):
        names = {'J1', '4', '10'}
        self.assertEqual(native_name('J1', names), 'J1')
        self.assertEqual(native_name('U$4', names), '4')       # owner dropped the U$ prefix
        self.assertEqual(native_name('UNK10', names), '10')    # KiCad's importer named it UNK10
        self.assertIsNone(native_name('U$7', names))

    def test_pin_and_net_names(self):
        self.assertEqual([_pin('P$3'), _pin('P12'), _pin('MP1'), _pin('7')], ['3', '12', 'MP1', '7'])
        self.assertEqual(_short('/Sheet 1/SENSE+'), 'SENSE+')


class SheetGroupsTest(unittest.TestCase):
    def test_groups_follow_wire_ends_not_crossings(self):
        pins = {'J1.1': dict(at=(0.0, 0.0)), 'J1.2': dict(at=(0.0, 20.0))}
        groups = sheet_groups(parse(SHEET), pins)
        by_label = {next(iter(g['labels'])): g for g in groups if g['labels']}
        self.assertEqual(by_label['NET_A']['terminals'], {('J1', '1')})
        self.assertEqual(len(by_label['NET_A']['nodes']), 3)
        self.assertEqual(by_label['NET_B']['terminals'], {('J1', '2')})
        # w4 crosses both nets without an end on either: its own group
        self.assertTrue(any(not g['labels'] and not g['terminals'] for g in groups))


class ReturnJobsTest(unittest.TestCase):
    def test_newest_file_in_the_inbox_and_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = ReturnJobs(root)
            with self.assertRaisesRegex(ValueError, 'Unknown'):
                jobs.start('altium')
            with self.assertRaisesRegex(ValueError, 'No returned Fusion file'):
                jobs.start('fusion')
            (root / 'inbox' / 'chat').mkdir(parents=True)
            old = root / 'inbox' / 'chat' / 'a.f3z'; old.write_bytes(b'old')
            time.sleep(0.02)
            new = root / 'inbox' / 'chat' / 'b.f3z'; new.write_bytes(b'new')
            self.assertEqual(newest(root, '*.f3z'), new)
            self.assertEqual(jobs.status()['inbox']['fusion']['name'], 'b.f3z')



class PourWidthTest(unittest.TestCase):
    def test_zone_min_width_never_exceeds_the_thermal_spoke(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.pours import zone_min_width
        self.assertEqual(float(zone_min_width(ET.fromstring('<polygonpour width="0.3048" thermalwidth="0.1524"/>'))), 0.1524)
        self.assertEqual(float(zone_min_width(ET.fromstring('<polygonpour width="0.2" thermalwidth="0.5"/>'))), 0.2)
        self.assertEqual(float(zone_min_width(ET.fromstring('<polygonpour width="0.3"/>'))), 0.3)


NATIVE_SCH = """<eagle><drawing><schematic><libraries>
 <library name="{lib}" urn="{urn}"><packages><package name="PK"/></packages><symbols><symbol name="S"/></symbols>
  <devicesets><deviceset name="CONN"><gates><gate name="{gate}" symbol="S"/></gates></deviceset></devicesets></library>
</libraries><parts><part name="J1" library="{lib}" library_urn="{urn}" deviceset="CONN" device="" value="CONN"/></parts>
</schematic></drawing></eagle>"""
NATIVE_BRD = """<eagle><drawing><board><libraries><library name="{lib}" urn="{urn}"><packages><package name="PK">
 <smd name="1" x="{x}" y="0" dx="1" dy="0.5" layer="1"/><smd name="2" x="1" y="1" dx="1" dy="0.5" layer="1"/></package></packages></library></libraries>
 <elements><element name="J1" library="{lib}" library_urn="{urn}" package="PK" x="5" y="5">{attrs}</element></elements></board></drawing></eagle>"""


def native_docs(lib, urn='', gate='G$1', x='0', attrs=''):
    import xml.etree.ElementTree as ET
    return dict(sch=ET.fromstring(NATIVE_SCH.format(lib=lib, urn=urn, gate=gate)),
                brd=ET.fromstring(NATIVE_BRD.format(lib=lib, urn=urn, x=x, attrs=attrs)))


class NativeTemplateTest(unittest.TestCase):
    def test_generated_part_takes_the_native_identity_of_an_earlier_return(self):
        from kicad_fusion.emit.fusion_native_template import compose
        newest = native_docs('CurrentDesign')
        earlier = native_docs('Vendor', urn='urn:x', gate='A', attrs='<attribute name="MPN" value="P-1" x="5" y="6"/>')
        composed, taken, _ = compose([newest, earlier])
        part = composed['sch'].find('drawing/schematic/parts/part')
        element = composed['brd'].find('drawing/board/elements/element')
        self.assertEqual((part.get('library'), part.get('library_urn')), ('Vendor', 'urn:x'))
        self.assertEqual(element.get('library'), 'Vendor')
        self.assertEqual([a.get('name') for a in element.findall('attribute')], ['MPN'])
        self.assertEqual([t['part'] for t in taken], ['J1'])
        names = [l.get('name') for l in composed['sch'].findall('drawing/schematic/libraries/library')]
        self.assertIn('Vendor', names)

    def test_the_current_attribute_value_survives_restoration(self):  # LIB-5
        from kicad_fusion.emit.fusion_native_template import compose
        newest = native_docs('CurrentDesign', attrs='<attribute name="MPN" value="NEW-2"/>')
        earlier = native_docs('Vendor', urn='urn:x', attrs='<attribute name="MPN" value="OLD-1" x="5" y="6"/>'
                                                          '<attribute name="VENDOR" value="V"/>')
        composed, taken, _ = compose([newest, earlier])
        element = composed['brd'].find('drawing/board/elements/element')
        self.assertEqual({a.get('name'): a.get('value') for a in element.findall('attribute')}, {'MPN': 'NEW-2', 'VENDOR': 'V'})

    def test_disagreeing_earlier_returns_are_refused_not_ordered(self):  # LIB-4
        from kicad_fusion.emit.fusion_native_template import compose
        composed, taken, skipped = compose([native_docs('CurrentDesign'), native_docs('Vendor', urn='urn:x'),
                                            native_docs('Other', urn='urn:y')])
        self.assertEqual(taken, [])
        self.assertIn('different native identities', skipped[0]['reason'])

    def test_several_libraries_beside_a_return_are_refused(self):  # LIB-4
        import tempfile
        from pathlib import Path
        from kicad_fusion.review.fusion_readback import sole_library
        folder = Path(tempfile.mkdtemp()); design = folder / 'r.f3z'; design.write_bytes(b'')
        self.assertIsNone(sole_library(design))
        (folder / 'a.flbr').write_bytes(b''); self.assertEqual(sole_library(design).name, 'a.flbr')
        (folder / 'b.flbr').write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'Several managed libraries'):
            sole_library(design)

    def test_an_earlier_identity_with_other_pads_is_not_restored(self):  # LIB-2
        from kicad_fusion.emit.fusion_native_template import compose
        composed, taken, skipped = compose([native_docs('CurrentDesign'), native_docs('Vendor', urn='urn:x', x='3')])
        self.assertEqual(taken, [])
        self.assertEqual([(r['part'], r['reason']) for r in skipped], [('J1', 'package pads differ from the current part')])
        self.assertEqual(composed['sch'].find('drawing/schematic/parts/part').get('library'), 'CurrentDesign')

    def test_a_native_identity_is_never_replaced_and_device_sets_must_match(self):
        from kicad_fusion.emit.fusion_native_template import compose
        _, taken, _ = compose([native_docs('Vendor', urn='urn:x'), native_docs('Other', urn='urn:y')])
        self.assertEqual(taken, [])


class NativePadSyncTest(unittest.TestCase):
    BOARD = """(kicad_pcb (footprint "X" (at 10 10) (layer "F.Cu")
      (property "Reference" "J1")
      (pad "1" smd rect (at 0 0) (size 1 0.5) (layers "F.Cu"))
      (pad "2" smd rect (at 1 -1) (size 1 0.5) (layers "F.Cu"))))"""

    def test_measured_frame_moves_only_the_differing_pad(self):
        from kicad_fusion.emit.native_pad_sync import plan, apply
        from kicad_fusion.ir.sexpr import parse, children, child
        tree = parse(self.BOARD)
        changes = plan(tree, native_docs('Vendor', x='-0.5'), native_docs('CurrentDesign', x='0'))
        self.assertEqual([(c['pad'], c['at'][:2], c['before']) for c in changes], [('1', [-0.5, -0.0], [0.0, 0.0])])
        apply(tree, changes)
        pads = {str(p[1]): [float(v) for v in child(p, 'at')[1:3]] for p in children(children(tree, 'footprint')[0], 'pad')}
        self.assertEqual(pads, {'1': [-0.5, 0.0], '2': [1.0, -1.0]})


class RoutingTransferTest(unittest.TestCase):
    NATIVE = """<eagle><drawing><board><plain>
      <wire x1="0" y1="0" x2="10" y2="0" width="0" layer="20"/><wire x1="10" y1="0" x2="10" y2="10" width="0" layer="20"/>
      <wire x1="10" y1="10" x2="0" y2="10" width="0" layer="20"/><wire x1="0" y1="10" x2="0" y2="0" width="0" layer="20"/></plain>
      <designrules><param name="rvViaOuter" value="0.25"/><param name="rlMinViaOuter" value="0.2mm"/><param name="rlMaxViaOuter" value="0.5mm"/></designrules>
      <signals><signal name="N1"><wire x1="1" y1="1" x2="5" y2="1" width="0.2" layer="1"/><via x="5" y="1" extent="1-16" drill="0.3"/>
        <wire x1="5" y1="1" x2="5" y2="5" width="0.2" layer="2"/><wire x1="1" y1="1" x2="9" y2="9" width="0" layer="19"/></signal></signals>
      </board></drawing></eagle>"""
    KICAD = """(kicad_pcb
      (gr_line (start 100 100) (end 110 100) (layer "Edge.Cuts")) (gr_line (start 110 100) (end 110 90) (layer "Edge.Cuts"))
      (gr_line (start 110 90) (end 100 90) (layer "Edge.Cuts")) (gr_line (start 100 90) (end 100 100) (layer "Edge.Cuts"))
      (footprint "X" (at 101 99) (property "Reference" "R1") (pad "1" smd rect (at 0 0) (size 1 1) (net "/S/N1"))))"""

    def test_tracks_vias_findings_and_replace(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.fusion_routing_return import transfer
        native = ET.fromstring(self.NATIVE)
        text, report = transfer(native, self.KICAD, {'F.Cu': '1', 'B.Cu': '16'})
        self.assertEqual(report['written'], {'segment': 1, 'via': 1})
        self.assertIn('(net "/S/N1")', text)
        kinds = sorted(f['kind'] for f in report['findings'])
        self.assertEqual(kinds, ['copper_not_carried', 'unrouted_airwire'])   # inner layer 2, airwire
        self.assertEqual(report['derived_via_diameters'][0]['diameter'], '0.7')
        with self.assertRaisesRegex(ValueError, 'already carries copper'):
            transfer(native, text, {'F.Cu': '1', 'B.Cu': '16'})
        again, report2 = transfer(native, text, {'F.Cu': '1', 'B.Cu': '16'}, replace=True)
        self.assertEqual(report2['replaced_existing'], {'segment': 1, 'via': 1})


if __name__ == '__main__':
    unittest.main()
