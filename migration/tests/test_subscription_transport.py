"""Exercise the actual patched HTTP subscription method from the pinned installer."""
import ast
import base64
import os
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse
import json

class SubscriptionTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        installer=Path(os.environ["WPO_ENGINE_ROOT"])/"install-panel.sh"
        source=installer.read_text(encoding="utf-8")
        app=source.split("cat > \"$APP_FILE\" <<'PY'\n",1)[1].split("\nPY\n",1)[0]
        handler=next(n for n in ast.parse(app).body if isinstance(n,ast.ClassDef) and n.name=="Handler")
        method=next(n for n in handler.body if isinstance(n,ast.FunctionDef) and n.name=="serve_subscription")
        cls.code=compile(ast.Module(body=[method],type_ignores=[]),"<engine subscription handler>","exec")

    def scenario(self, agent, accept, query="", links=True, limited=False):
        sub={"id":"account","name":"Test","failover_enabled":False,"max_devices":0}
        profile={"id":"p","protocol":"vless","secret":"test-only","backend_port":443,
                 "connection_id":"c","subscription_id":"account","device_id":"d"}
        uri="vless://11111111-1111-4111-8111-111111111111@example.invalid:443?security=reality#Test"
        h=Mock()
        h.headers={"User-Agent":agent,"Accept":accept}
        h.path="/sub/example"+query
        slots=Mock()
        slots.acquire.return_value=True
        control=Mock(return_value={"ok":True,"users":[profile] if links else [],
                                   "name":"Test","limited":limited,"access_policy":{}})
        nodes=SimpleNamespace(load_location=lambda _: {},node_connection_label=lambda _,name:name,
                              load_nodes=lambda _: [])
        access=SimpleNamespace(has_policy=lambda _: False,subscription_ids=lambda *_: [],
                               totals=lambda *_: {},period_totals=lambda *_: {"up":0,"down":0})
        routing=SimpleNamespace(load=lambda _: {"profiles":{}},
                                merge_profiles=lambda _: {},
                                subscription_xray_configs_by_link=lambda rows: [{"outbounds":[{"protocol":"vless"}]}] if rows else [])
        scope=dict(public_locator=lambda _: ("example",""),allow_subscription_request=lambda _: True,
                   client_id=lambda _: "test",SUB_FETCH_SLOTS=slots,
                   active_public_subscription=lambda *_: sub,subscription_registry=lambda: [sub],
                   time=time,parse_qs=parse_qs,urlparse=urlparse,subscription_public_url=lambda *_:"https://example.invalid/sub/example",
                   DOMAIN="example.invalid",qr_png_bytes=lambda _:b"test",base64=base64,users=lambda:[],
                   LOGO="/nonexistent-wpo-test-logo",SUB_PREFIX="/sub/",subscription_dashboard_token=lambda _:"action",
                   subscription_dashboard=lambda *_:"<html>dashboard</html>",traffic=lambda:{},
                   external_subs=SimpleNamespace(configured=lambda _:False),IMPORT_PROTOCOLS={"vless","hysteria"},
                   ctl_subscription=control,subscription_device_name=lambda _:"test",
                   node_api=nodes,LOCATION_FILE="",NODES_FILE="",proxy_connection_name=lambda _,name:name,
                   proxy_link=lambda *_:uri,federation_id=lambda *_:"remote",
                   access_store=access,routing_store=routing,ROUTING_FILE="",json=json)
        exec(self.code,scope)
        scope["serve_subscription"](h,"example")
        slots.release.assert_called_once()
        return h,control,uri

    def test_browser_still_gets_dashboard(self):
        h,c,_=self.scenario("Mozilla/5.0","text/html")
        h.send_html.assert_called_once_with("<html>dashboard</html>")
        h.send_data.assert_not_called()
        c.assert_not_called()

    def test_happ_with_html_accept_gets_real_links(self):
        h,c,uri=self.scenario("Happ/1.0","text/html, */*")
        h.send_html.assert_not_called()
        c.assert_called_once()
        body=h.send_data.call_args.args[0]
        self.assertEqual(base64.b64decode(body).decode(),uri+"\n")

    def test_sapphire_raw_link_overrides_browser_accept(self):
        h,c,uri=self.scenario("Mozilla/5.0","text/html","?view=raw")
        h.send_html.assert_not_called()
        c.assert_called_once()
        self.assertEqual(base64.b64decode(h.send_data.call_args.args[0]).decode(),uri+"\n")

    def test_explicit_json_overrides_browser_accept(self):
        h,c,_=self.scenario("Mozilla/5.0","text/html","?format=json")
        h.send_html.assert_not_called()
        c.assert_called_once()
        self.assertEqual(json.loads(h.send_data.call_args.args[0])[0]["outbounds"][0]["protocol"],"vless")
        self.assertEqual(h.send_data.call_args.kwargs["mime"],"application/json; charset=utf-8")

    def test_explicit_links_override_browser_accept(self):
        h,c,uri=self.scenario("Mozilla/5.0","text/html","?format=links")
        h.send_html.assert_not_called()
        self.assertEqual(base64.b64decode(h.send_data.call_args.args[0]).decode(),uri+"\n")

    def test_empty_subscription_never_returns_success(self):
        h,c,_=self.scenario("Happ/1.0","*/*",links=False)
        self.assertEqual(h.send_data.call_args.args[1],503)
        self.assertEqual(h.send_data.call_args.kwargs["headers"]["Retry-After"],"45")

if __name__=="__main__":
    unittest.main()
