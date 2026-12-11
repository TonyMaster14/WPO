import os,sys,tempfile,unittest,json,subprocess,socket,ssl,time,contextlib,threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    def test_gateway_with_actual_caddy_and_tls_passthrough(self):
        caddy=os.environ.get("WPO_CADDY_BIN")
        self.assertTrue(caddy,"Caddy binary must be supplied by CI")
        with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as stack:
            root=Path(d)
            def cert(name,stem):
                key=root/(stem+".key");pem=root/(stem+".pem")
                subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN="+name,"-addext","subjectAltName=DNS:"+name,"-keyout",str(key),"-out",str(pem)],
                    check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                return pem,key
            cert1,key1=cert("panel.example","panel")
            cert2,key2=cert("www.cloudflare.com","reality")
            def launch(args):
                proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                def stop():
                    if proc.poll() is None:
                        proc.terminate()
                        try:proc.wait(5)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
                    if proc.stdout:proc.stdout.close()
                stack.callback(stop)
                return proc
            config=root/"Caddyfile"
            config.write_text(gateway.caddy_text(
                "{\n admin off\n auto_https disable_redirects\n}\npanel.example {\n tls "+str(cert1)+" "+str(key1)+"\n respond \"{http.request.remote.host}\" 200\n}\n"))
            adapted=subprocess.check_output([caddy,"adapt","--config",str(config),"--adapter","caddyfile"],text=True)
            gateway.validate_adapted(json.loads(adapted))
            subprocess.run([caddy,"validate","--config",str(config),"--adapter","caddyfile"],check=True)
            cp=launch([caddy,"run","--config",str(config),"--adapter","caddyfile"])
            tls=launch(["openssl","s_server","-accept","127.0.0.1:18443","-cert",str(cert2),"-key",str(key2),"-www","-tls1_3","-quiet"])
            ha=root/"ha.cfg";ha.write_text(gateway.haproxy_text(public_port=24443).replace("bind 0.0.0.0:24443","bind 127.0.0.1:24443").replace("    user haproxy\n    group haproxy\n",""))
            hp=launch(["haproxy","-db","-f",str(ha)])
            def request(host,certificate,source="127.0.0.1"):
                context=ssl.create_default_context(cafile=str(certificate))
                with socket.create_connection(("127.0.0.1",24443),timeout=5,source_address=(source,0)) as raw:
                    with context.wrap_socket(raw,server_hostname=host) as sock:
                        sock.sendall(("GET / HTTP/1.1\r\nHost: "+host+"\r\nConnection: close\r\n\r\n").encode())
                        return sock.makefile("rb").read()
            for attempt in range(25):
                try:
                    response=request("panel.example",cert1,"127.0.0.2")
                    break
                except (OSError,ssl.SSLError):
                    if any(p.poll() is not None for p in (cp,tls,hp)):raise
                    time.sleep(.2)
            else: self.fail("HTTPS gateway never became ready")
            self.assertIn(b"200 OK",response)
            self.assertIn(b"127.0.0.2",response.split(b"\r\n\r\n",1)[1])
            response=request("www.cloudflare.com",cert2)
            self.assertIn(b"200 ok",response.lower())

    def test_real_xray_reality_client_through_gateway(self):
        binary=os.environ.get("WPO_XRAY_BIN")
        self.assertTrue(binary,"Pinned Xray binary must be supplied by CI")
        with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as stack:
            root=Path(d)
            cfg=ip.ensure_reality("1.1.1.1",root/"keys.json",xray=binary)
            self.assertNotEqual(cfg["private_key"],cfg["public_key"])
            def launch(name,args):
                logfile=stack.enter_context(open(root/(name+".log"),"w+"))
                proc=subprocess.Popen(args,stdout=logfile,stderr=subprocess.STDOUT)
                def stop():
                    if proc.poll() is None:
                        proc.terminate()
                        try:proc.wait(5)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
                stack.callback(stop)
                return proc
            class Echo(BaseHTTPRequestHandler):
                def do_GET(self):
                    body=b"WPO-REALITY-ROUNDTRIP"
                    self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
                def log_message(self,*args):pass
            echo=ThreadingHTTPServer(("127.0.0.1",0),Echo)
            thread=threading.Thread(target=echo.serve_forever,daemon=True);thread.start()
            def close_echo():
                echo.shutdown();echo.server_close();thread.join(2)
            stack.callback(close_echo)
            inbound=ip.inbound(cfg,[{"id":UUID}])
            server=root/"server.json"
            # Xray 26.7.28 blocks private destinations for VLESS by default.
            # Permit ONLY this isolated echo fixture in the test config. The
            # production configuration retains its private-network protection.
            server.write_text(json.dumps({"log":{"loglevel":"warning"},"inbounds":[inbound],"outbounds":[{"protocol":"freedom","tag":"direct","settings":{"finalRules":[{"action":"allow","network":"tcp","ip":["127.0.0.1/32"],"port":str(echo.server_port)}]}}]}))
            link=ip.link(cfg,UUID,"WPO")
            outbound=routing._vless_outbound(link)
            outbound["settings"]["vnext"][0].update(address="127.0.0.1",port=24443)
            client=root/"client.json"
            client.write_text(json.dumps({"log":{"loglevel":"warning"},"inbounds":[{"protocol":"socks","listen":"127.0.0.1","port":19080,"settings":{"auth":"noauth"}}],"outbounds":[outbound]}))
            for config in (server,client):
                subprocess.run([binary,"run","-test","-config",str(config)],check=True,timeout=20)
            server_process=launch("server",[binary,"run","-config",str(server)])
            ha=root/"ha.cfg";ha.write_text(gateway.haproxy_text(public_port=24443).replace("bind 0.0.0.0:24443","bind 127.0.0.1:24443").replace("    user haproxy\n    group haproxy\n",""))
            hp=launch("gateway",["haproxy","-db","-f",str(ha)])
            client_process=launch("client",[binary,"run","-config",str(client)])
            failures=[]
            for _ in range(5):
                if any(p.poll() is not None for p in (server_process,hp,client_process)):break
                try:
                    output=subprocess.check_output(["curl","-fsS","--noproxy","","--socks5-hostname","127.0.0.1:19080",
                        "--max-time","8","http://127.0.0.1:"+str(echo.server_port)+"/"],stderr=subprocess.STDOUT,timeout=10)
                    self.assertEqual(output,b"WPO-REALITY-ROUNDTRIP")
                    return
                except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
                    failures.append(repr(getattr(exc,'output',None)));time.sleep(.4)
            self.fail("Real Reality round-trip failed: "+repr(failures)+"\n"+"\n".join(p.name+": "+p.read_text(errors="replace")[-2000:] for p in root.glob("*.log")))

if __name__=="__main__":unittest.main()
