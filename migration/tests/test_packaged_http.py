"""Boot the packaged Python HTTP application with isolated files.

Only the privileged subscription manager call is simulated. Auth, routing,
HTML, QR generation, URI construction and JSON export are the actual engine.
No system service installation or external VPN connection is implied.
"""
import ast
import base64
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode,urlparse,parse_qs
from unittest.mock import patch

ENGINE=Path(os.environ["WPO_ENGINE_ROOT"]).resolve()
sys.path.insert(0,str(ENGINE))
import wpp_connections
import wpp_ip_mode
import wpp_metrics
import wpp_subscriptions

PANEL="/panel-wpo-smoke"
TOKEN="a"*64
UUID="11111111-1111-4111-8111-111111111111"
SUB=wpp_subscriptions.PREFIX+TOKEN

class PackagedApplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root=Path(cls.temp.name)
        shell=(ENGINE/"install-panel.sh").read_text(encoding="utf-8")
        source=shell.split("cat > \"$APP_FILE\" <<'PY'\n",1)[1].split("\nPY\n",1)[0]
        app=ast.parse(source)
        paths={"DATA":"admin.json","KEY":"session.key","PRIMARY":"primary",
               "USERS":"users.json","CONNECTIONS_FILE":"connections.json",
               "CASCADE_STATE_FILE":"cascade.json","ROUTING_FILE":"routing.json",
               "TRAFFIC":"traffic.json","XRAY_PATH_FILE":"xray-path",
               "API_KEY_FILE":"api.key","NODES_FILE":"nodes.json","LOCATION_FILE":"location.json",
               "LOGO":"logo.png","PROFILES":"profiles.json","XRAY_RUNTIME_CONFIG":"xray.json"}
        for node in app.body:
            if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
                key=node.targets[0].id
                if key in paths:node.value=ast.Constant(str(root/paths[key]))
                elif key in ("DOMAIN","MTPROTO_HOST"):node.value=ast.Constant("vpn.example")
                elif key=="PANEL_PATH":node.value=ast.Constant(PANEL)
        cls.scope={"__name__":"wpo_packaged_smoke","__file__":str(root/"panel.py")}
        exec(compile(ast.fix_missing_locations(app),"<packaged WPO panel>","exec"),cls.scope)
        # Bind the actual HTTP service only on loopback; never use VPS paths.
        cls.profile={"id":"b"*16,"subscription_id":"c"*16,"protocol":"vless","secret":UUID,
                     "backend_port":443,"name":"WPO smoke","connection_id":"vless-direct","enabled":True}
        cls.account={"id":"c"*16,"name":"WPO smoke","token":TOKEN,"enabled":True,"max_devices":0,
                     "connections":[{"id":"vless-direct","protocol":"vless"}],"protocols":["vless"],"devices":[],"profile_ids":[cls.profile["id"]],"created_at":int(time.time()),"failover_enabled":False}
        (root/"users.json").write_text(json.dumps({"users":[cls.profile],"subscriptions":[cls.account]}))
        (root/"admin.json").write_text(json.dumps({"admin":{"user":"smoke","hash":cls.scope["hash_password"]("smoke-only-password")}}))
        (root/"primary").write_text("d"*32)
        (root/"xray-path").write_text("/vless-"+"e"*24)
        (root/"traffic.json").write_text("{}")
        wpp_connections.save(str(root/"connections.json"),{"connections":wpp_connections.defaults()})
        cls.addClassCleanup(setattr,wpp_ip_mode,"REALITY",wpp_ip_mode.REALITY)
        wpp_ip_mode.REALITY=root/"reality.json"
        wpp_ip_mode.REALITY.write_text(json.dumps({"address":"1.1.1.1","server_name":"www.cloudflare.com","private_key":"A"*43,"public_key":"B"*43,"short_id":"c"*16}))
        cls.original_metrics=wpp_metrics.STATE
        cls.original_error=wpp_metrics.ERROR
        cls.addClassCleanup(setattr,wpp_metrics,"STATE",cls.original_metrics)
        cls.addClassCleanup(setattr,wpp_metrics,"ERROR",cls.original_error)
        wpp_metrics.STATE=root/"metrics.json";wpp_metrics.ERROR=root/"metrics-error.json"
        sample={"time":int(time.time()),"cpu":42,"cores":4,"ram_total":1000,"ram_used":200,
                "up_rate":10,"down_rate":20,"services":{}}
        wpp_metrics.STATE.write_text(json.dumps({"latest":sample,"history":[sample]}))
        cls.scope["ctl_subscription"]=lambda req:{"ok":True,"users":[dict(cls.profile)],
              "name":"WPO smoke","limited":False,"access_policy":{}}
        cls.server=cls.scope["ThreadingHTTPServer"](("127.0.0.1",0),cls.scope["Handler"])
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.close_server)

    @classmethod
    def close_server(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(3)

    def request(self,path,headers=None,data=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=10)
        try:
            headers=dict(headers or {})
            if data is not None:headers["Content-Type"]="application/x-www-form-urlencoded"
            conn.request("GET" if data is None else "POST",path,body=None if data is None else urlencode(data),headers=headers)
            response=conn.getresponse()
            return response.status,dict(response.getheaders()),response.read()
        finally:conn.close()

    def login(self):
        code,headers,_=self.request(PANEL+"/login",data={"user":"smoke","password":"smoke-only-password"})
        self.assertEqual(code,303)
        self.assertIn("HttpOnly",headers["Set-Cookie"])
        return {"Cookie":headers["Set-Cookie"].split(";",1)[0]}

    def test_authentication_and_real_dashboard_shell(self):
        self.assertEqual(self.request(PANEL+"/wpo-overview")[0],303)
        cookie=self.login()
        code,headers,body=self.request(PANEL+"/wpo-overview",cookie)
        self.assertEqual(code,200,body)
        self.assertEqual(json.loads(body)["latest"]["cpu"],42)
        code,headers,body=self.request(PANEL+"/dashboard",cookie)
        self.assertEqual(code,200)
        self.assertIn(b'wpo-engine-sidebar',body)
        self.assertIn(b'wpo-engine-dashboard',body)
        self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        self.assertNotIn(b'smoke-only-password',body)

    def test_real_sapphire_and_explicit_transport_formats(self):
        code,headers,body=self.request(SUB,{"Accept":"text/html"})
        self.assertEqual(code,200,body)
        self.assertIn(b'window.__SUB_PAGE_DATA__',body)
        self.assertIn(b'format=json',body)
        self.assertNotIn(UUID.encode(),body)
        code,_,body=self.request(SUB+"?format=info",{"Accept":"application/json"})
        self.assertEqual(code,200,body)
        self.assertEqual(json.loads(body)["sId"],self.account["id"])
        code,_,body=self.request(SUB+"?format=links&view=raw",{"User-Agent":"Happ/6.5","Accept":"text/html"})
        self.assertEqual(code,200,body)
        links=base64.b64decode(body).decode()
        self.assertIn("vless://"+UUID+"@1.1.1.1:443",links)
        self.assertIn("security=reality",links)
        self.assertIn("type=tcp",links)
        self.assertNotIn("xhttp",links.lower())
        self.assertNotIn("<html",links)
        code,headers,body=self.request(SUB+"?format=json",{"User-Agent":"Happ/6.5","Accept":"text/html"})
        self.assertEqual(code,200,body)
        self.assertIn("application/json",headers["Content-Type"])
        self.assertTrue(any(o.get("protocol")=="vless" and o.get("streamSettings",{}).get("security")=="reality" for c in json.loads(body) for o in c["outbounds"]))
        self.assertEqual(self.request(wpp_subscriptions.PREFIX+"f"*64)[0],404)

    def test_combined_reality_hysteria_and_manual_profiles(self):
        path=Path(self.scope["USERS"])
        registry_path=Path(self.scope["CONNECTIONS_FILE"])
        original=path.read_bytes()
        original_registry=registry_path.read_bytes()
        self.addCleanup(path.write_bytes,original)
        self.addCleanup(registry_path.write_bytes,original_registry)
        hy={**self.profile,"id":"e"*16,"protocol":"hysteria","connection_id":"hysteria-primary","secret":"22222222-2222-4222-8222-222222222222","backend_port":8443}
        manual={**self.profile,"id":"d"*16,"protocol":"mieru","connection_id":"mieru-primary","secret":"test-only-mieru-secret","username":"fixture","backend_port":54000}
        profiles=[self.profile,hy,manual]
        account={**self.account,"connections":[{"id":p["connection_id"],"protocol":p["protocol"]} for p in profiles],
            "protocols":[p["protocol"] for p in profiles],"profile_ids":[p["id"] for p in profiles],"failover_enabled":True}
        path.write_text(json.dumps({"users":profiles,"subscriptions":[account]}))
        def fetched(request):
            return {"ok":True,"users":[dict(p) for p in profiles],"name":"WPO smoke","limited":False,"access_policy":{}}
        with patch.dict(self.scope,{"ctl_subscription":fetched}):
            code,_,body=self.request(SUB+"?format=info",{"Accept":"application/json"})
            self.assertEqual(code,200,body)
            info=json.loads(body)
            self.assertEqual(info["importProtocols"],["vless","hysteria"])
            self.assertEqual(info["manualProfiles"][0]["protocol"],"mieru")
            self.assertNotIn(manual["secret"].encode(),body)
            code,_,body=self.request(SUB+"?format=manual&connection=mieru-primary",{"Accept":"application/json"})
            self.assertEqual(code,200,body)
            self.assertTrue(json.loads(body)["link"].startswith("mierus://"))
            self.assertTrue(json.loads(body)["nativeLink"].startswith("mieru://"))
            self.assertEqual(self.request(SUB+"?format=manual&connection=vless-direct")[0],404)
            for cascade in (False,True):
                registry=wpp_connections.defaults()
                if cascade:
                    for row in registry:
                        if row["protocol"] in ("vless","hysteria"):
                            row["config"]["ssh_entry"]={"server_id":"a"*16,"host":"8.8.8.8","port":443}
                wpp_connections.save(str(registry_path),{"connections":registry})
                for agent in ("Happ/6.5","INCY/1.0"):
                    code,_,body=self.request(SUB+"?format=links",{"User-Agent":agent,"Accept":"text/html"})
                    self.assertEqual(code,200,body)
                    links=base64.b64decode(body).decode().splitlines()
                    self.assertEqual(len(links),2,links)
                    v,h=map(urlparse,links)
                    self.assertEqual(v.scheme,"vless")
                    self.assertEqual(h.scheme,"hysteria2")
                    self.assertEqual(v.hostname,"8.8.8.8" if cascade else "1.1.1.1")
                    self.assertEqual(h.hostname,"8.8.8.8" if cascade else "vpn.example")
                    self.assertEqual(v.port,443)
                    self.assertEqual(parse_qs(v.query)["security"],["reality"])
                    self.assertEqual(parse_qs(h.query)["sni"],["vpn.example"])
                    code,_,body=self.request(SUB+"?format=json",{"User-Agent":agent,"Accept":"text/html"})
                    self.assertEqual(code,200,body)
                    configs=json.loads(body)
                    out=[o for c in configs for o in c["outbounds"]]
                    self.assertTrue(any(o.get("protocol")=="vless" and o.get("streamSettings",{}).get("security")=="reality" for o in out))
                    self.assertTrue(any(o.get("protocol")=="hysteria" for o in out))
                    self.assertNotIn(b"xhttp",body.lower())
                code,_,body=self.request(SUB,{"User-Agent":"INCY/1.0","Accept":"text/html"})
                self.assertEqual(code,200,body)
                self.assertNotIn(b"<html",body.lower())

    def test_real_qr_decodes_to_complete_subscription_url(self):
        self.assertIsNotNone(shutil.which("qrencode"))
        self.assertIsNotNone(shutil.which("zbarimg"))
        cookie=self.login()
        code,headers,body=self.request(PANEL+"/subscription-qr?id="+self.account["id"],cookie)
        self.assertEqual(code,200)
        self.assertIn("image/png",headers["Content-Type"])
        with tempfile.TemporaryDirectory() as d:
            png=Path(d)/"qr.png";png.write_bytes(body)
            decoded=subprocess.check_output(["zbarimg","--quiet","--raw",str(png)],stderr=subprocess.DEVNULL).decode().strip()
        self.assertEqual(decoded,"https://vpn.example"+SUB)
        self.assertEqual(self.request(PANEL+"/subscription-qr?id="+self.account["id"])[0],303)

if __name__=="__main__":unittest.main()
