import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(os.environ["WPO_ENGINE_ROOT"]).resolve()))
import wpo_sapphire as sapphire

class SapphireAdapter(unittest.TestCase):
    def setUp(self):
        self.sub={"id":"account","name":"</script><script>alert(1)</script>","enabled":True,
                  "traffic_limit_bytes":1000,"traffic_quota_base_up":10,"max_devices":2,
                  "connections":[{"protocol":"awg20"}],
                  "devices":[{"name":"Phone","last_seen":12,"hwid":"private"},{"name":"old","revoked":True}]}
        self.profiles=[{"id":"one","subscription_id":"account","secret":"private"},
                       {"id":"two","subscription_id":"other","secret":"private"}]
        self.traffic={"one":{"up":30,"down":40},"two":{"up":5000,"down":6000}}
        self.url="https://example.invalid/wpp-sub/example"

    def test_snapshot_matches_new_engine_and_hides_secrets(self):
        data=sapphire.snapshot(self.sub,self.profiles,self.traffic,self.url)
        self.assertEqual(data["uploadByte"],20)
        self.assertEqual(data["downloadByte"],40)
        self.assertEqual(data["usedByte"],60)
        self.assertEqual(data["deviceSummary"]["registered"],1)
        self.assertEqual(data["deviceSummary"]["devices"][0]["lastSeen"],12000)
        self.assertEqual(data["manualConfigsUrl"],self.url+"?view=configs")
        self.assertNotIn("private",json.dumps(data))

    def test_render_uses_actual_sapphire_build(self):
        body=sapphire.render(self.sub,self.profiles,self.traffic,self.url)
        self.assertIn("wpo-subscription-theme",body)
        self.assertIn("window.__SUB_PAGE_DATA__=",body)
        self.assertNotIn("</script><script>alert(1)</script>",body)
        self.assertIn("/wpp-sub/_sapphire/assets/",body)

    def test_manual_only_account_does_not_advertise_import(self):
        data=sapphire.snapshot(self.sub,self.profiles,self.traffic,self.url)
        self.assertEqual(data["subUrl"],"")
        self.assertNotIn("subJsonUrl",data)
        self.assertIn("manualConfigsUrl",data)

    def test_local_import_exposes_separate_json_and_link_formats(self):
        self.sub["connections"]=[{"protocol":"vless"},{"protocol":"hysteria"}]
        data=sapphire.snapshot(self.sub,self.profiles,self.traffic,self.url)
        self.assertEqual(data["subUrl"],self.url)
        self.assertEqual(data["subJsonUrl"],self.url+"?format=json")
        self.assertEqual(data["subLinksUrl"],self.url+"?format=links")
        self.assertNotIn("manualConfigsUrl",data)

    def test_external_feed_never_advertises_incomplete_json(self):
        self.sub["connections"]=[{"protocol":"vless"}]
        with patch.object(sapphire.external,"configured",return_value=True):
            data=sapphire.snapshot(self.sub,self.profiles,self.traffic,self.url)
        self.assertNotIn("subJsonUrl",data)
        self.assertEqual(data["subLinksUrl"],self.url+"?format=links")

    def test_asset_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"assets").mkdir()
            (root/"assets"/"app.js").write_text("ok")
            (root/"secret.js").write_text("private")
            (root/"assets"/"escape.js").symlink_to(root/"secret.js")
            with patch.object(sapphire,"ROOT",root):
                self.assertEqual(sapphire.asset(sapphire.ASSET_PREFIX+"app.js")[0],b"ok")
                self.assertIsNone(sapphire.asset(sapphire.ASSET_PREFIX+"../secret.js"))
                self.assertIsNone(sapphire.asset(sapphire.ASSET_PREFIX+"escape.js"))
                self.assertIsNone(sapphire.asset(sapphire.ASSET_PREFIX+"app.html"))

    def test_manual_profiles_metadata_contains_no_secrets(self):
        self.sub["connections"]=[{"id":"vless-direct","protocol":"vless"},{"id":"hysteria-primary","protocol":"hysteria"},{"id":"mieru-primary","protocol":"mieru","name":"Mieru EU"}]
        data=sapphire.snapshot(self.sub,self.profiles,self.traffic,self.url)
        self.assertEqual(data["importProtocols"],["vless","hysteria"])
        self.assertEqual(data["manualProfiles"],[{"id":"mieru-primary","protocol":"mieru","name":"Mieru EU","deviceBound":True}])
        self.assertNotIn("private",json.dumps(data))
    def test_manual_key_only_belongs_to_selected_unbound_account(self):
        sub={"id":"own","enabled":True,"connections":[{"id":"mieru-primary","protocol":"mieru"}]}
        profiles=[{"id":"wrong","subscription_id":"other","connection_id":"mieru-primary","protocol":"mieru","secret":"other"},
                  {"id":"right","subscription_id":"own","connection_id":"mieru-primary","protocol":"mieru","secret":"own-key"}]
        lookup=lambda p:{"enabled":True,"protocol":p["protocol"]}
        generate=lambda p:"mierus://"+p["secret"]
        native=lambda p,c:"mieru://"+p["secret"]
        data=sapphire.manual_config(sub,profiles,{},"mieru-primary",lookup,generate,native)
        self.assertEqual(data["link"],"mierus://own-key")
        self.assertEqual(data["nativeLink"],"mieru://own-key")
        for changed in ({"max_devices":1},{"enabled":False},{"expires_at":1}):
            with self.assertRaises(PermissionError):sapphire.manual_config({**sub,**changed},profiles,{},"mieru-primary",lookup,generate)
        with self.assertRaises(LookupError):sapphire.manual_config(sub,profiles[:1],{},"mieru-primary",lookup,generate)
        with self.assertRaises(LookupError):sapphire.manual_config(sub,profiles,{},"vless-direct",lookup,generate)
        with self.assertRaises(LookupError):sapphire.manual_config(sub,profiles,{},"mieru-primary",lambda p:{"enabled":False,"protocol":"mieru"},generate)
