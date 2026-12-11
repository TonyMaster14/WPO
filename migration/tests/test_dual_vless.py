"""Verify independent REALITY and XHTTP profiles without changing existing keys."""
import os,sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch,Mock
from urllib.parse import urlparse,parse_qs
sys.path.insert(0,str(Path(os.environ["WPO_ENGINE_ROOT"]).resolve()))
import wpp_ip_mode as ip
import wpp_connections as conn
import wpp_routing as routing

class DualVless(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.registry=self.root/"connections.json"
        self.keys=self.root/"reality.json"
    def test_both_modes_have_two_independent_default_profiles(self):
        for mode in (False,True):
            with self.subTest(ip_mode=mode),patch.object(ip,"ip_mode",return_value=mode):
                rows=conn.defaults()
                self.assertEqual([r["id"] for r in rows[:3]],["vless-reality","vless-direct","hysteria-primary"])
                self.assertEqual(conn.validate(rows[0])["config"]["route"],"reality")
                self.assertEqual(conn.validate(rows[1])["config"]["route"],"direct")
                if mode:
                    with self.assertRaises(conn.ConnectionError):
                        conn.validate({**rows[1],"config":{"route":"cdn"}})
    def test_domain_mode_uses_recorded_public_address(self):
        path=self.root/"mtproto-host"
        path.write_text("1.1.1.1\n")
        self.assertEqual(ip.public_address("vpn.example",path),"1.1.1.1")
        self.assertEqual(ip.public_address("8.8.8.8",path),"8.8.8.8")
        path.write_text("10.0.0.1")
        with self.assertRaises(ValueError):ip.public_address("vpn.example",path)
    def test_key_init_is_idempotent_and_real_transport_is_tcp(self):
        with patch.object(ip,"public_address",return_value="1.1.1.1"),patch.object(ip.subprocess,"run",return_value=Mock(returncode=0,stdout="PrivateKey: "+"A"*43+"\nPassword: "+"B"*43+"\n")) as run:
            cfg=ip.ensure_reality("vpn.example",self.keys)
            original=self.keys.read_bytes()
            self.assertEqual(cfg,ip.ensure_reality("other.example",self.keys))
            self.assertEqual(original,self.keys.read_bytes())
            run.assert_called_once()
            self.assertEqual(self.keys.stat().st_mode & 0o777,0o600)
            inbound=ip.inbound(cfg,[{"id":"11111111-1111-4111-8111-111111111111"}])
            self.assertEqual(inbound["port"],8443)
            self.assertEqual(inbound["streamSettings"]["network"],"raw")
            self.assertEqual(inbound["streamSettings"]["security"],"reality")
            self.assertEqual(inbound["settings"]["clients"][0]["flow"],"xtls-rprx-vision")
            url=ip.link(cfg,"11111111-1111-4111-8111-111111111111","Test")
            params=parse_qs(urlparse(url).query)
            self.assertEqual(params["type"],["tcp"])
            self.assertEqual(params["security"],["reality"])
            self.assertEqual(params["flow"],["xtls-rprx-vision"])
            self.assertNotIn(cfg["private_key"],url)
    def test_legacy_reality_keeps_connection_id(self):
        old=conn._base("vless-direct","Original REALITY","vless",route="reality",port=8443)
        conn.save(str(self.registry),{"connections":[old]})
        users=[{"id":"existing","protocol":"vless","connection_id":"vless-direct"}]
        with patch.object(ip,"ip_mode",return_value=False):
            rows=conn.ensure(str(self.registry),users)["connections"]
        self.assertEqual(rows[0]["id"],"vless-direct")
        self.assertEqual(rows[0]["config"]["route"],"reality")
        self.assertEqual(rows[1]["id"],"vless-xhttp")
        self.assertEqual(users[0]["connection_id"],"vless-direct")

if __name__=="__main__":unittest.main()
