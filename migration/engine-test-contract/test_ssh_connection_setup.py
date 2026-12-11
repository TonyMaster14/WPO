import copy
import hashlib
import json
from pathlib import Path
import re
import sys
from types import ModuleType
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import wpp_ssh_cascade as ssh
import wpp_connections as connections

import importlib.util
spec=importlib.util.spec_from_file_location('_ssh_http_base',ROOT/'tests/test_connection_json.py')
base=importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

HOST='1.1.1.1';PIN='SHA256:'+'B'*43

class IntegratedSSH(base.PencilHTTP):
    def setUp(self):
        super().setUp()
        self.state_path=self.file.with_name('ssh.json');self.remote={};self.failure_probe=False
        self.transport=Mock()
        self.keys=Mock();self.keys.RSAKey.generate.return_value.write_private_key.side_effect=lambda stream:stream.write('fixture-private-key')
        self.addCleanup(patch.stopall)
        patch.object(ssh,'dependency',return_value=self.keys).start()
        self.bootstrap=patch.object(ssh,'bootstrap',Mock()).start()
        def connect(host,port):
            session=ssh.SSH(host,port);session.pin=PIN;session.transport=self.transport
            class Context:
                def __enter__(_):return session
                def __exit__(_, *args):pass
            return Context()
        self.controller=ssh.Controller(self.state_path,self.file,'exit.example',lambda:'9.9.9.9',
            lambda *args:{'ok':not self.failure_probe},connect)
        def rpc(node,request):
            key=(node['host'],request['id'])
            if request['operation']=='status':return {'ok':True,'protocol':3,'config':self.remote.get(key)}
            if request['operation']=='configure':self.remote[key]=copy.deepcopy(request['config'])
            if request['operation']=='remove':self.remote.pop(key,None)
            return {'ok':True}
        self.controller.rpc=rpc
        def manager(command,request):
            self.calls.append(command)
            self.controller.recover()
            if command=='ssh-cascade':
                try:return self.controller.execute(request)
                except ssh.SSHError as error:return {'ok':False,'message':str(error),
                    'pending_commit':Path(str(self.state_path)+'.transaction').exists()}
            if self.failure=='validation':raise ValueError('Xray не принял JSON: simulated validation')
            if self.failure=='service':self.failure=None;raise RuntimeError('simulated failed service')
            return {'ok':True}
        namespace=self.server.RequestHandlerClass.do_POST.__globals__
        namespace['ctl_manager_json']=manager;namespace['ssh_store']=ssh

    def bridge(self, operation='provision', cid='vless-direct', csrf='csrf', **changes):
        form={'operation':operation,'id':cid,'csrf':csrf,'host':HOST,
              'fingerprint':PIN,'password':'fixture-password',**changes}
        req=Request('http://127.0.0.1:'+str(self.server.server_port)+'/panel-test/ssh-cascade-action',
                    data=urlencode(form).encode(),headers={'X-Test-Auth':'yes'})
        try:
            with urlopen(req,timeout=3) as response:return response.status,json.loads(response.read())
        except HTTPError as error:
            body=error.read()
            try:return error.code,json.loads(body)
            except ValueError:return error.code,body

    def test_explicit_bridge_endpoint_configures_and_checks(self):
        code,result=self.bridge()
        self.assertEqual(code,200,result);self.assertTrue(result['internet'])
        item=connections.get(connections.load(self.file),'vless-direct')
        self.assertEqual(item['config']['ssh_entry']['host'],HOST)
        self.assertTrue(self.remote)
        self.assertEqual(self.calls,['ssh-cascade'])
        for path in (self.file,self.state_path):self.assertNotIn('fixture-password',path.read_text())

    def test_dual_hop_hysteria_uses_udp(self):
        code,result=self.bridge(cid='hysteria-primary',middle=json.dumps({'host':'8.8.8.8','password':'second-password','fingerprint':PIN}))
        self.assertEqual(code,200,result);self.assertEqual(result['servers'],2)
        self.assertEqual(len(self.remote),2)
        self.assertTrue(all(config['transport']=='udp' for config in self.remote.values()))

    def test_probe_failure_rolls_back_remote_and_registry(self):
        before=connections.load(self.file);self.failure_probe=True
        code,result=self.bridge()
        self.assertEqual(code,400,result);self.assertIn('Нет выхода',result['message'])
        self.assertEqual(connections.load(self.file),before);self.assertFalse(self.remote)
        self.assertFalse(ssh.load(self.state_path)['routes'])

    def test_existing_bridge_failure_preserves_working_configuration(self):
        self.assertEqual(self.bridge()[0],200)
        before=connections.load(self.file);remote=copy.deepcopy(self.remote)
        self.failure_probe=True
        code,result=self.bridge(listen_port='8443')
        self.assertEqual(code,400,result)
        self.assertEqual(connections.load(self.file),before);self.assertEqual(self.remote,remote)

    def test_wrong_password_does_not_change_connection(self):
        before=connections.load(self.file)
        self.transport.auth_password.side_effect=ValueError('wrong password')
        code,result=self.bridge()
        self.assertEqual(code,400,result);self.assertIn('отклонил',result['message'])
        self.assertEqual(connections.load(self.file),before);self.assertFalse(self.remote)
        self.bootstrap.assert_not_called()

    def test_explicit_remove_clears_bridge(self):
        self.assertEqual(self.bridge()[0],200)
        self.assertEqual(self.bridge(operation='remove')[0],200)
        self.assertNotIn('ssh_entry',connections.get(connections.load(self.file),'vless-direct')['config'])
        self.assertFalse(self.remote)

    def test_reinstalled_host_requires_explicit_new_fingerprint(self):
        self.assertEqual(self.bridge()[0],200)
        state=ssh.load(self.state_path);nid=next(iter(state['servers']))
        state['servers'][nid]['fingerprint']='SHA256:'+'A'*43;ssh.save(self.state_path,state)
        self.assertEqual(self.bridge(fingerprint='')[0],400)
        self.assertEqual(self.bridge()[0],200)
        self.assertEqual(ssh.load(self.state_path)['servers'][nid]['fingerprint'],PIN)

    def test_invalid_ip_rejected_without_remote_change(self):
        before=connections.load(self.file)
        self.assertEqual(self.bridge(host='127.0.0.1')[0],400)
        self.assertEqual(connections.load(self.file),before)
        self.transport.auth_password.assert_not_called()

    def test_invalid_csrf_does_not_send_credentials(self):
        self.assertEqual(self.bridge(csrf='wrong')[0],403)
        self.assertFalse(self.calls);self.transport.auth_password.assert_not_called()

    def test_normal_editor_does_not_modify_ssh(self):
        code,body=self.post(xray_json='')
        self.assertEqual(code,200,body)
        self.assertEqual(self.calls,['connections-refresh']);self.bootstrap.assert_not_called()

    def test_duplicate_ru_addresses_are_rejected(self):
        self.assertEqual(self.bridge(middle=json.dumps({'host':HOST,'password':'second-password','fingerprint':PIN}))[0],400)
        self.transport.auth_password.assert_not_called()

    def test_cdn_connection_cannot_gain_ssh_bridge(self):
        registry=connections.load(self.file)
        row=copy.deepcopy(connections.get(registry,'vless-direct'))
        row['config'].update(route='cdn',provider='custom',public_host='cdn.example')
        connections.upsert(self.file,row)
        before=connections.load(self.file)
        self.assertEqual(self.bridge()[0],400)
        self.assertEqual(connections.load(self.file),before)
        self.transport.auth_password.assert_not_called()

    def test_interrupted_commit_is_recovered(self):
        original_save=ssh.save
        journal=Path(str(self.state_path)+'.transaction')
        def fail_state_save(path,value):
            if Path(path)==self.state_path and journal.exists():raise OSError('simulated interrupted write')
            return original_save(path,value)
        with patch.object(ssh,'save',side_effect=fail_state_save):code,body=self.bridge()
        self.assertEqual(code,400,body);self.assertTrue(journal.exists());self.assertTrue(self.remote)
        self.assertEqual(self.bridge(operation='check')[0],200)
        self.assertFalse(journal.exists())
        self.assertEqual(connections.get(connections.load(self.file),'vless-direct')['config']['ssh_entry']['host'],HOST)

    def test_legacy_editor_rejects_ssh_fields_without_false_success(self):
        before=connections.load(self.file)
        self.assertEqual(self.post(ssh_host=HOST,ssh_password='fixture-password')[0],400)
        self.assertEqual(connections.load(self.file),before)
        self.assertFalse(self.calls)

if __name__=='__main__':unittest.main()
