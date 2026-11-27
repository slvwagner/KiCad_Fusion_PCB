import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from test_review_kicad_review import archive_doc
from kicad_fusion.review import kicad_review
from kicad_fusion.review.readback_service import ReadbackService

class ReadbackServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.archive,self.doc=archive_doc(self.root)
        with patch.object(kicad_review,'executable',return_value=Path('kicad.exe')):
            opened=kicad_review.open_project(self.root,self.doc,launch=lambda *a,**k:type('P',(),{'pid':1})())
        self.workspace=Path(opened['project']).parent
        self.service=ReadbackService(self.root)
    def tearDown(self):self.temp.cleanup()
    def request(self):return dict(action='scan',identity=self.doc['archive']['sha256'],archive_sha256=self.doc['archive']['sha256'])
    def scan(self):
        job=self.service.start(self.doc,self.request())
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            job=self.service.job(job['id'])
            if job['state']!='running':break
            time.sleep(.01)
        self.assertEqual(job['state'],'complete',job)
        return job['id']
    def test_saved_edits_capture_download_and_reload(self):
        (self.workspace/'Example.kicad_pcb').write_text('(kicad_pcb (gr_text "new" (uuid "t")))')
        rows=self.service.workspaces(self.doc)
        self.assertTrue(rows['workspaces'][0]['available']);self.assertFalse(rows['prepare_available'])
        identity=self.scan();result=self.service.read(self.doc,identity)
        self.assertTrue(result['report']['findings']);self.assertFalse(result['intake']['can_apply'])
        path=self.service.download(self.doc,identity,'edited-kicad-project.zip')
        with zipfile.ZipFile(path) as z:self.assertEqual(z.read('Example.kicad_pcb'),(self.workspace/'Example.kicad_pcb').read_bytes())
        self.assertEqual(ReadbackService(self.root).read(self.doc,identity)['report'],result['report'])
        (self.workspace/'Example.kicad_pcb').write_text('(kicad_pcb)')
        self.assertEqual(self.service.read(self.doc,identity)['report'],result['report'])
    def test_stale_marker_source_and_unqualified_apply_refused(self):
        request=self.request();request['archive_sha256']='0'*64
        with self.assertRaises(ValueError):self.service.start(self.doc,request)
        for action in ('prepare','publish'):
            request=self.request();request['action']=action
            with self.assertRaisesRegex(ValueError,'matched common-source'):self.service.start(self.doc,request)
        marker=self.workspace.parent/'workspace-source.json';marker.write_text('{}')
        self.assertFalse(self.service.workspaces(self.doc)['workspaces'][0]['available'])
    def test_tampered_intake_download_and_traversal_refused(self):
        identity=self.scan();path=self.service.download(self.doc,identity,'edited-kicad-project.zip')
        with zipfile.ZipFile(path,'a') as z:z.writestr('injected','no')
        with self.assertRaises(ValueError):self.service.download(self.doc,identity,'edited-kicad-project.zip')
        for value in ('../escape','0'*64,''):
            with self.assertRaises(ValueError):self.service.read(self.doc,value)
        with self.assertRaises(ValueError):self.service.download(self.doc,identity,'../../secret')
