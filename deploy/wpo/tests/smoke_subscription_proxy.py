#!/usr/bin/env python3
"""Real Nginx regression: large subscription response headers must survive proxying.

Use the installer's HTTP-level configuration and all three subscription locations,
with a synthetic upstream. No production subscription URL or credentials are used.
"""
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
from threading import Thread
import time
import urllib.request

spec=importlib.util.spec_from_file_location("installer",Path(__file__).resolve().parents[1]/"install-wpo.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

SAPPHIRE_HTML = b'<!doctype html><html><head><meta name="wpo-subscription-theme" content="sapphire"></head><body><div id="app"></div><script type="module" src="/assets/subpage-fixture.js"></script></body></html>'

class Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        html = self.path == '/sub/fixture?html=1'
        body = SAPPHIRE_HTML if html else b'[{"remarks":"WPO smoke fixture"}]'
        self.send_response(200)
        # 8 KiB is the application limit for the routing profile alone.
        # Additional metadata must fit in the same response buffer.
        self.send_header("Routing","happ://routing/onadd/"+"A"* (8192-len("happ://routing/onadd/")))
        self.send_header("Profile-Title","base64:V1BPIFZQTg==")
        self.send_header("Announce","B"*2048)
        self.send_header("Content-Type","text/html; charset=utf-8" if html else "application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args): pass

def main():
    name="wpo-proxy-smoke-"+secrets.token_hex(4)
    with ThreadingHTTPServer(("127.0.0.1",0),Upstream) as upstream, tempfile.TemporaryDirectory() as work:
        thread=Thread(target=upstream.serve_forever,daemon=True)
        thread.start()
        try:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            target="127.0.0.1:"+str(upstream.server_port)
            prefix=m.nginx_config("panel.example.com","node.example.com","sub.example.com").split(" server { listen 80",1)[0]
            paths=m.subscription_proxy().replace("panel:2096",target)+m.subscription_title_proxy(target,"/json/")+m.subscription_title_proxy(target,"/clash/")
            config=Path(work)/"nginx.conf"
            config.write_text(prefix+" server { listen 127.0.0.1:"+str(port)+"; "+paths+" } }\n")
            subprocess.run(["docker","run","-d","--name",name,"--network","host","-v",str(config)+":/etc/nginx/nginx.conf:ro","nginx:1.28-alpine"],check=True,capture_output=True,timeout=60)
            for path in ("/sub/fixture","/json/fixture","/clash/fixture"):
                for attempt in range(25):
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:"+str(port)+path,timeout=3) as response:
                            assert response.status==200
                            assert len(response.headers["Routing"])==8192
                            assert response.headers["Profile-Title"]=="base64:V1BPIFZQTg=="
                            assert response.read()==b'[{"remarks":"WPO smoke fixture"}]'
                        break
                    except OSError:
                        if attempt==24: raise
                        time.sleep(.2)
            with urllib.request.urlopen("http://127.0.0.1:"+str(port)+"/sub/fixture?html=1",timeout=3) as response:
                assert response.status==200
                assert response.read()==SAPPHIRE_HTML,"Nginx modified the embedded subscription HTML"
                assert len(response.headers["Routing"])==8192
            print("Nginx: subscription HTML unchanged; all three paths preserve 8 KiB routing header and metadata",flush=True)
        finally:
            subprocess.run(["docker","rm","-f",name],check=False,capture_output=True,timeout=30)
            upstream.shutdown()
            thread.join(timeout=3)

if __name__=="__main__":main()
