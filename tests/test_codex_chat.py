"""Project-local chat ownership, native session paths and HTTP execution boundaries."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
import io
from unittest.mock import patch

from kicad_fusion.review.codex_chat import ChatService,CodexProvider,ChatBusy,configured
from kicad_fusion.review.server import ReviewFiles,make_server
from kicad_fusion.review.tasks import TaskStore


class FakeProvider:
    name='codex';title='Codex';sandbox='read-only'
    def __init__(self):self.calls=[];self.release=threading.Event();self.release.set()
    def run(self,text,session,emit,cancel):
        self.calls.append((text,session));session=session or str(uuid.uuid4());emit('session',session)
        while not self.release.wait(.01):
            if cancel.is_set():raise InterruptedError('Stopped')
        if text=='fail':raise RuntimeError('Provider failure')
        emit('assistant','Reply: '+text);return session


def finished(service):
    deadline=time.monotonic()+5
    while service.running and time.monotonic()<deadline:time.sleep(.01)
    if service.running:raise AssertionError('Chat worker did not finish')


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.provider=FakeProvider()
        self.service=ChatService(self.root/'chat.sqlite3',[self.provider]);self.addCleanup(self.service.close)

    def test_followup_and_restart_preserve_owned_session_and_text(self):
        self.service.send('codex','hello');finished(self.service)
        session=self.service.status('codex')['session']
        self.service.send('codex','again');finished(self.service)
        self.assertEqual(self.provider.calls[1],('again',session))
        self.service.close();other=ChatService(self.root/'chat.sqlite3',[FakeProvider()]);self.addCleanup(other.close)
        self.assertEqual(other.status('codex')['session'],session)
        self.assertEqual([m['text'] for m in other.status('codex')['messages']],['hello','Reply: hello','again','Reply: again'])

    def test_project_histories_do_not_mix(self):
        other=ChatService(self.root/'another-project/chat.sqlite3',[FakeProvider()]);self.addCleanup(other.close)
        self.service.send('codex','project one');finished(self.service)
        self.assertEqual(other.status('codex')['messages'],[])
        self.assertIsNone(other.status('codex')['session'])

    def test_selected_provider_survives_restart_but_not_another_project(self):
        self.service.close();second=FakeProvider();second.name='second'
        self.service=ChatService(self.root/'chat.sqlite3',[self.provider,second]);self.addCleanup(self.service.close)
        self.service.select_provider('second')
        self.assertEqual(self.service.selected_provider(),'second')
        self.assertEqual(self.provider.calls,[])
        self.service.close()
        reopened=ChatService(self.root/'chat.sqlite3',[self.provider,second]);self.addCleanup(reopened.close)
        self.assertEqual(reopened.selected_provider(),'second')
        other=ChatService(self.root/'other/chat.sqlite3',[self.provider,second]);self.addCleanup(other.close)
        self.assertEqual(other.selected_provider(),'codex')
        reopened.close()
        removed=ChatService(self.root/'chat.sqlite3',[self.provider]);self.addCleanup(removed.close)
        self.assertEqual(removed.selected_provider(),'codex')
        with self.assertRaises(ValueError):removed.select_provider('unknown')

    def test_providers_do_not_share_session_or_history(self):
        self.service.close();claude=FakeProvider();claude.name='claude';claude.title='Claude'
        self.service=ChatService(self.root/'chat.sqlite3',[self.provider,claude]);self.addCleanup(self.service.close)
        self.service.send('codex','one');finished(self.service)
        self.service.send('claude','two');finished(self.service)
        self.assertNotEqual(self.service.status('codex')['session'],self.service.status('claude')['session'])
        self.assertEqual([m['text'] for m in self.service.status('claude')['messages']],['two','Reply: two'])

    def test_busy_cancel_and_failure_remain_visible(self):
        self.provider.release.clear();self.service.send('codex','wait')
        with self.assertRaises(ChatBusy):self.service.send('codex','overlap')
        with self.assertRaises(ChatBusy):self.service.reset('codex')
        self.service.stop('codex');finished(self.service)
        self.assertEqual(self.service.status('codex')['state'],'stopped')
        self.provider.release.set();self.service.send('codex','fail');finished(self.service)
        self.assertEqual(self.service.status('codex')['state'],'failed')
        self.assertIn('Provider failure',self.service.status('codex')['error'])

    def test_new_conversation_retains_previous_transcript(self):
        self.service.send('codex','keep this');finished(self.service);self.service.reset('codex')
        state=self.service.status('codex');self.assertIsNone(state['session'])
        self.assertIn('keep this',[m['text'] for m in state['messages']])

    def test_storage_has_one_server_owner(self):
        with self.assertRaisesRegex(ValueError,'already owned'):ChatService(self.root/'chat.sqlite3',[FakeProvider()])

    def test_config_keeps_transcripts_and_native_state_under_project(self):
        for key in ('storage','codex_state'):
            cfg=dict(schema_version=1,workspace=str(self.root),command=['codex'])
            cfg[key]='../outside'
            (self.root/'review-chat.json').write_text(json.dumps(cfg))
            with self.assertRaises(ValueError):configured(self.root)
        cfg=dict(schema_version=1,workspace=str(self.root),command=['codex'])
        (self.root/'review-chat.json').write_text(json.dumps(cfg))
        service=configured(self.root);self.addCleanup(service.close)
        self.assertEqual(service.path,self.root/'review/chat.sqlite3')
        self.assertEqual(service.providers['codex'].state_home,self.root/'review/chat/codex')

    def test_native_command_has_explicit_storage_and_no_shell_or_bypass(self):
        provider=CodexProvider(['codex'],self.root,state_home=self.root/'project-state')
        args=provider.argv(None)
        self.assertIn('read-only',args);self.assertIn('approval_policy="never"',args)
        self.assertIn('cli_auth_credentials_store="keyring"',args)
        self.assertIn('sqlite_home='+json.dumps(str(self.root/'project-state/sqlite')),args)
        self.assertEqual(args[-1],'-')
        self.assertNotIn('--last',args);self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',args)
        with self.assertRaises(ValueError):provider.argv('--last')
        with self.assertRaises(ValueError):CodexProvider(['codex'],self.root,sandbox='danger-full-access',state_home=self.root/'state')
        with self.assertRaisesRegex(ValueError,'explicit project-local'):CodexProvider(['codex'],self.root)

    def test_native_resume_keeps_sandbox_and_project_and_receives_images(self):
        provider=CodexProvider(['codex'],self.root,sandbox='workspace-write',state_home=self.root/'state',project_root=self.root,windows_sandbox='mxc')
        session=str(uuid.uuid4());path=self.root/'screen shot.png'
        for own_session in (None,session):
            args=provider.argv(own_session,[path])
            self.assertLess(args.index('exec'),args.index('--sandbox'))
            self.assertEqual(args[args.index('--add-dir')+1],str(self.root))
            self.assertIn('windows.sandbox="mxc"',args)
            self.assertEqual(args[args.index('--image')+1],str(path))
        self.assertLess(args.index('--sandbox'),args.index('resume'))

    def test_screenshot_is_delivered_and_persisted_separately_from_text(self):
        import base64
        from kicad_fusion.review.codex_chat import save_upload
        class ImageProvider(FakeProvider):
            supports_images=True
            def run(self,text,session,emit,cancel,images=()):
                self.images=list(images)
                return super().run(text,session,emit,cancel)
        provider=ImageProvider();self.service.close()
        self.service=ChatService(self.root/'chat.sqlite3',[provider]);self.addCleanup(self.service.close)
        record=save_upload(self.root,'screen.png',base64.b64encode(b'\x89PNG\r\n\x1a\nimage').decode())
        reference={k:record[k] for k in ('path','sha256')}
        self.service.send('codex','',[reference]);finished(self.service)
        self.assertEqual(provider.images,[Path(record['path'])])
        self.assertEqual(self.service.status('codex')['messages'][0]['images'],[reference])
        Path(record['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'changed'):self.service.send('codex','again',[reference])

    def test_child_uses_project_home_without_changing_host_environment(self):
        session=str(uuid.uuid4());home=self.root/'native-state'
        class Process:
            stdin=io.StringIO()
            stdout=io.StringIO(json.dumps(dict(type='thread.started',thread_id=session))+'\n'+json.dumps(dict(type='turn.completed'))+'\n')
            stderr=io.StringIO();pid=123
            def poll(self):return 0
            def wait(self,timeout=None):return 0
        provider=CodexProvider(['codex'],self.root,state_home=home)
        events=[]
        with patch.dict(os.environ,{'CODEX_HOME':'host-profile','CODEX_SQLITE_HOME':'host-index'}):
            with patch('kicad_fusion.review.chat_runtime.prepare',return_value=self.root/'machine-runtime'), patch('kicad_fusion.review.codex_chat.subprocess.Popen',return_value=Process()) as spawn:
                self.assertEqual(provider.run('hello',None,lambda *x:events.append(x),threading.Event()),session)
                child=spawn.call_args.kwargs
                self.assertEqual(child['env']['CODEX_HOME'],str(self.root/'machine-runtime'))
                self.assertEqual(child['env']['CODEX_SQLITE_HOME'],str(home/'sqlite'))
                self.assertFalse(child['shell'])
            self.assertEqual(os.environ['CODEX_HOME'],'host-profile')
            self.assertEqual(os.environ['CODEX_SQLITE_HOME'],'host-index')


class ChatHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.page=self.root/'review.html';self.page.write_text('<html><body>Review</body></html>')
        self.provider=FakeProvider();self.chat=ChatService(self.root/'chat.sqlite3',[self.provider])
        self.server=make_server(ReviewFiles(self.root,self.page),0,TaskStore(self.root/'tasks.sqlite3'),chat_service=self.chat)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(self.url+'/api/agent-chat?provider=codex') as response:self.state=json.load(response)

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()

    def post(self,extra=None,origin=None,token=None):
        data=dict(provider='codex',page=self.state['page'],page_sha256=self.state['page_sha256'],message='hello')
        data.update(extra or {})
        req=urllib.request.Request(self.url+'/api/agent-chat/send',data=json.dumps(data).encode(),headers={
            'Content-Type':'application/json','Origin':origin or self.url,'X-Review-Token':token or self.state['csrf_token']})
        try:
            with urllib.request.urlopen(req) as response:return response.status,json.load(response)
        except urllib.error.HTTPError as error:return error.code,error.read()

    def test_http_turn_is_persisted_without_mutating_frozen_review(self):
        before=self.page.read_bytes();self.assertEqual(self.post()[0],200);finished(self.chat)
        with urllib.request.urlopen(self.url+'/api/agent-chat?provider=codex') as response:state=json.load(response)
        self.assertEqual(state['conversation']['messages'][-1]['text'],'Reply: hello')
        self.assertEqual(self.page.read_bytes(),before)

    def test_foreign_origin_bad_token_unknown_provider_and_paths_are_refused(self):
        self.assertEqual(self.post(origin='https://example.com')[0],403)
        self.assertEqual(self.post(token='wrong')[0],403)
        self.assertEqual(self.post({'provider':'unknown'})[0],400)
        self.assertEqual(self.post({'command':['malicious']})[0],400)
        self.assertEqual(self.post({'page':'missing','page_sha256':None})[0],409)
        self.assertEqual(self.post({'page_sha256':'stale'})[0],409)
        self.assertEqual(self.post({'images':[{'path':str(self.page),'sha256':'wrong'}]})[0],400)
        self.assertEqual(self.post({'images':'not-a-list'})[0],400)
        self.assertEqual(self.provider.calls,[])


if __name__=='__main__':unittest.main()
