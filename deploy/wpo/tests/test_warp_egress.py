import base64
import copy
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("installer",Path(__file__).resolve().parents[1]/"install-wpo.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class WarpEgressTests(unittest.TestCase):
    def setUp(self):
        key=base64.b64encode(bytes(range(32))).decode()
        self.data={"private_key":key,"client_id":"AQID"}
        self.response={"config":{"interface":{"addresses":{"v4":"172.16.0.2","v6":"2606:4700:110:1::1"}},
            "peers":[{"public_key":key,"endpoint":{"host":"engage.cloudflareclient.com:2408"}}]}}
        self.tags=["in-443-tcp","in-443-udp"]
        self.cfg={"outbounds":[{"protocol":"freedom","tag":"direct"},{"protocol":"blackhole","tag":"blocked"}],
                  "routing":{"rules":[{"type":"field","inboundTag":["api"],"outboundTag":"api"},
                    {"type":"field","domain":["example.org"],"outboundTag":"direct"},
                    {"type":"field","protocol":["bittorrent"],"outboundTag":"blocked"}]}}
    def test_wireguard_userspace_and_normalized_keys(self):
        out=m.build_warp_outbound(self.data,self.response)
        self.assertEqual(out["settings"]["address"],["172.16.0.2/32","2606:4700:110:1::1/128"])
        self.assertEqual(out["settings"]["reserved"],[1,2,3])
        self.assertTrue(out["settings"]["noKernelTun"])
        self.assertEqual(m.warp_key(self.data["private_key"].rstrip("=")),self.data["private_key"])
    def test_reject_incomplete_registration(self):
        self.data["client_id"]="AQI="
        with self.assertRaises(ValueError): m.build_warp_outbound(self.data,self.response)
    def test_route_precedence_and_idempotence(self):
        old=copy.deepcopy(self.cfg)
        out=m.build_warp_outbound(self.data,self.response)
        cfg=m.warp_routed_template(self.cfg,out,self.tags)
        self.assertEqual(self.cfg,old)
        self.assertEqual([r["outboundTag"] for r in cfg["routing"]["rules"]],["api","blocked","warp","direct"])
        self.assertEqual(cfg["routing"]["rules"][2]["inboundTag"],self.tags)
        self.assertEqual(cfg["routing"]["rules"][2]["network"],"tcp,udp")
        self.assertEqual(m.warp_routed_template(cfg,out,self.tags),cfg)
        self.assertEqual(cfg["outbounds"][0]["tag"],"direct")
    def test_reject_unexpected_inbound(self):
        with self.assertRaises(ValueError): m.warp_routed_template(self.cfg,{},["api"])
    def test_happ_does_not_inject_direct_bypass(self):
        s=m.warp_happ_settings()
        self.assertFalse(s["subEnableRouting"])
        self.assertEqual(s["subRoutingRules"],"")
        self.assertEqual(s["subJsonRoutingRules"],"")
        self.assertTrue(m.initial_happ_settings()["subEnableRouting"])

    def test_verify_live_tcp_udp_routes(self):
        with patch.object(m,"warp_api",return_value={"matched":True,"outboundTag":"warp"}) as rpc:
            m.verify_warp_routes("http://127.0.0.1:12053","token",self.tags)
        self.assertEqual(rpc.call_count,4)
        self.assertEqual({c.args[3]["network"] for c in rpc.call_args_list},{"tcp","udp"})
        with patch.object(m,"warp_api",return_value={"matched":True,"outboundTag":"direct"}):
            with self.assertRaises(RuntimeError): m.verify_warp_routes("http://127.0.0.1:12053","token",self.tags)
