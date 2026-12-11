"""HTTP regression for outdated SSH editor payloads and the current endpoint."""
import os
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError

root=Path(os.environ["WPO_ENGINE_ROOT"]).resolve()
sys.path.insert(0,str(root))
spec=importlib.util.spec_from_file_location("editor_fixture",root/"tests/test_connection_json.py")
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

class EditorRegression(fixture.PencilHTTP):
    def test_old_ssh_form_never_reports_false_success(self):
        before=self.file.read_bytes()
        code,body=self.post(ssh_inline="1",ssh_host="1.1.1.1",ssh_password="fixture-password")
        self.assertEqual(code,400)
        self.assertIn("SSH",json.loads(body)["message"])
        self.assertEqual(before,self.file.read_bytes())
        self.assertFalse(self.calls)
        self.assertNotIn(b"fixture-password",body)

    def test_current_ssh_endpoint_preserves_fingerprint_and_checks_csrf(self):
        ns=self.server.RequestHandlerClass.do_POST.__globals__
        calls=[]
        def manager(command,request):
            calls.append((command,request))
            return {"ok":True}
        ns["ctl_manager_json"]=manager
        def post(csrf):
            request=Request("http://127.0.0.1:"+str(self.server.server_port)+"/panel-test/ssh-cascade-action",
                data=urlencode({"operation":"provision","id":"vless-direct","host":"1.1.1.1",
                                "fingerprint":"SHA256:"+"A"*43,"password":"fixture-password","csrf":csrf}).encode(),
                headers={"X-Test-Auth":"yes","Content-Type":"application/x-www-form-urlencoded"})
            try:
                with urlopen(request,timeout=3) as response:return response.status,response.read()
            except HTTPError as error:return error.code,error.read()
        self.assertEqual(post("wrong")[0],403)
        self.assertFalse(calls)
        code,body=post("csrf")
        self.assertEqual(code,200)
        self.assertEqual(calls[0][0],"ssh-cascade")
        self.assertEqual(calls[0][1]["fingerprint"],"SHA256:"+"A"*43)
        self.assertNotIn(b"fixture-password",body)
