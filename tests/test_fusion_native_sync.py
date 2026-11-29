"""Native export refuses stale evidence and preserves electrical identities."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from kicad_fusion.emit import fusion_geometry as geometry, fusion_schematic as schematic
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.review import fusion_sync as sync
from kicad_fusion.review import build as delivery, page


class NativeGeometryTests(unittest.TestCase):
    def test_decimal_coordinates_never_emit_exponents(self):
        self.assertEqual(geometry.number(-5.878e-17),'0')
        self.assertEqual(geometry.number(.0000001),'0.0000001')
        for v in (float('nan'),float('inf')):
            with self.assertRaises(ValueError):geometry.number(v)

    def test_rotation_is_native_nonnegative_spelling(self):
        root=ET.Element('symbol');geometry.text(root,'pin',(1,2),1,'94',-90)
        self.assertEqual(root[0].get('rot'),'R270')

    def test_unknown_primitive_refuses(self):
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            geometry.graphic(ET.Element('symbol'),parse('(bezier (pts))'),lambda p:p,'94')

    def test_library_mirror_x_and_rotation(self):
        instance=parse('(symbol (at 30 40 180) (mirror x))')
        self.assertEqual(schematic.transform(instance)((-10,5)),(40,35))

    def test_slash_inside_signal_name_is_not_a_sheet_path(self):
        netlist=ET.fromstring('''<export><components><comp><sheetpath names="/Main/"/></comp></components>
        <nets><net name="/Main/INPUT+/-"/><net name="/Main/INPUT-/+"/><net name="GND"/></nets></export>''')
        self.assertEqual(sync.net_names(netlist),{'/Main/INPUT+/-':'INPUT+/-','/Main/INPUT-/+':'INPUT-/+','GND':'GND'})

    def test_native_rule_changes_require_authorization_and_exact_baseline(self):
        tree=ET.fromstring('<eagle><drawing><board><designrules><param name="minimum" value="10mil"/></designrules></board></drawing></eagle>')
        update=dict(name='minimum',before='10mil',after='0.2032mm',authorized_by='human',date='2026-11-20',reason='Explicit design decision')
        with self.assertRaises(ValueError):sync.authorized_rules(tree,[dict(update,authorized_by='')])
        self.assertEqual(tree.find('.//param').get('value'),'10mil')
        self.assertEqual(sync.authorized_rules(tree,[update]),[update])
        with self.assertRaises(ValueError):sync.authorized_rules(tree,[update])

    def test_current_and_historical_downloads_are_distinct(self):
        rows = [dict(role=role, name=name, href=name, sha256='a'*64) for role, name in (
            ('fusion_bundle', 'design.f3z'),
            ('baseline_archive', 'baseline.f3z'),
            ('fusion_round_trip_candidate_archive', 'candidate.f3z'),
            ('fusion_round_trip_candidate_library', 'candidate.lbr'),
            ('fusion_source_archive', 'source.f3z'),
        )]
        output=page._downloads_html(rows)
        self.assertIn('Current Fusion design',output)
        self.assertEqual(output.count('Historical Fusion archive — not the current design'), 1)
        self.assertIn('<strong>Fusion round-trip candidate — F3Z</strong>', output)
        self.assertIn('<strong>Fusion round-trip candidate — LBR</strong>', output)
        self.assertIn('<section id="original-source-downloads">', output)
        self.assertIn('<strong>Original Fusion source — F3Z</strong>', output)


class NativeSyncCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.source=self.root/'review-source.json'
        (self.root/'config.json').write_text(json.dumps(dict(output_root='exports')))
        (self.root/'policy.json').write_text(json.dumps(dict(downloads=['kicad_package'])))
        self.cfg=dict(inputs={'fusion_export_config':delivery.record(self.root,self.root/'config.json')},policy=delivery.record(self.root,self.root/'policy.json'))
        self.source.write_bytes(delivery.encode(self.cfg));self.input={'board':'original'};self.calls=[]
        def generate(root,cfg,config,out):
            self.calls.append(out);out.mkdir(parents=True)
            (out/'Current-design.f3z').write_bytes(b'fixture')
            for name in ('CurrentDesign.lbr','Current-KiCad-project.zip','kicad-review.json','truth.json','catalog.json','library-reuse.json'):
                (out/name).write_bytes(b'fixture')
            report=dict(inputs=dict(self.input),native_archive_sha256=sync.sha(out/'Current-design.f3z'))
            report.update(ground_truth=delivery.record(root,out/'truth.json'),library_catalog=delivery.record(root,out/'catalog.json'))
            sync.save(out/'fusion-sync-report.json',report)
            sync.save(out/'export-manifest.json',dict(files={p.name:sync.sha(p) for p in out.iterdir()}))
        for target,value in (('input_records',lambda *a:dict(self.input)),('generate',generate)):
            patcher=patch.object(sync,target,side_effect=value);patcher.start();self.addCleanup(patcher.stop)
        for target,value in (('dependencies',{'tool':'hash'}),('load_policy',{'downloads':['kicad_package']})):
            patcher=patch.object(delivery,target,return_value=value);patcher.start();self.addCleanup(patcher.stop)
        patcher=patch.object(sync.env,'kicad_version',return_value='fixture');patcher.start();self.addCleanup(patcher.stop)

    def test_changed_inputs_regenerate_and_unchanged_inputs_reuse(self):
        first=sync.ensure_current(self.root,self.source,self.cfg)
        same=sync.ensure_current(self.root,self.source,first)
        self.assertEqual(len(self.calls),1)
        self.input['board']='changed'
        second=sync.ensure_current(self.root,self.source,same)
        self.assertEqual(len(self.calls),2)
        self.assertNotEqual(first['inputs']['fusion_bundle']['path'],second['inputs']['fusion_bundle']['path'])

    def test_tampered_archive_is_not_silently_reused(self):
        first=sync.ensure_current(self.root,self.source,self.cfg)
        (self.root/first['inputs']['fusion_bundle']['path']).write_bytes(b'tampered')
        before=self.source.read_bytes()
        with self.assertRaisesRegex(ValueError,'evidence changed'):
            sync.ensure_current(self.root,self.source,first)
        self.assertEqual(self.source.read_bytes(),before)


    def test_failed_generation_does_not_replace_current_download(self):
        before=self.source.read_bytes()
        with patch.object(sync,'generate',side_effect=ValueError('unsupported copper')):
            with self.assertRaisesRegex(ValueError,'unsupported copper'):
                sync.ensure_current(self.root,self.source,self.cfg)
        self.assertEqual(self.source.read_bytes(),before)


class NativeSchematicTests(unittest.TestCase):
    def test_wire_short_is_refused_against_engine_terminals(self):
        text='''(kicad_sch (lib_symbols (symbol "Lib:R"
          (symbol "R_1_1"
            (pin passive line (at -2 0 0) (length 1) (name "~") (number "1"))
            (pin passive line (at 2 0 180) (length 1) (name "~") (number "2")))))
          (symbol (lib_id "Lib:R") (at 10 10 0) (unit 1)
            (property "Reference" "R1" (at 10 8 0) (effects (font (size 1 1))))
            (property "Value" "1k" (at 10 12 0) (effects (font (size 1 1)))))
          (wire (pts (xy 8 10) (xy 12 10))))'''
        template=ET.fromstring('<eagle><drawing><schematic><libraries/><parts/><sheets/></schematic></drawing></eagle>')
        package=ET.fromstring('<package name="R1"><smd name="1"/><smd name="2"/></package>')
        nets=ET.fromstring('<export><nets><net name="A"><node ref="R1" pin="1"/></net><net name="B"><node ref="R1" pin="2"/></net></nets></export>')
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'design.kicad_sch';path.write_text(text)
            with self.assertRaisesRegex(ValueError,'distinct engine nets'):
                schematic.build(template,path,{'R1':package},nets,{'A':'A','B':'B'})
            path.write_text(text.replace('(wire (pts (xy 8 10) (xy 12 10)))',''))
            result,report=schematic.build(template,path,{'R1':package},nets,{'A':'A','B':'B'})
            self.assertEqual(report['connected_terminals'],2)
            self.assertEqual(len(result.findall('.//pinref')),2)
            self.assertEqual(result.find(".//deviceset[@name='R1']").get('prefix'),'R')
            self.assertEqual({t.text for t in result.findall(".//symbols/symbol[@name='R1']/text")}&{'>NAME','>VALUE'},{'>NAME','>VALUE'})
            self.assertEqual({a.get('name') for a in result.findall(".//instance[@part='R1']/attribute")},{'NAME','VALUE'})
            self.assertFalse(any(t.text in ('R1','1k') for t in result.findall('.//sheet/plain/text')))

if __name__=='__main__':unittest.main()
