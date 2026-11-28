import unittest
import json,tempfile,unittest
from pathlib import Path
from kicad_fusion.review.checklist import ChecklistStore,descriptor
from kicad_fusion.review.tasks import Conflict
from kicad_fusion.review.activity import read

class ChecklistTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'state.sqlite3';self.store=ChecklistStore(self.path)
        self.payload={'context':{'fingerprint':'f','review_id':'r','inputs':{'board':{'sha256':'b'*64},'schematic':{'sha256':'c'*64}}}}
        self.desc=descriptor(self.payload)
    def test_roundtrip_conflicts_and_read_only_activity(self):
        before=self.store.get(self.desc)
        saved=self.store.save(self.desc,{'key':self.desc['key'],'expected_revision':0,'changes':{'notes':'review text'}})
        self.assertEqual(saved['value']['notes'],'review text');self.assertFalse(saved['manufacturing_approved'])
        with self.assertRaises(Conflict):self.store.save(self.desc,{'key':self.desc['key'],'expected_revision':0,'changes':{'notes':'stale'}})
        events=read(self.path,[],mode='history')['events'];self.assertEqual(len(events),1)
        self.assertEqual(self.store.get(self.desc)['revision'],1)
    def test_board_or_schema_identity_prevents_accidental_carry(self):
        self.store.save(self.desc,{'key':self.desc['key'],'expected_revision':0,'changes':{'reviewer':'A'}})
        self.payload['context']['inputs']['board']['sha256']='d'*64
        other=descriptor(self.payload);self.assertNotEqual(other['key'],self.desc['key'])
        self.assertEqual(self.store.get(other)['value']['reviewer'],'')
    def test_invalid_payloads_and_changed_current_review_refused(self):
        for changes in ({'manufacturing_approved':True},{'checks':[1]},{'reviewer':'x'*201}):
            with self.assertRaises(ValueError):self.store.save(self.desc,{'key':self.desc['key'],'expected_revision':0,'changes':changes})
        with self.assertRaises(ValueError):self.store.save(self.desc,{'key':self.desc['key'],'expected_revision':0,'changes':{'notes':'x'}},current=lambda:{'key':'other'})

class ChecklistHTTPTests(unittest.TestCase):
    def test_api_binding_csrf_conflict_and_activity(self):
        import threading,urllib.request,urllib.error
        from kicad_fusion.review.tasks import TaskStore
        from kicad_fusion.review.server import ReviewFiles,make_server
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            desc=descriptor({'context':{'fingerprint':'f','inputs':{'board':{'sha256':'b'*64},'schematic':{'sha256':'c'*64}}}})
            page=root/'review.html';page.write_text('<html><script>window.REVIEW_CHECKLIST_CONFIG='+json.dumps(desc)+';</script></html>')
            srv=make_server(ReviewFiles(root,page),0,TaskStore(root/'tasks.sqlite3'))
            thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(srv.server_port)
            try:
                initial=json.load(urllib.request.urlopen(base+'/api/review-checklist'))
                self.assertEqual(initial['descriptor']['key'],desc['key'])
                body={'key':desc['key'],'expected_revision':0,'changes':{'notes':'saved'}}
                def post(token):
                    req=urllib.request.Request(base+'/api/review-checklist',data=json.dumps(body).encode(),headers={'Content-Type':'application/json','Origin':base,'X-Review-Token':token})
                    try:
                        response=urllib.request.urlopen(req);return response.status,json.load(response)
                    except urllib.error.HTTPError as error:return error.code,json.loads(error.read()) if error.code!=403 else {}
                self.assertEqual(post('wrong')[0],403)
                status,result=post(initial['csrf_token']);self.assertEqual(status,200);self.assertEqual(result['revision'],1)
                status,result=post(initial['csrf_token']);self.assertEqual(status,409);self.assertEqual(result['current']['value']['notes'],'saved')
                history=json.load(urllib.request.urlopen(base+'/api/review-activity'))
                self.assertEqual(history['total'],1);self.assertEqual(history['events'][0]['kind'],'checklist')
            finally:srv.shutdown();srv.server_close();thread.join()


class ReleaseStepsTest(unittest.TestCase):  # P8
    def test_steps_come_from_the_policy_or_a_neutral_default(self):
        from kicad_fusion.review import checklist
        default = checklist.schema()['steps']
        for word in ('JLCPCB', 'logo', 'QR', 'software binding'):
            self.assertFalse(any(word in step for step in default), word)
        own = checklist.schema({'release_steps': ['Check A', 'Check B']})
        self.assertEqual(own['steps'], ['Check A', 'Check B'])
        self.assertNotEqual(own['sha256'], checklist.schema()['sha256'])   # a new list is a new checklist
        with self.assertRaises(ValueError):
            checklist.schema({'release_steps': ['', 'x']})
