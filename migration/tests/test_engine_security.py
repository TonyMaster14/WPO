"""Security behavior for the actual new SSH implementation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(os.environ["WPO_ENGINE_ROOT"]).resolve()))
import wpp_ssh_cascade as ssh

class SSHValidation(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.state=ssh.load(root/"ssh.json")
        self.connect=Mock()
        self.controller=ssh.Controller(root/"ssh.json",root/"connections.json","exit.example",lambda:"9.9.9.9",Mock(),self.connect)

    def test_invalid_password_rejected_before_connection(self):
        for password in ([],123,{},'x'*1025):
            with self.subTest(password_type=type(password)):
                with self.assertRaises(ssh.SSHError):
                    self.controller.ensure_server(self.state,{'host':'1.1.1.1','password':password})
        self.connect.assert_not_called()
        self.assertFalse(self.state['servers'])

    def test_new_server_requires_confirmed_fingerprint(self):
        with self.assertRaisesRegex(ssh.SSHError,'отпечаток'):
            self.controller.ensure_server(self.state,{'host':'1.1.1.1','password':'test-only'})
        self.connect.assert_not_called()

    def test_wrong_fingerprint_never_sends_password(self):
        session=ssh.SSH('1.1.1.1',22)
        session.pin='SHA256:'+'A'*43
        session.transport=Mock()
        with self.assertRaisesRegex(ssh.SSHError,'пароль не отправлен'):
            session.auth('SHA256:'+'B'*43,password='test-only')
        session.transport.auth_password.assert_not_called()
        session.transport.auth_publickey.assert_not_called()
