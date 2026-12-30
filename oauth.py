"""Local-only OAuth flows: Google desktop PKCE and Microsoft device login."""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

GOOGLE_TOKEN = 'https://oauth2.googleapis.com/token'
MS_BASE = 'https://login.microsoftonline.com/common/oauth2/v2.0/'
MS_SCOPE = 'offline_access https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/Mail.Send https://graph.microsoft.com/User.Read'


class OAuthError(Exception):
    pass


class OAuthResponseError(OAuthError):
    def __init__(self, code):
        self.code = code
        super().__init__('Authorization was rejected. Check the app registration, permissions and consent.')


def form_post(url, fields):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), headers={'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            code = json.loads(exc.read(65536)).get('error','authorization_error')
        except Exception:
            code = 'authorization_error'
        raise OAuthResponseError(code) from None
    except (OSError, urllib.error.URLError):
        raise OAuthError('Unable to contact the authorization provider. Check your internet connection.') from None


def apply_token(account, result):
    account['access_token'] = result['access_token']
    account['expires_at'] = time.time() + int(result.get('expires_in', 3600))
    if result.get('refresh_token'):
        account['refresh_token'] = result['refresh_token']
    if not account.get('refresh_token'):
        raise OAuthError('No refresh token was issued. Re-authorize with offline access.')


def refresh(account):
    if account.get('auth') != 'oauth' or account.get('expires_at', 0) > time.time() + 120:
        return False
    fields = {'client_id':account['client_id'],'refresh_token':account.get('refresh_token',''),'grant_type':'refresh_token'}
    if account['provider'] == 'gmail':
        if account.get('client_secret'): fields['client_secret'] = account['client_secret']
        url = GOOGLE_TOKEN
    else:
        fields['scope'] = MS_SCOPE
        url = MS_BASE + 'token'
    apply_token(account, form_post(url, fields))
    return True


class AuthManager:
    def __init__(self, on_success):
        self.pending = {}
        self.lock = threading.RLock()
        self.on_success = on_success

    def begin(self, account, base_url):
        pending_id = secrets.token_urlsafe(24)
        entry = {'status':'pending','account':account,'expires':time.time()+900}
        if account['provider'] == 'gmail':
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            redirect = base_url + '/oauth/google'
            entry.update(verifier=verifier, redirect=redirect)
            query = urllib.parse.urlencode({'client_id':account['client_id'],'redirect_uri':redirect,'response_type':'code','scope':'https://mail.google.com/','state':pending_id,'code_challenge':challenge,'code_challenge_method':'S256','access_type':'offline','prompt':'consent','login_hint':account['email']})
            with self.lock: self.pending[pending_id] = entry
            return {'pending_id':pending_id,'authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?' + query}
        result = form_post(MS_BASE+'devicecode', {'client_id':account['client_id'],'scope':MS_SCOPE})
        entry.update(expires=time.time()+int(result['expires_in']))
        with self.lock: self.pending[pending_id] = entry
        threading.Thread(target=self._device_poll, args=(pending_id,result), daemon=True).start()
        return {'pending_id':pending_id,'verification_uri':result['verification_uri'],'user_code':result['user_code'],'message':'Use this code on Microsoft’s sign-in page.'}

    def complete(self, pending_id, result):
        with self.lock:
            entry = self.pending.get(pending_id)
            if not entry or entry['status'] not in ('pending','processing') or time.time() > entry['expires']:
                return False
            entry['status'] = 'processing'
        try:
            account = entry['account']
            apply_token(account, result)
            if account['provider'] == 'outlook':
                req = urllib.request.Request('https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName', headers={'Authorization':'Bearer '+account['access_token'],'Accept':'application/json'})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    profile = json.load(resp)
                addresses = [str(profile.get(k) or '').casefold() for k in ('mail','userPrincipalName')]
                if account['email'].casefold() not in addresses:
                    raise OAuthError('Signed-in Microsoft mailbox does not match the email address you entered.')
            self.on_success(account)
            with self.lock: entry.update(status='success', account={})
            return True
        except Exception as exc:
            self.fail(pending_id, str(exc) if isinstance(exc, OAuthError) else 'Authorization could not be completed. Try again.')
            return False

    def fail(self, pending_id, message):
        with self.lock:
            if pending_id in self.pending: self.pending[pending_id].update(status='error',error=message,account={})

    def google_callback(self, query):
        pending_id = query.get('state',[''])[0]
        with self.lock:
            entry = self.pending.get(pending_id)
            if not entry or entry['status'] != 'pending' or time.time() > entry['expires'] or entry.get('account',{}).get('provider') != 'gmail':
                return False
            entry['status'] = 'processing'
        code = query.get('code',[''])[0]
        if not code:
            self.fail(pending_id,'Google sign-in was canceled or declined.')
            return False
        try:
            account = entry['account']
            fields = {'client_id':account['client_id'],'code':code,'code_verifier':entry['verifier'],'redirect_uri':entry['redirect'],'grant_type':'authorization_code'}
            if account.get('client_secret'): fields['client_secret'] = account['client_secret']
            return self.complete(pending_id, form_post(GOOGLE_TOKEN,fields))
        except OAuthError as exc:
            self.fail(pending_id,str(exc))
            return False

    def _device_poll(self, pending_id, result):
        delay = int(result.get('interval',5))
        while True:
            time.sleep(delay)
            with self.lock:
                entry = self.pending.get(pending_id)
                if not entry or entry['status'] != 'pending': return
                if time.time() > entry['expires']:
                    self.fail(pending_id,'Microsoft sign-in expired. Start again.')
                    return
                account = entry['account']
            try:
                token = form_post(MS_BASE+'token', {'grant_type':'urn:ietf:params:oauth:grant-type:device_code','client_id':account['client_id'],'device_code':result['device_code']})
                self.complete(pending_id,token)
                return
            except OAuthResponseError as exc:
                if exc.code == 'authorization_pending': continue
                if exc.code == 'slow_down': delay += 5; continue
                self.fail(pending_id,'Microsoft authorization was denied, expired, or not permitted by the app registration.')
                return
            except OAuthError as exc:
                self.fail(pending_id,str(exc))
                return

    def status(self, pending_id):
        with self.lock:
            entry = self.pending.get(pending_id)
            if not entry: return {'status':'error','error':'Unknown authorization request.'}
            if entry['status'] == 'pending' and time.time() > entry['expires']:
                self.fail(pending_id,'Authorization expired. Try again.')
            return {'status':'pending' if entry['status']=='processing' else entry['status'],'error':entry.get('error','')}
