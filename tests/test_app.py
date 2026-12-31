import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app import MailService, account_input, compose_input, make_server, UserError
from vault import Vault, protect
from providers import ProviderAuthError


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
        for path,expected in [('/',b'Harbor Mail'),('/app.js',b'X-Harbor-Token'),('/styles.css',b'--'),('/smart.js',b'HarborSmart')]:
            self.assertIn(expected,self.api(path,authorized=False))
    def test_formatted_detail_boundary(self):
        self.api('/api/demo',{'enabled':True})
        self.service.demo_messages['demo-1']['html_raw'] = '<p>Hello</p><script>bad()</script><img src="https://example.test/pixel">'
        result = self.api('/api/message?id=demo-1')
        self.assertNotIn('html_raw', result)
        self.assertNotIn('inline_images', result)
        self.assertNotIn('script', result['html'])
        self.assertIn('data-harbor-remote-src', result['html'])
        self.assertEqual(result['remote_image_count'], 1)
        self.assertTrue(any(m.get('bulk') for m in self.api('/api/state')['messages']))
    def test_reader_does_not_wait_for_background_sync(self):
        self.api('/api/accounts',{'provider':'icloud','email':'tester@example.org','password':'fixture'})
        ident=self.api('/api/state')['accounts'][0]['id']
        self.service.sync_one(ident)
        entered,release=threading.Event(),threading.Event()
        class SlowSync(FakeProvider):
            def sync(self):
                entered.set(); release.wait(5)
                return super().sync()
        self.service.adapter_factory=SlowSync
        with ThreadPoolExecutor(max_workers=2) as pool:
            sync=pool.submit(self.service.sync_one,ident)
            try:
                self.assertTrue(entered.wait(2))
                reader=pool.submit(self.service.read_message,'live-test')
                self.assertIn('Hello',reader.result(timeout=2)['body'])
                self.assertFalse(sync.done())
            finally:
                release.set()
                sync.result(timeout=3)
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
        self.api('/api/accounts',{'provider':'gmail','email':'test@example.org','auth':'password','password':'abcd efgh ijkl mnop'})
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
    def test_gmail_reconnect_preserves_account_and_cache(self):
        self.api('/api/accounts',{'provider':'gmail','email':'test@example.org','password':'abcd efgh ijkl mnop'})
        account=self.api('/api/state')['accounts'][0]
        self.service.sync_one(account['id'])
        self.api('/api/accounts/reconnect',{'id':account['id'],'auth':'password','email':'different@example.org','password':'qrst\u00a0uvwx yzab cdef'})
        state=self.api('/api/state')
        self.assertEqual(len(state['accounts']),1)
        self.assertEqual(state['accounts'][0]['id'],account['id'])
        self.assertEqual(state['accounts'][0]['email'],'test@example.org')
        self.assertEqual(state['messages'][0]['id'],'live-test')
        self.assertNotIn('qrstuvwxyzabcdef',json.dumps(state))
        self.assertEqual(self.vault.data['accounts'][account['id']]['password'],'qrstuvwxyzabcdef')
        self.assertNotIn('_reconnect',self.vault.data['accounts'][account['id']])
    def test_auth_rejection_paused_until_manual_refresh_or_reconnect(self):
        calls=[]
        class Rejected(FakeProvider):
            def sync(self):
                calls.append('attempt')
                raise ProviderAuthError('Gmail requires reconnect.')
        self.service.adapter_factory=Rejected
        self.api('/api/accounts',{'provider':'gmail','email':'test@example.org','password':'abcdefghijklmnop'})
        id=self.api('/api/state')['accounts'][0]['id']
        self.service.sync_one(id);self.service.sync_one(id)
        self.assertEqual(len(calls),1)
        self.assertEqual(self.api('/api/state')['accounts'][0]['error'],'Gmail requires reconnect.')
        self.api('/api/sync',{});self.service.sync_one(id)
        self.assertEqual(len(calls),2)
        self.service.adapter_factory=FakeProvider
        self.api('/api/accounts/reconnect',{'id':id,'auth':'password','password':'qrstuvwxyzabcdef'})
        self.service.sync_one(id)
        self.assertEqual(self.api('/api/state')['accounts'][0]['status'],'connected')
    def test_gmail_reconnect_switches_to_oauth_only_after_consent(self):
        self.api('/api/accounts',{'provider':'gmail','email':'test@example.org','password':'abcdefghijklmnop'})
        id=self.api('/api/state')['accounts'][0]['id']
        self.service.sync_one(id)
        result=self.api('/api/accounts/reconnect',{'id':id,'auth':'oauth','client_id':'fixture','client_secret':'fixture-secret'})
        self.assertEqual(self.api('/api/state')['accounts'][0]['auth'],'password')
        self.assertEqual(self.vault.data['accounts'][id]['password'],'abcdefghijklmnop')
        with patch('oauth.form_post',return_value={'access_token':'fixture-access','refresh_token':'fixture-refresh','expires_in':3600}):
            self.assertTrue(self.service.auth.google_callback({'state':[result['pending_id']],'code':['fixture-code']}))
        state=self.api('/api/state')
        self.assertEqual(len(state['accounts']),1)
        self.assertEqual(state['accounts'][0]['id'],id)
        self.assertEqual(state['accounts'][0]['auth'],'oauth')
        self.assertEqual(state['messages'][0]['id'],'live-test')
        self.assertNotIn('password',self.vault.data['accounts'][id])
        self.assertNotIn('fixture-refresh',json.dumps(state))
    def test_job_retention(self):
        self.api('/api/accounts',{'provider':'icloud','email':'tester@example.org','password':'fixture'})
        ident=self.api('/api/state')['accounts'][0]['id']
        self.service.sync_one(ident)
        self.api('/api/job',dict(id='live-test',role='GIS analyst',stage='Interview',due='2027-01-10',notes='Prepare maps'))
        self.assertNotIn(b'Prepare maps',self.vault.path.read_bytes())
        other=MailService(Vault(self.temp.name),FakeProvider,start_worker=False)
        self.assertEqual(other.state()['jobs']['live-test']['notes'],'Prepare maps')
        self.vault.data['cache'][ident]=[]
        self.assertNotIn('_uid',self.api('/api/state')['jobs']['live-test']['summary'])
        self.api('/api/job',dict(id='live-test',stage='Offer'))
        self.assertEqual(self.service.state()['jobs']['live-test']['stage'],'Offer')
        self.api('/api/demo',{'enabled':True})
        samples=self.service.state()['jobs']
        self.assertEqual(set(samples),{'demo-9','demo-10'})
        self.assertNotIn('GIS analyst',json.dumps(samples))
        self.api('/api/demo',{'enabled':False})
        self.assertEqual(set(self.service.state()['jobs']),{'live-test'})
        self.service.remove_account(ident)
        self.assertEqual(self.service.state()['jobs'],{})

    def test_linked_jobs_and_concurrent_edits(self):
        self.service.set_demo(True)
        self.service.track_job(dict(id='demo-1',role='Maps / GIS',stage='Applied',notes='first'))
        initial=self.service.state()['jobs']['demo-1']['updated']
        self.service.track_job(dict(id='demo-2',role=' maps  / GIS ',stage='Interview',notes='second',due='2027-01-03'))
        jobs=self.service.state()['jobs']
        self.assertEqual(jobs['demo-1']['stage'],'Interview')
        self.assertEqual(jobs['demo-1']['notes'],'first')
        self.assertEqual(jobs['demo-1']['due'],'2027-01-03')
        with self.assertRaises(UserError):
            self.service.track_job(dict(id='demo-1',expected=initial,stage='Closed'))
        self.service.track_job(dict(id='demo-2',role='Maps / GIS',stage='Closed'))
        self.assertEqual(self.service.state()['jobs']['demo-1']['due'],'')
        self.service.track_job(dict(id='demo-1',stage='Remove'))
        self.assertIn('demo-2',self.service.state()['jobs'])
        self.service.set_demo(False)
        self.assertFalse(self.service.state()['jobs'])

    def test_private_phone(self):
        from phone import identity
        config=identity({'Self':{'DNSName':'pc.net.ts.net.','UserID':2},'User':{'2':{'LoginName':'demo@example.org'}},'BackendState':'Running'})
        self.server.mobile=config
        base=self.server.base_url
        self.server.base_url='https://'+config['host']
        headers={'Host':config['host'],'Tailscale-User-Login':config['login']}
        def remote(path,headers,token=True,body=None):
            hdr={'Content-Type':'application/json',**headers}
            if token: hdr['X-Harbor-Token']=self.server.token
            req=urllib.request.Request(base+path,headers=hdr,data=None if body is None else json.dumps(body).encode())
            with urllib.request.urlopen(req,timeout=3) as result: return result.read()
        self.assertIn(b'accounts',remote('/api/state',headers))
        self.assertIn(b'jobs.js',remote('/',headers,False))
        self.service.set_demo(True)
        remote('/api/job',{**headers,'Origin':self.server.base_url},True,dict(stage='Interview',id='demo-0'))
        for args in [('/api/state',headers,False),('/api/state',{**headers,'Host':'wrong'}),
                     ('/api/state',{**headers,'Tailscale-User-Login':'other'}),('/api/accounts',headers),
                     ('/api/job',headers,True,{}),('/api/job',{**headers,'Origin':'https://untrusted.test'},True,{})]:
            with self.assertRaises(urllib.error.HTTPError) as err: remote(*args)
            self.assertEqual(err.exception.code,403)
            err.exception.close()

    def test_validation(self):
        with self.assertRaises(UserError): account_input({'provider':'gmail','email':'mail@example.org','password':'regular-password'})
        with self.assertRaises(UserError): account_input({'provider':'proton','email':'mail@example.org','password':'pw','bridge_cert':'PRIVATE KEY'})
        with self.assertRaises(UserError): compose_input({'to':'invalid','body':'x'})
        with self.assertRaises(UserError): compose_input({'to':'a@example.org\nBcc: evil@example.org','body':'x'})
        with self.assertRaises(UserError): compose_input({'to':'a@example.org','attachments':[{'data':'!not-base64!'}]})


if __name__=='__main__': unittest.main()
