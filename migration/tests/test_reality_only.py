import os,sys,tempfile,unittest,json,subprocess
from pathlib import Path
from unittest.mock import patch,Mock
from urllib.parse import urlparse,parse_qs
sys.path.insert(0,str(Path(os.environ["WPO_ENGINE_ROOT"]).resolve()))
import wpp_ip_mode as ip
import wpp_connections as conn
import wpp_routing as routing
import wpp_cascade as cascade
import wpo_gateway as gateway

UUID="11111111-1111-4111-8111-111111111111"
CFG={"address":"1.1.1.1","server_name":"www.cloudflare.com","private_key":"A"*43,"public_key":"B"*43,"short_id":"c"*16}
class RealityOnly(unittest.TestCase):
    def test_defaults_and_rejection(self):
        for mode in (False,True):
            with self.subTest(ip_mode=mode),patch.object(ip,"ip_mode",return_value=mode):
                rows=conn.defaults()
                self.assertEqual([x["protocol"] for x in rows[:2]],["vless","hysteria"])
                self.assertEqual([x["name"] for x in rows if x["protocol"]=="vless"],["VLESS Reality"])
                self.assertEqual(conn.validate(rows[0])["config"],{"route":"reality","port":443})
                for route in ("direct","cdn"):
                    with self.assertRaises(conn.ConnectionError):conn.validate({**rows[0],"config":{"route":route}})
                for row in rows[1:]:conn.validate(row)
    def test_links_and_json(self):
        link=ip.link(CFG,UUID,"WPO")
        url=urlparse(link);params=parse_qs(url.query)
        self.assertEqual(url.port,443)
        self.assertEqual(params["type"],["tcp"])
        self.assertEqual(params["security"],["reality"])
        self.assertEqual(params["flow"],["xtls-rprx-vision"])
        self.assertNotIn(CFG["private_key"],link)
        out=routing._vless_outbound(link)
        self.assertEqual(out["settings"]["vnext"][0]["port"],443)
        self.assertEqual(out["streamSettings"]["network"],"raw")
        inbound=ip.inbound(CFG,[{"id":UUID}])
        self.assertEqual(inbound["listen"],"127.0.0.1")
        self.assertEqual(inbound["port"],ip.LISTEN_PORT)
        self.assertEqual(inbound["settings"]["clients"][0]["flow"],ip.FLOW)
    def test_keys_and_address(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);address=root/"address";keys=root/"keys"
            address.write_text("1.1.1.1\n")
            self.assertEqual(ip.public_address("vpn.example",address),"1.1.1.1")
            with patch.object(ip,"public_address",return_value="1.1.1.1"),patch.object(ip.subprocess,"run",return_value=Mock(returncode=0,stdout="PrivateKey: "+"A"*43+"\nPassword: "+"B"*43+"\n")) as run:
                cfg=ip.ensure_reality("vpn.example",keys)
                self.assertEqual(cfg,ip.ensure_reality("other.example",keys))
                run.assert_called_once()
                self.assertEqual(keys.stat().st_mode & 0o777,0o600)
    def test_relay_is_reality(self):
        spec={"host":"node.example","address":CFG["address"],"port":443,"server_name":CFG["server_name"],"public_key":CFG["public_key"],"short_id":CFG["short_id"],"uuid":UUID}
        out=cascade.outbound("relay",spec)
        self.assertEqual(out["streamSettings"]["security"],"reality")
        self.assertEqual(out["settings"]["vnext"][0]["port"],443)
        self.assertEqual(out["settings"]["vnext"][0]["users"][0]["flow"],ip.FLOW)
        for bad in ({"address":"127.0.0.1"},{"port":8443},{"public_key":"bad"}):
            with self.assertRaises(cascade.CascadeError):cascade.endpoint({**spec,**bad})
    def test_caddy_and_haproxy_configuration(self):
        source="{\n    auto_https disable_redirects\n}\nvpn.example {\n    # WPP XRAY ROUTES BEGIN\n    reverse_proxy 127.0.0.1:10000\n    # WPP XRAY ROUTES END\n    reverse_proxy 127.0.0.1:8090\n}\n"
        caddy=gateway.caddy_text(source)
        self.assertNotIn(":10000",caddy)
        self.assertIn("https_port 9443",caddy)
        self.assertIn("proxy_protocol",caddy)
        self.assertEqual(caddy,gateway.caddy_text(caddy))
        cfg=gateway.haproxy_text()
        self.assertIn("bind 0.0.0.0:443",cfg)
        self.assertIn("127.0.0.1:18443",cfg)
        self.assertIn("127.0.0.1:9443 send-proxy-v2",cfg)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"haproxy.cfg";path.write_text(cfg)
            subprocess.run(["haproxy","-c","-f",str(path)],check=True)
if __name__=="__main__":unittest.main()
