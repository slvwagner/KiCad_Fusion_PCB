"""Synthetic transaction tests: no native qualification or live publication."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
import zipfile
from tests import test_exchange_workflow as exchange_fixture
BOARD=exchange_fixture.BOARD
from tests import test_review_build as build_fixture
from kicad_fusion.review import build as delivery, kicad_package
from kicad_fusion.roundtrip.workflow import Workflow, documents, write
from kicad_fusion.roundtrip import fusion_return

class CommonWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.exchange=exchange_fixture.ExchangeTests();self.exchange.setUp();self.addCleanup(self.exchange.doCleanups)
        self.root=self.exchange.root
        # Synthetic native layers explicitly declare visibility for return inspection.
        original={}
        with zipfile.ZipFile(self.exchange.source) as z:original={n:z.read(n) for n in z.namelist()}
        original['board.fbrd']=original['board.fbrd'].replace(b'name="Top"',b'name="Top" visible="yes"').replace(b'name="Bottom"',b'name="Bottom" visible="yes"')
        with zipfile.ZipFile(self.exchange.source,'w') as z:
            for name,data in original.items():z.writestr(name,data)
        kicad_package.build(self.root,self.exchange.project,out_zip='paired.zip',doc_path='paired.json',fusion_source=self.exchange.source)
        with zipfile.ZipFile(self.root/'paired.zip') as archive:archive.extractall(self.root/'saved')
        self.library=self.root/'library.flbr';self.library.write_bytes(b'synthetic library')
        helper=build_fixture.BuildTests();helper.root=self.root;helper._files={};helper.make_source()
        source=json.loads((self.root/'review-source.json').read_bytes())
        for role,path in [('design',self.exchange.source),('library',self.library),('package',self.root/'paired.zip')]:source['inputs'][role]=delivery.record(self.root,path)
        with zipfile.ZipFile(self.exchange.source) as archive:
            (self.root/'native.brd').write_bytes(archive.read('board.fbrd'));(self.root/'native.sch').write_bytes(archive.read('sheet.fsch'))
        source['inputs']['board']=delivery.record(self.root,self.root/'native.brd');source['inputs']['schematic']=delivery.record(self.root,self.root/'native.sch')
        source['evidence_binding']=dict(board_sha256=source['inputs']['board']['sha256'],schematic_sha256=source['inputs']['schematic']['sha256'])
        write(self.root/'review-source.json',source)
        delivery.build(self.root,'review-source.json')
        self.profile=dict(schema_version=1,pointer='releases/current-review.json',storage='common',roles=dict(design='design',library='library',kicad='package'),policy=json.loads(self.exchange.policy.read_bytes()),recipe=[])
        write(self.root/'common-workflow.json',self.profile)
        self.workflow=Workflow(self.root)
    def edit(self):self.exchange.edit(BOARD.replace('width 0.2','width 0.4'))
    def capture(self):return self.workflow.capture('kicad','saved/design')['id']
    def recipe(self,argv,**kwargs):
        # An explicit fake validator for testing transaction mechanics only.
        output=Path(argv[1]);candidate=output/'candidate.f3z'
        kicad_package.build(self.root,self.exchange.saved,out_zip=(output/'result.zip').relative_to(self.root),doc_path=(output/'package.json').relative_to(self.root),fusion_source=candidate)
        source=json.loads((self.root/'review-source.json').read_bytes());source['review_id']='trial-next'
        source['inputs']['design']=delivery.record(self.root,candidate)
        source['inputs']['package']=delivery.record(self.root,output/'result.zip')
        with zipfile.ZipFile(candidate) as archive:
            (output/'native.brd').write_bytes(archive.read('board.fbrd'));(output/'native.sch').write_bytes(archive.read('sheet.fsch'))
        source['inputs']['board']=delivery.record(self.root,output/'native.brd');source['inputs']['schematic']=delivery.record(self.root,output/'native.sch')
        source['evidence_binding']=dict(board_sha256=source['inputs']['board']['sha256'],schematic_sha256=source['inputs']['schematic']['sha256'])
        write(output/'review-source.json',source)
        evidence=output/'synthetic-validation.txt';evidence.write_text('Synthetic test only; not a native check.')
        checks={k:dict(status='passed',evidence=delivery.record(self.root,evidence)) for k in ('forward_geometry','terminal_parity','native_drc','native_erc','library_parity','rules_preserved','drc_regression')}
        write(output/'validation.json',dict(inputs=dict(design=delivery.sha(candidate),library=delivery.sha(self.library),kicad=delivery.sha(output/'result.zip')),checks=checks))
        return subprocess.CompletedProcess(argv,0)
    def configure_recipe(self):
        self.profile['recipe']=[['synthetic-validator','{output}']]
        write(self.root/'common-workflow.json',self.profile);self.workflow=Workflow(self.root)
    def test_capture_and_unqualified_prepare_do_not_publish(self):
        self.edit();before=self.workflow.pointer.read_bytes();identity=self.capture()
        result=self.workflow.prepare(identity)
        self.assertEqual(result['exit_code'],6);self.assertEqual(before,self.workflow.pointer.read_bytes())
        self.assertTrue((self.workflow.folder(identity)/'edited-kicad-project.zip').exists())
        with self.assertRaises(OSError):self.workflow.publish(identity)
    def test_supported_transaction_uses_one_pointer_and_preserves_original(self):
        self.configure_recipe();self.edit();original=self.exchange.source.read_bytes();before=self.workflow.pointer.read_bytes();identity=self.capture()
        with patch('kicad_fusion.roundtrip.workflow.subprocess.run',side_effect=self.recipe):result=self.workflow.prepare(identity)
        self.assertEqual(result['state'],'prepared');self.assertEqual(before,self.workflow.pointer.read_bytes())
        result=self.workflow.publish(identity);self.assertEqual(result['state'],'published')
        self.assertNotEqual(before,self.workflow.pointer.read_bytes());self.assertEqual(original,self.exchange.source.read_bytes())
        self.workflow.current()
    def test_new_saved_edits_and_new_pointer_block_old_intake(self):
        self.edit();identity=self.capture();self.exchange.edit(BOARD)
        with self.assertRaisesRegex(ValueError,'New saved edits'):self.workflow.prepare(identity)
        self.edit();raw=self.workflow.pointer.read_bytes();self.workflow.pointer.write_bytes(raw+b' ')
        with self.assertRaisesRegex(ValueError,'advanced'):self.workflow.prepare(identity)
    def test_missing_ancestry_is_not_inferred(self):
        with self.assertRaisesRegex(ValueError,'ancestry'):self.workflow.verify_binding(self.exchange.source,self.exchange.archive)
    def test_changed_intake_and_traversal_refused(self):
        self.edit();identity=self.capture();(self.workflow.folder(identity)/'comparison.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'changed'):self.workflow.load(identity)
        with self.assertRaises(ValueError):self.workflow.load('../escape')
    def test_fusion_return_captured_without_touching_common_source(self):
        returned=self.root/'returned.f3z'
        from kicad_fusion.emit.fusion import repack
        with zipfile.ZipFile(self.exchange.source) as z:board=z.read('board.fbrd').replace(b'width="0.2"',b'width="0.4"')
        repack(self.exchange.source,returned,board=board)
        before=self.workflow.pointer.read_bytes();item=self.workflow.capture('fusion','returned.f3z')
        result=self.workflow.prepare(item['id']);self.assertEqual(result['exit_code'],6)
        self.assertEqual(before,self.workflow.pointer.read_bytes())
        self.assertEqual((self.workflow.folder(item['id'])/'returned.f3z').read_bytes(),returned.read_bytes())
    def test_unsupported_fusion_edits_retained_and_blocked(self):
        from kicad_fusion.emit.fusion import repack
        with zipfile.ZipFile(self.exchange.source) as z:sch=z.read('sheet.fsch').replace(b'100k',b'99k')
        returned=self.root/'returned.f3z';repack(self.exchange.source,returned,schematic=sch)
        item=self.workflow.capture('fusion','returned.f3z');result=self.workflow.prepare(item['id'])
        self.assertEqual(result['exit_code'],5);self.assertIn('Schematic changed',result['reason'])
    def test_failed_recipe_cannot_publish_and_logs_retained(self):
        self.configure_recipe();self.edit();identity=self.capture()
        with patch('kicad_fusion.roundtrip.workflow.subprocess.run',return_value=subprocess.CompletedProcess([],9)):
            with self.assertRaisesRegex(ValueError,'recipe failed'):self.workflow.prepare(identity)
        self.assertTrue((self.workflow.storage/'candidates'/identity/'recipe-00.log').exists())
        with self.assertRaises(OSError):self.workflow.publish(identity)
    def test_prepared_validation_tampering_prevents_publication(self):
        self.configure_recipe();self.edit();identity=self.capture();before=self.workflow.pointer.read_bytes()
        with patch('kicad_fusion.roundtrip.workflow.subprocess.run',side_effect=self.recipe):self.workflow.prepare(identity)
        (self.workflow.storage/'candidates'/identity/'synthetic-validation.txt').write_text('changed')
        with self.assertRaisesRegex(ValueError,'hash mismatch|changed'):self.workflow.publish(identity)
        self.assertEqual(before,self.workflow.pointer.read_bytes())
    def test_changed_recipe_cannot_prepare_old_intake(self):
        identity=self.capture();self.profile['recipe']=[['new','recipe']];write(self.root/'common-workflow.json',self.profile)
        with self.assertRaisesRegex(ValueError,'profile'):Workflow(self.root).prepare(identity)

class FusionScopeTests(unittest.TestCase):
    def docs(self):
        import xml.etree.ElementTree as ET
        native=exchange_fixture.NATIVE.replace('name="Top"','name="Top" visible="yes"').replace('name="Bottom"','name="Bottom" visible="yes"')
        return dict(brd=ET.fromstring(native),sch=ET.fromstring(exchange_fixture.NATIVE_SCH))
    def test_duplicate_component_and_net_are_not_collapsed(self):
        for path,parent in [('elements/element','elements'),('signals/signal','signals')]:
            before=self.docs();after=copy.deepcopy(before);board=after['brd'].find('drawing/board');board.find(parent).append(copy.deepcopy(board.find(path)))
            with self.assertRaisesRegex(ValueError,'Duplicate'):fusion_return.inspect(before,after)
    def test_independent_attribute_move_is_not_silently_accepted(self):
        import xml.etree.ElementTree as ET
        before=self.docs();element=before['brd'].find('drawing/board/elements/element');ET.SubElement(element,'attribute',dict(name='NAME',x='0',y='1'))
        after=copy.deepcopy(before);after['brd'].find('drawing/board/elements/element/attribute').set('x','2')
        with self.assertRaisesRegex(ValueError,'independently'):fusion_return.inspect(before,after)
    def test_translation_retains_attached_attribute(self):
        import xml.etree.ElementTree as ET
        before=self.docs();ET.SubElement(before['brd'].find('drawing/board/elements/element'),'attribute',dict(name='NAME',x='0',y='1'))
        after=copy.deepcopy(before);element=after['brd'].find('drawing/board/elements/element');element.set('x','2');element.find('attribute').set('x','2')
        result=fusion_return.inspect(before,after);self.assertEqual(len(result['component_poses']),1)

class CommonServiceTests(unittest.TestCase):
    def test_review_controls_drive_configured_transaction(self):
        import time
        from kicad_fusion.review.readback_service import ReadbackService
        from kicad_fusion.review import kicad_review
        fixture=CommonWorkflowTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.configure_recipe();root=fixture.root
        doc=json.loads((root/'paired.json').read_bytes())
        with patch.object(kicad_review,'executable',return_value=Path('kicad.exe')):
            opened=kicad_review.open_project(root,doc,launch=lambda *a,**k:type('P',(),{'pid':0})())
        fixture.exchange.saved=Path(opened['project']).parent;fixture.edit()
        service=ReadbackService(root)
        self.assertTrue(service.workspaces(doc)['prepare_available'])
        def job(action,identity):
            result=service.start(doc,dict(action=action,identity=identity,archive_sha256=doc['archive']['sha256']))
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                result=service.job(result['id'])
                if result['state']!='running':break
                time.sleep(.01)
            self.assertEqual(result['state'],'complete',result)
            return result['result']
        result=job('scan',doc['archive']['sha256']);identity=result['readback_id']
        state=service.read(doc,identity);self.assertTrue(state['intake']['can_apply'])
        self.assertTrue(service.download(doc,identity,'edited-kicad-project.zip').exists())
        with patch('kicad_fusion.roundtrip.workflow.subprocess.run',side_effect=fixture.recipe):job('prepare',identity)
        self.assertIsNotNone(service.read(doc,identity)['prepared'])
        result=job('publish',identity);self.assertEqual(result['state'],'published')
        self.assertEqual(fixture.workflow.current()[1]['source_id'],'trial-next')
