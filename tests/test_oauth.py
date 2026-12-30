import time
import unittest
import urllib.parse
from unittest.mock import patch

from oauth import AuthManager, OAuthError, refresh


class OAuthTests(unittest.TestCase):
    def test_google_pkce_state_and_replay(self):
        accounts=[]
        manager=AuthManager(accounts.append)
        account={'id':'one','provider':'gmail','auth':'oauth','email':'example@example.org','client_id':'test-client','client_secret':'fixture'}
        result=manager.begin(account,'http://127.0.0.1:12345')
        parsed=urllib.parse.urlsplit(result['authorization_url'])
        params=urllib.parse.parse_qs(parsed.query)
        self.assertEqual(parsed.hostname,'accounts.google.com')
        self.assertEqual(params['code_challenge_method'],['S256'])
        self.assertEqual(params['state'],[result['pending_id']])
        self.assertFalse(manager.google_callback({'state':['bad'],'code':['fixture']}))
        with patch('oauth.form_post',return_value={'access_token':'access','refresh_token':'refresh','expires_in':3600}) as exchange:
            self.assertTrue(manager.google_callback({'state':[result['pending_id']],'code':['fixture']}))
            self.assertIn('code_verifier',exchange.call_args.args[1])
            self.assertFalse(manager.google_callback({'state':[result['pending_id']],'code':['fixture']}))
            self.assertEqual(exchange.call_count,1)
        self.assertEqual(manager.status(result['pending_id'])['status'],'success')
        self.assertEqual(accounts[0]['refresh_token'],'refresh')
    def test_refresh_retains_token(self):
        account={'provider':'outlook','auth':'oauth','client_id':'fixture','refresh_token':'prior','access_token':'old','expires_at':0}
        with patch('oauth.form_post',return_value={'access_token':'updated','expires_in':3600}):
            self.assertTrue(refresh(account))
        self.assertEqual(account['access_token'],'updated')
        self.assertEqual(account['refresh_token'],'prior')
        self.assertGreater(account['expires_at'],time.time())
        self.assertFalse(refresh(account))
    def test_no_token_without_offline_access(self):
        account={'provider':'gmail','auth':'oauth','client_id':'fixture','expires_at':0}
        with patch('oauth.form_post',return_value={'access_token':'short-lived','expires_in':3600}):
            with self.assertRaises(OAuthError): refresh(account)


if __name__=='__main__': unittest.main()
