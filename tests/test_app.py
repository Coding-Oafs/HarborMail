import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path

from app import MailService, account_input, compose_input, make_server, UserError
from vault import Vault, protect


class FakeProvider:
    sent = []
    marked = []
    moved = []
    def __init__(self,account): self.account=account
    def sync(self):
        return [{'id':'live-test','account_id':self.account['id'],'folder':'inbox','sender':'Tester','sender_email':'sender@example.org','to':self.account['email'],'subject':'Test','snippet':'Hello','date':'2026-01-01T00:00:00+00:00','read':False,'starred':False,'has_attachments':True,'_uid':'7'}]
    def read(self,msg): return {'body':'Hello <script>this is text</script>','attachments':[{'id':'0','name':'a.txt','size':2,'type':'text/plain'}]}
    def mark(self,msg,**kw): self.marked.append(kw)
    def move(self,msg,folder): self.moved.append(folder)
    def send(self,payload,reply): self.sent.append((payload,reply))
    def attachment(self,msg,part): return ('a.txt','text/plain',b'hi')


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.vault=Vault(self.temp.name)
        self.service=MailService(self.vault,FakeProvider,start_worker=False)
        self.server=make_server(self.service)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.temp.cleanup()
    def api(self,path,body=None,method=None,authorized=True,headers=None):
        hdrs={'Content-Type':'application/json',**(headers or {})}
        if authorized: hdrs['X-Harbor-Token']=self.server.token
        req=urllib.request.Request(self.server.base_url+path,data=json.dumps(body).encode() if body is not None else None,headers=hdrs,method=method)
        with urllib.request.urlopen(req,timeout=4) as r:
            data=r.read()
            return json.loads(data) if 'application/json' in r.headers.get('Content-Type','') else data
    def test_vault_and_account_privacy(self):
        self.api('/api/accounts',{'provider':'icloud','email':'tester@example.org','password':'private-test-value'})
        state=self.api('/api/state')
        self.assertNotIn('private-test-value',json.dumps(state))
        self.assertNotIn('private-test-value'.encode(),self.vault.path.read_bytes())
        again=Vault(self.temp.name)
        self.assertEqual(next(iter(again.data['accounts'].values()))['password'],'private-test-value')
        self.assertEqual(protect(protect(b'roundtrip'),True),b'roundtrip')
    def test_auth_and_host_guard(self):
        for kwargs in ({'authorized':False},{'headers':{'Origin':'https://outside.example'}},{'headers':{'Host':'outside.example'}}):
            with self.assertRaises(urllib.error.HTTPError) as caught: self.api('/api/state',**kwargs)
            self.assertEqual(caught.exception.code,403)
            caught.exception.close()
    def test_local_ui_assets(self):
        for path,expected in [('/',b'Harbor Mail'),('/app.js',b'X-Harbor-Token'),('/styles.css',b'--')]:
            self.assertIn(expected,self.api(path,authorized=False))
    def test_demo_isolated(self):
        self.api('/api/demo',{'enabled':True})
        state=self.api('/api/state'); self.assertTrue(state['demo']); self.assertEqual(len(state['accounts']),4)
        msg=state['messages'][0]
        self.assertIn('body',self.api('/api/message?id='+msg['id']))
        self.api('/api/action',{'id':msg['id'],'action':'star','value':False})
        sent=len(FakeProvider.sent)
        result=self.api('/api/send',{'account_id':msg['account_id'],'to':'someone@example.org','subject':'Demo','body':'Hi'})
        self.assertIn('no email',result['warning']); self.assertEqual(len(FakeProvider.sent),sent)
        self.api('/api/demo',{'enabled':False}); self.assertEqual(self.api('/api/state')['messages'],[])
    def test_sync_read_action_send_attachment(self):
        self.api('/api/accounts',{'provider':'gmail','email':'test@example.org','auth':'password','password':'app-pass'})
        account=self.api('/api/state')['accounts'][0]
        self.service.sync_one(account['id'])
        state=self.api('/api/state'); self.assertEqual(state['accounts'][0]['status'],'connected')
        self.assertNotIn('_uid',state['messages'][0]); self.assertEqual(state['messages'][0]['id'],'live-test')
        detail=self.api('/api/message?id=live-test'); self.assertIn('<script>',detail['body'])
        self.api('/api/action',{'id':'live-test','action':'read','value':True})
        self.assertTrue(self.api('/api/state')['messages'][0]['read'])
        self.assertEqual(self.api('/api/attachment?id=live-test&part=0'),b'hi')
        self.api('/api/send',{'account_id':account['id'],'to':'reply@example.org','subject':'Re: Test','body':'Hello','reply_id':'live-test'})
        self.assertEqual(FakeProvider.sent[-1][1]['id'],'live-test')
        self.api('/api/action',{'id':'live-test','action':'move','value':'archive'})
        self.assertEqual(self.api('/api/state')['messages'],[])
        self.api('/api/accounts?id='+account['id'],method='DELETE')
        self.assertEqual(self.api('/api/state')['accounts'],[])
    def test_validation(self):
        with self.assertRaises(UserError): account_input({'provider':'proton','email':'mail@example.org','password':'pw','bridge_cert':'PRIVATE KEY'})
        with self.assertRaises(UserError): compose_input({'to':'invalid','body':'x'})
        with self.assertRaises(UserError): compose_input({'to':'a@example.org\nBcc: evil@example.org','body':'x'})
        with self.assertRaises(UserError): compose_input({'to':'a@example.org','attachments':[{'data':'!not-base64!'}]})


if __name__=='__main__': unittest.main()
