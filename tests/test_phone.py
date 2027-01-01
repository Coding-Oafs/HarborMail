import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from vault import Vault
from phone import pairing_key, supervise


class PhoneTests(unittest.TestCase):
    def test_remember_revoke_and_identity_change(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = Vault(directory)
            identity = dict(host='pc.example.ts.net:8443',login='fixture')
            key = pairing_key(vault,identity,True)
            self.assertNotIn(key.encode(),vault.path.read_bytes())
            self.assertEqual(key,pairing_key(Vault(directory),identity,True))
            self.assertNotEqual(key,pairing_key(vault,dict(identity,login='other'),True))
            pairing_key(vault,identity,False)
            self.assertNotIn('phone_pairing',Vault(directory).data)

    @patch('builtins.print')
    @patch('phone.threading.Thread')
    @patch('phone.pairing_key',return_value='fixture')
    @patch('phone.subprocess.Popen')
    @patch('phone.status')
    def test_recover_after_service_and_process_failure(self,status,process,pair,thread,output):
        ts={'BackendState':'Running','Self':{'DNSName':'pc.example.ts.net','UserID':1},
            'User':{'1':{'LoginName':'fixture'}}}
        status.side_effect=[OSError(),ts,{},ts,{}]
        service=SimpleNamespace(finished=Mock(),vault=Mock())
        service.finished.is_set.side_effect=[False,False,False,True]
        service.finished.wait.return_value=False
        process.return_value.poll.return_value=1
        factory=Mock()
        supervise(service,factory)
        self.assertEqual(process.call_count,2)
        self.assertEqual(factory.call_count,1)
        self.assertEqual(pair.call_count,1)
        self.assertEqual(process.call_args_list[0],process.call_args_list[1])
        factory.return_value.shutdown.assert_called_once()

    @patch('builtins.print')
    @patch('phone.subprocess.Popen')
    @patch('phone.status')
    def test_preserve_conflicting_route(self,status,process,output):
        status.side_effect=[{'BackendState':'Running','Self':{'DNSName':'pc.example.ts.net','UserID':1},
            'User':{'1':{'LoginName':'fixture'}}},{'TCP':{'8443':{}}}]
        service=SimpleNamespace(finished=Mock())
        service.finished.is_set.side_effect=[False,True]
        supervise(service,Mock())
        process.assert_not_called()
