"""Harbor Mail: single-user Windows mail client bound to the loopback interface."""
import argparse
import base64
import copy
import datetime as dt
import email.utils
import json
import mimetypes
import os
import re
import secrets
import threading
import time
import urllib.parse
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from oauth import AuthManager, OAuthError, refresh
from vault import Vault
from providers import ProviderError, ProviderAuthError, normalize_gmail_app_password
from email_render import sanitize_email

ROOT = Path(__file__).resolve().parent
SYNC_INTERVAL = 45
ACCOUNT_PUBLIC = ('id','provider','email','label','auth','status','last_sync','error')
MESSAGE_PUBLIC = ('id','account_id','folder','sender','sender_email','to','subject','snippet','date','read','starred','has_attachments','important','bulk')
PROVIDERS = {'gmail':'Gmail','icloud':'iCloud','outlook':'Outlook','proton':'Proton Mail'}
MAX_API = 24 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 12 * 1024 * 1024


class UserError(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def summarize_error(exc):
    if isinstance(exc, (UserError, OAuthError, ProviderError)):
        return str(exc)[:300]
    if isinstance(exc, TimeoutError): return 'The mail server timed out. Check your connection and retry.'
    return 'The mail server request failed. Check your connection and account settings, then retry.'


def public_dict(value, keys):
    return {key:value[key] for key in keys if key in value}


def addresses(value, required=False):
    if isinstance(value, list): value = ', '.join(str(x) for x in value)
    value = str(value or '').strip()
    if '\n' in value or '\r' in value: raise UserError('Email addresses may not contain line breaks.')
    if not value and not required: return []
    parsed = [addr for _,addr in email.utils.getaddresses([value])]
    if not parsed or len(parsed)>50 or any(not re.fullmatch(r'[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+', addr) for addr in parsed):
        raise UserError('Enter valid email addresses separated by commas.')
    return parsed


def account_input(payload):
    provider = str(payload.get('provider',''))
    if provider not in PROVIDERS: raise UserError('Choose a supported email provider.')
    emails = addresses(payload.get('email'), True)
    if len(emails) != 1: raise UserError('Enter one mailbox email address.')
    address = emails[0]
    auth = 'oauth' if provider == 'outlook' or (provider == 'gmail' and payload.get('auth') == 'oauth') else 'password'
    account = {'id':uuid.uuid4().hex,'provider':provider,'email':address,'label':str(payload.get('label') or PROVIDERS[provider])[:60],'auth':auth}
    if auth == 'oauth':
        client_id = str(payload.get('client_id','')).strip()
        if not client_id or len(client_id)>300: raise UserError("Enter your OAuth application's client ID.")
        account['client_id'] = client_id
        if provider == 'gmail': account['client_secret'] = str(payload.get('client_secret','')).strip()
    else:
        password = str(payload.get('password') or '').strip()
        if provider == 'gmail':
            try: password = normalize_gmail_app_password(password)
            except ProviderAuthError as exc: raise UserError(str(exc)) from None
        if not password: raise UserError('Enter the app-specific or Bridge password, not your normal account password.')
        account['password'] = password
    if provider == 'icloud':
        account['imap_username'] = str(payload.get('imap_username') or '').strip()
    if provider == 'proton':
        for key,default in [('imap_port',1143),('smtp_port',1025)]:
            try: port = int(payload.get(key) or default)
            except ValueError: raise UserError('Bridge ports must be valid numbers.') from None
            if not 1<=port<=65535: raise UserError('Bridge ports must be between 1 and 65535.')
            account[key] = port
        mode = payload.get('bridge_mode','starttls')
        if mode not in ('starttls','ssl'): raise UserError('Select STARTTLS or SSL for Bridge.')
        account['bridge_mode'] = mode
        cert = str(payload.get('bridge_cert','')).strip()
        fingerprint = re.sub(r'[:\s]','',cert.removeprefix('SHA256:').removeprefix('sha256:'))
        if ('BEGIN CERTIFICATE' not in cert and not re.fullmatch(r'[0-9a-fA-F]{64}',fingerprint)) or 'PRIVATE KEY' in cert or len(cert)>25000:
            raise UserError('Paste the exported Bridge certificate (certificate only, never its private key).')
        account['bridge_cert'] = cert
        account['imap_username'] = str(payload.get('imap_username') or address).strip()
    return account


def compose_input(payload):
    result = {'to':addresses(payload.get('to'), True),'cc':addresses(payload.get('cc')),'subject':str(payload.get('subject','')),'body':str(payload.get('body','')),'attachments':[]}
    if len(result['subject'])>998 or '\r' in result['subject'] or '\n' in result['subject']:
        raise UserError('Enter a single-line subject shorter than 998 characters.')
    if len(result['body'])>1000000: raise UserError('The message body is too long.')
    total = 0
    attachments = payload.get('attachments') or []
    if not isinstance(attachments,list) or len(attachments)>10: raise UserError('Attach up to ten files.')
    for item in attachments:
        if not isinstance(item,dict): raise UserError('Invalid attachment.')
        name = str(item.get('name','attachment')).replace('\\','/').split('/')[-1]
        if not name or '\r' in name or '\n' in name: raise UserError('Invalid attachment name.')
        try: raw = base64.b64decode(str(item.get('data','')), validate=True)
        except Exception: raise UserError('Invalid attachment encoding.') from None
        total += len(raw)
        if total > MAX_ATTACHMENT_BYTES: raise UserError('Attachments must total 12 MB or less.')
        ctype = str(item.get('type') or 'application/octet-stream')
        if not re.fullmatch(r'[\w.+-]+/[\w.+-]+',ctype): ctype = 'application/octet-stream'
        result['attachments'].append({'name':name[:200],'type':ctype,'data':base64.b64encode(raw).decode()})
    return result


def demo_data():
    accounts = [{'id':'sample-'+p,'provider':p,'email':e,'label':l,'auth':'demo','status':'demo'} for p,e,l in [
        ('gmail','alex@example.com','Personal'),('icloud','alex.icloud@example.com','Family'),('outlook','alex.work@example.com','Work'),('proton','alex.private@example.com','Private')]]
    seeds = [
        ('outlook','Maya Chen','maya@example.com','Friday planning | quick check-in','Hi Alex,\n\nCould we confirm the priorities for Friday? I’ve put together a short outline for our planning session. Let me know what you would like to add.\n\nThanks,\nMaya',False,True),
        ('gmail','Coastline Studio','news@example.com','A little inspiration for your weekend','Here are a few ideas to make your weekend a little more creative.\n\nHave a wonderful weekend!',False,False),
        ('icloud','Sam Rivera','sam@example.com','Dinner this Sunday?','Hi! Are you free for dinner Sunday? We can try that new place near the park.',False,False),
        ('proton','Jordan Lee','jordan@example.com','Notes from our conversation','Thanks again for taking the time to chat. I’ll send the updated notes later this week.',True,True),
        ('outlook','Operations Team','ops@example.com','Weekly update','The weekly summary is ready. Please review it before our next meeting.',True,False),
        ('gmail','Lakeside Library','library@example.com','Your reservation is ready','Your book reservation is ready for pickup. We hope to see you soon!',True,False),
        ('icloud','Casey','casey@example.com','Photos from the weekend','It was so good seeing everyone! Let’s do it again soon.',True,False),
    ]
    seeds.extend([
        ('gmail','Trail Supply','orders@example.com','Order confirmation | Your receipt','Thanks for your order. Your receipt is ready.',False,False),
        ('outlook','Morgan Park','morgan@example.com','Action required: Confirm the meeting by Friday','Please confirm your availability by Friday afternoon.',False,False),
    ])
    seeds.extend([
        ('outlook','Riley Park','recruiting@example.com','Interview invitation | GIS Analyst','Please confirm your availability for a first interview.',False,False),
        ('gmail','Harbor Health','careers@example.org','We received your application for Data Analyst','Thank you for applying. We will follow up soon.',True,False)])
    messages = {}
    for i,(p,s,e,sub,b,read,star) in enumerate(seeds):
        item = {'id':'demo-'+str(i),'account_id':'sample-'+p,'folder':'inbox','sender':s,'sender_email':e,'to':next(a['email'] for a in accounts if a['provider']==p),'subject':sub,'snippet':b.replace('\n',' ')[:155],'body':b,'date':(dt.datetime.now(dt.timezone.utc)-dt.timedelta(hours=i*5+1)).isoformat(),'read':read,'starred':star,'has_attachments':False,'attachments':[]}
        item['important'] = i in (0, 8)
        item['bulk'] = i == 1
        if i == 1:
            item['html_raw'] = '<div style="font-family:Arial;background-color:#edf7f5;padding:24px;border-radius:12px"><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEgAAAAWCAIAAADsC02XAAAAQElEQVR42u3PMQ0AIAwAsNlAGz8vjjhxNAG8qMDEHpImNdBoY5boe5XIe0qEmJiYmJiYmJiYmJiYmJiYmNg/sQcbVK1ng/FcYwAAAABJRU5ErkJggg==" width="360" alt="Sample embedded color banner"><h1 style="color:#176967">A little weekend inspiration</h1><p>Here are a few ideas to make your weekend more creative.</p><table width="100%" cellpadding="12"><tr><td bgcolor="#ffffff"><b>01 · Make something</b><p>Try a new recipe or a short creative project.</p></td></tr><tr><td bgcolor="#ffffff"><b>02 · Get outside</b><p>Take the scenic route on your next walk.</p></td></tr></table><p>Have a wonderful weekend!</p></div>'
        messages[item['id']] = item
    return accounts,messages


class MailService:
    def __init__(self, vault, adapter_factory=None, start_worker=True):
        self.vault = vault
        if adapter_factory is None:
            from providers import create_adapter
            adapter_factory = create_adapter
        self.adapter_factory = adapter_factory
        self.status = {}
        self.account_locks = {}
        self.auth_locks = {}
        self.reader_limits = {}
        self.auth_paused = set()
        self.demo_jobs = {}
        self.demo_accounts,self.demo_messages = demo_data()
        self.seed_demo_jobs()
        self.auth = AuthManager(self.add_account)
        self.wake = threading.Event()
        self.finished = threading.Event()
        if start_worker:
            threading.Thread(target=self.worker,daemon=True).start()

    def add_account(self, account):
        account = copy.deepcopy(account)
        reconnect = account.pop('_reconnect', False)
        id = account['id']
        with self.lock_for(id), self.auth_lock_for(id):
            with self.vault.lock:
                accounts = self.vault.data['accounts']
                previous = accounts.get(id)
                if reconnect:
                    if not previous or previous['provider'] != 'gmail' or account['provider'] != 'gmail' or previous['email'].casefold() != account['email'].casefold():
                        raise UserError('The original Gmail account is no longer available. Add it again.')
                    if previous.get('last_sync'): account['last_sync'] = previous['last_sync']
                elif previous or any(a['email'].casefold()==account['email'].casefold() and a['provider']==account['provider'] for a in accounts.values()):
                    raise UserError('That account is already connected. Use Reconnect (Gmail) or remove it before re-authorizing.')
                accounts[id] = account
                self.vault.data['demo'] = False
                self.auth_paused.discard(id)
                self.status[id] = {'status':'connecting'}
                self.vault.save()
        self.wake.set()

    def reconnect_input(self, payload):
        """Retain account identity/cache after an explicit Gmail reauthorization."""
        id = str(payload.get('id', ''))
        with self.vault.lock:
            previous = self.vault.data['accounts'].get(id)
            if not previous or previous['provider'] != 'gmail':
                raise UserError('This Gmail account is no longer available.')
            account = account_input({**payload, 'provider':'gmail', 'email':previous['email'], 'label':payload.get('label') or previous['label']})
        account.update(id=id, _reconnect=True)
        return account

    def request_sync(self):
        """Explicit Refresh permits one new authentication attempt."""
        with self.vault.lock: self.auth_paused.clear()
        self.wake.set()

    def remove_account(self, id):
        with self.vault.lock:
            if id not in self.vault.data['accounts']: raise UserError('Account not found.')
            self.vault.data['accounts'].pop(id)
            self.vault.data['cache'].pop(id,None)
            self.status.pop(id,None)
            jobs = self.vault.data.get('jobs', {})
            for key in [k for k,v in jobs.items() if v['account_id']==id]:
                del jobs[key]
            self.auth_paused.discard(id)
            self.vault.save()

    def lock_for(self,id):
        with self.vault.lock:
            return self.account_locks.setdefault(id,threading.RLock())

    def auth_lock_for(self,id):
        with self.vault.lock:
            return self.auth_locks.setdefault(id,threading.RLock())

    def reader_limit_for(self,id):
        with self.vault.lock:
            return self.reader_limits.setdefault(id,threading.BoundedSemaphore(2))

    def adapter(self,id):
        # Only token refresh is serialized across readers and sync. Each adapter
        # uses its own provider connection; foreground reads must not wait on a
        # complete multi-folder sync, while writes remain serialized with sync.
        with self.auth_lock_for(id):
            with self.vault.lock:
                account = copy.deepcopy(self.vault.data['accounts'].get(id))
            if not account: raise UserError('Account has been removed.')
            if refresh(account):
                with self.vault.lock:
                    if id not in self.vault.data['accounts']: raise UserError('Account has been removed.')
                    self.vault.data['accounts'][id].update(account)
                    self.vault.save()
        return self.adapter_factory(account)

    def sync_one(self,id):
        with self.lock_for(id):
            with self.vault.lock:
                if id not in self.vault.data['accounts'] or id in self.auth_paused: return
                self.status[id] = {**self.status.get(id,{}),'status':'syncing','error':''}
            try:
                result = self.adapter(id).sync()
                stamped = now()
                with self.vault.lock:
                    if id not in self.vault.data['accounts']: return
                    self.vault.data['cache'][id] = result
                    self.vault.data['accounts'][id]['last_sync'] = stamped
                    self.status[id] = {'status':'connected','last_sync':stamped,'error':''}
                    self.vault.save()
            except Exception as exc:
                with self.vault.lock:
                    if id in self.vault.data['accounts']:
                        # A rejected password should not be tried every 45 seconds.
                        # Wait for explicit Refresh or Reconnect, rather than
                        # repeatedly triggering the provider's security controls.
                        if isinstance(exc, ProviderAuthError): self.auth_paused.add(id)
                        self.status[id] = {**self.status.get(id,{}),'status':'error','error':summarize_error(exc)}

    def worker(self):
        while not self.finished.is_set():
            self.wake.clear()
            with self.vault.lock: ids = list(self.vault.data['accounts'])
            if ids:
                with ThreadPoolExecutor(max_workers=4) as pool: list(pool.map(self.sync_one,ids))
            self.wake.wait(SYNC_INTERVAL)

    def state(self):
        with self.vault.lock:
            if self.vault.data['demo']:
                accounts = self.demo_accounts
                messages = list(self.demo_messages.values())
            else:
                accounts = [{**a,**self.status.get(a['id'],{'status':'waiting'})} for a in self.vault.data['accounts'].values()]
                messages = [m for items in self.vault.data['cache'].values() for m in items]
            jobs = self.demo_jobs if self.vault.data['demo'] else self.vault.data.get('jobs', {})
            return {'jobs':copy.deepcopy(jobs),'accounts':[public_dict(a,ACCOUNT_PUBLIC) for a in accounts],'messages':[public_dict(m,MESSAGE_PUBLIC) for m in sorted(messages,key=lambda m:m.get('date',''),reverse=True)],'demo':self.vault.data['demo'],'last_sync':max((a.get('last_sync','') for a in accounts),default='')}

    def track_job(self, body):
        ident = str(body.get('id',''))
        stage = body.get('stage')
        if stage not in ('Applied','Recruiter','Interview','Offer','Closed','Ignore','Remove'):
            raise UserError('Choose a valid job stage.')
        due = str(body.get('due') or '')
        if due:
            try: due = dt.date.fromisoformat(due).isoformat()
            except ValueError: raise UserError('Choose a valid follow-up date.') from None
        with self.vault.lock:
            demo = self.vault.data['demo']
            jobs = self.demo_jobs if demo else self.vault.data.setdefault('jobs',{})
            previous = jobs.get(ident)
            if 'expected' in body and body['expected'] != (previous or {}).get('updated',''):
                raise UserError('This entry changed on another device. Reopen it to see the latest details.')
            version = uuid.uuid4().hex
            if previous is None:
                msg = self.find(ident)
            else:
                msg = previous['summary']
            if stage=='Remove':
                jobs.pop(ident,None)
            else:
                # Named applications share stage and due date. Notes stay with each message.
                role = ' '.join(str(body.get('role') or '').split())[:150]
                if stage == 'Ignore': role = ''
                if stage == 'Closed': due = ''
                if role:
                    for entry in jobs.values():
                        if entry['stage']!='Ignore' and ' '.join(entry['role'].split()).lower()==role.lower():
                            entry.update(stage=stage,due=due,role=role,updated=version)
                jobs[ident] = {'updated':version,'account_id':msg['account_id'], 'summary':public_dict(msg,MESSAGE_PUBLIC),
                    'stage':stage, 'due':due if stage not in ('Ignore','Closed') else '',
                    'role':role, 'notes':str(body.get('notes') or '')[:2000]}
            if not demo: self.vault.save()

    def seed_demo_jobs(self):
        self.demo_jobs = {}
        for index,role,stage,offset in [(9,'Greenway / GIS Analyst','Interview',0),(10,'Harbor Health / Data Analyst','Applied',3)]:
            m = self.demo_messages.get('demo-'+str(index))
            if m:
                self.demo_jobs[m['id']] = dict(account_id=m['account_id'],summary=public_dict(m,MESSAGE_PUBLIC),
                    stage=stage,role=role,due=(dt.date.today()+dt.timedelta(days=offset)).isoformat(),notes='')

    def set_demo(self,value):
        with self.vault.lock:
            self.vault.data['demo'] = bool(value)
            if value:
                self.demo_accounts,self.demo_messages = demo_data()
                self.seed_demo_jobs()
            self.vault.save()

    def find(self,id):
        with self.vault.lock:
            if self.vault.data['demo']:
                msg = self.demo_messages.get(id)
            else:
                msg = next((m for items in self.vault.data['cache'].values() for m in items if m['id']==id),None)
            if not msg: raise UserError('Message not found. Refresh the inbox.')
            return copy.deepcopy(msg)

    def read_message(self,id):
        msg = self.find(id)
        if id.startswith('demo-'):
            detail = msg
        else:
            account_id = msg['account_id']
            gate = self.reader_limit_for(account_id)
            if not gate.acquire(timeout=8):
                raise ProviderError('This mailbox is busy loading other messages. Please retry in a moment.')
            try:
                with self.vault.lock:
                    if account_id in self.auth_paused:
                        raise ProviderAuthError('This account needs attention. Refresh or reconnect it before loading messages.')
                detail = self.adapter(account_id).read(msg)
                with self.vault.lock:
                    if account_id not in self.vault.data['accounts'] or self.vault.data['demo']:
                        raise UserError('This message is no longer in the active workspace.')
            finally:
                gate.release()
        raw = detail.pop('html_raw', '')
        images = detail.pop('inline_images', {})
        detail['html'], detail['remote_image_count'] = sanitize_email(raw, images)
        return {**public_dict(msg,MESSAGE_PUBLIC),**detail}

    def action(self,id,action,value):
        msg = self.find(id)
        if action not in ('read','star','move'): raise UserError('Unknown action.')
        if action=='move' and value not in ('inbox','archive','trash'): raise UserError('Invalid folder.')
        if action in ('read','star') and not isinstance(value,bool): raise UserError('Invalid flag.')
        field = {'read':'read','star':'starred','move':'folder'}[action]
        if id.startswith('demo-'):
            with self.vault.lock: self.demo_messages[id][field] = value
            return
        account_id = msg['account_id']
        with self.lock_for(account_id):
            adapter = self.adapter(account_id)
            if action=='move': adapter.move(msg,value)
            elif action=='read': adapter.mark(msg,read=value)
            else: adapter.mark(msg,starred=value)
            with self.vault.lock:
                # Moving changes server identity; remove old UID immediately and refresh.
                items = self.vault.data['cache'].get(account_id,[])
                if action=='move': self.vault.data['cache'][account_id] = [m for m in items if m['id']!=id]
                else:
                    for item in items:
                        if item['id']==id: item[field]=value
                if account_id in self.vault.data['accounts']: self.vault.save()
        self.wake.set()

    def send(self,payload):
        message = compose_input(payload)
        account_id = str(payload.get('account_id',''))
        with self.vault.lock: demo = self.vault.data['demo']
        if demo:
            account = next((a for a in self.demo_accounts if a['id']==account_id),None)
            if not account: raise UserError('Select a sample sender.')
            id = 'demo-'+uuid.uuid4().hex
            with self.vault.lock:
                self.demo_messages[id] = {'id':id,'account_id':account_id,'folder':'sent','sender':account['email'],'sender_email':account['email'],'to':', '.join(message['to']),'subject':message['subject'],'snippet':message['body'][:150],'body':message['body'],'date':now(),'read':True,'starred':False,'has_attachments':False,'attachments':[]}
            return 'Sample message saved; no email was delivered.'
        reply = self.find(str(payload['reply_id'])) if payload.get('reply_id') else None
        if reply and reply['account_id']!=account_id: raise UserError('Reply from the original receiving account.')
        with self.lock_for(account_id):
            adapter = self.adapter(account_id)
            warning = adapter.send(message,reply)
        self.wake.set()
        return warning

    def attachment(self,id,part):
        msg = self.find(id)
        if id.startswith('demo-'): raise UserError('Sample messages have no attachments.')
        with self.lock_for(msg['account_id']):
            return self.adapter(msg['account_id']).attachment(msg,part)


class Handler(BaseHTTPRequestHandler):
    server_version = 'HarborMail'
    sys_version = ''

    def log_message(self,*args): pass  # Avoid logging mail IDs, OAuth codes, or request paths.

    def headers_common(self):
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    def respond(self,status,body,ctype='application/json; charset=utf-8',extra=None):
        if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.headers_common()
        self.send_header('Content-Type',ctype)
        self.send_header('Content-Length',str(len(body)))
        for key,value in (extra or {}).items(): self.send_header(key,value)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try: length=int(self.headers.get('Content-Length',0))
        except ValueError: raise UserError('Invalid request.') from None
        if not 0<length<=MAX_API: raise UserError('Request is empty or too large.')
        if not self.headers.get('Content-Type','').startswith('application/json'): raise UserError('Expected JSON input.')
        try: result=json.loads(self.rfile.read(length))
        except Exception: raise UserError('Invalid JSON.') from None
        if not isinstance(result,dict): raise UserError('Invalid request.')
        return result

    def route(self,method):
        service=self.server.service
        parsed=urllib.parse.urlsplit(self.path)
        path,query=parsed.path,urllib.parse.parse_qs(parsed.query)
        param=lambda name: query.get(name,[''])[0]
        remote = getattr(self.server,'mobile',None)
        if remote:
            if (self.headers.get_all('Host') != [remote['host']] or
                self.headers.get_all('Tailscale-User-Login') != [remote['login']]):
                return self.respond(403,{'error':'Private device access denied.'})
            if path.startswith('/api/') and (method,path) not in {
                ('GET','/api/state'),('GET','/api/message'),('GET','/api/attachment'),
                ('POST','/api/job'),('POST','/api/send'),('POST','/api/action'),('POST','/api/sync')}:
                return self.respond(403,{'error':'Manage accounts on the desktop.'})
            if path.startswith('/oauth/'): return self.respond(403,{'error':'Desktop only.'})
        elif self.headers.get('Host')!=self.server.host_header:
            return self.respond(403,{'error':'Invalid local host.'})
        if path=='/oauth/google' and method=='GET':
            ok=service.auth.google_callback(query)
            page='<html><meta charset="utf-8"><title>Harbor Mail</title><body><h2>'+('Connected to Harbor Mail' if ok else 'Authorization did not complete')+'</h2><p>Return to Harbor Mail to continue. You can close this tab.</p></body></html>'
            return self.respond(200,page.encode(),'text/html; charset=utf-8')
        if not path.startswith('/api/'):
            if method!='GET': return self.respond(405,{'error':'Method not allowed.'})
            files={'/':'index.html','/index.html':'index.html','/styles.css':'styles.css','/app.js':'app.js','/smart.js':'smart.js','/jobs.js':'jobs.js','/organize.js':'organize.js','/icon.png':'icon.png','/mail.webmanifest':'mail.webmanifest'}
            if path not in files: return self.respond(404,{'error':'Not found.'})
            file=ROOT/'static'/files[path]
            mime = {'.webmanifest':'application/manifest+json','.js':'text/javascript'}.get(file.suffix) or mimetypes.guess_type(file)[0] or 'application/octet-stream'
            return self.respond(200,file.read_bytes(),mime)
        if not secrets.compare_digest(self.headers.get('X-Harbor-Token',''), self.server.token):
            return self.respond(403,{'error':'Open Harbor Mail from its local launcher again.'})
        origin=self.headers.get('Origin')
        if remote and method!='GET' and not origin: return self.respond(403,{'error':'Missing origin.'})
        if origin and origin!=self.server.base_url: return self.respond(403,{'error':'Invalid origin.'})
        if method=='GET':
            if path=='/api/state': return self.respond(200,service.state())
            if path=='/api/auth-status': return self.respond(200,service.auth.status(param('id')))
            if path=='/api/message': return self.respond(200,service.read_message(param('id')))
            if path=='/api/attachment':
                filename,ctype,data=service.attachment(param('id'),param('part'))
                encoded=urllib.parse.quote(str(filename).replace('\\','/').split('/')[-1],safe='')
                # Always download, never render arbitrary email attachments in origin.
                return self.respond(200,data,'application/octet-stream',{'Content-Disposition':"attachment; filename*=UTF-8''"+encoded})
        elif method=='DELETE' and path=='/api/accounts':
            service.remove_account(param('id'))
            return self.respond(200,{'ok':True})
        elif method=='POST':
            body=self.read_json()
            if path=='/api/job': service.track_job(body)
            elif path in ('/api/accounts','/api/accounts/reconnect'):
                account=service.reconnect_input(body) if path.endswith('/reconnect') else account_input(body)
                if account['auth']=='oauth': return self.respond(200,service.auth.begin(account,self.server.base_url))
                service.add_account(account)
            elif path=='/api/sync': service.request_sync()
            elif path=='/api/demo': service.set_demo(body.get('enabled'))
            elif path=='/api/action': service.action(str(body.get('id','')),body.get('action'),body.get('value'))
            elif path=='/api/send': return self.respond(200,{'ok':True,'warning':service.send(body)})
            else: return self.respond(404,{'error':'Not found.'})
            return self.respond(200,{'ok':True})
        return self.respond(404,{'error':'Not found.'})

    def handle_route(self,method):
        try: self.route(method)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as exc:
            try: self.respond(400 if isinstance(exc,UserError) else 502,{'error':summarize_error(exc)})
            except (BrokenPipeError,ConnectionResetError): pass

    def do_GET(self): self.handle_route('GET')
    def do_POST(self): self.handle_route('POST')
    def do_DELETE(self): self.handle_route('DELETE')


def make_server(service,port=0):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.service=service
    server.token=secrets.token_urlsafe(32)
    server.host_header=f'127.0.0.1:{server.server_port}'
    server.base_url='http://'+server.host_header
    return server


def main():
    parser=argparse.ArgumentParser(description='Harbor Mail local desktop client')
    parser.add_argument('--data-dir',default=str(ROOT/'.maildata'))
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--phone',action='store_true')
    parser.add_argument('--remember-phone',action='store_true')
    args=parser.parse_args()
    try:
        vault=Vault(args.data_dir)
        # Hold an OS file lock so two processes cannot corrupt one vault.
        import msvcrt
        lockfile=open(Path(args.data_dir)/'instance.lock','a+b')
        lockfile.seek(0)
        try: msvcrt.locking(lockfile.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: raise RuntimeError('Harbor Mail is already running with this vault.') from None
        service=MailService(vault)
        server=make_server(service,args.port)
        url=server.base_url+'/#token='+server.token
        print('Harbor Mail is running. Keep this window open to receive new messages.',flush=True)
        print('Open this local address in your browser:',url,flush=True)
        if not args.no_browser: threading.Thread(target=webbrowser.open,args=(url,),daemon=True).start()
        gateway = None
        if args.phone:
            from phone import start_phone
            try: gateway = start_phone(service,make_server,args.remember_phone)
            except Exception as exc: print('Phone mode unavailable:',exc,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally:
            service.finished.set()
            service.wake.set()
            if gateway: gateway.join(timeout=12)
            server.server_close()
            lockfile.close()
    except Exception as exc:
        print('Harbor Mail could not start:',str(exc))
        return 1
    return 0


if __name__=='__main__': raise SystemExit(main())
