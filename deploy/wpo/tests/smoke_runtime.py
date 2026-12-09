#!/usr/bin/env python3
"""Exercise the published runtime image with the newly built release binary.

No live WPO servers, public DNS or ACME account needed. The test uses fresh
temporary databases and a self-signed fixture certificate, not production keys.
"""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

spec=importlib.util.spec_from_file_location("installer",Path(__file__).resolve().parents[1]/"install-wpo.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

IMAGE="ghcr.io/tonymaster14/wpo:wpo-0.4.29"
DOMAIN="smoke.example.com"

def docker(*args):
    return subprocess.check_output(["docker",*map(str,args)],text=True,stderr=subprocess.PIPE,timeout=120).strip()

def launch(name,root,binary,certs):
    root.mkdir(mode=0o700)
    docker("run","-d","--name",name,"-e","XUI_ENABLE_FAIL2BAN=false","-e","XUI_INIT_WEB_BASE_PATH=/",
           "-e","XUI_PORT=2053","-p","127.0.0.1::2053",
           "-v",f"{root}:/etc/x-ui","-v",f"{binary}:/app/x-ui:ro",
           "-v",f"{certs}:/etc/letsencrypt:ro",IMAGE)
    port=docker("port",name,"2053/tcp").rsplit(":",1)[1]
    return "http://127.0.0.1:"+port

def token(name):
    for _ in range(45):
        try:
            out=docker("exec",name,"/app/x-ui","setting","-getApiToken","-tokenName","smoke","-tokenScope","admin")
            values=[line.split(":",1)[1].strip() for line in out.splitlines() if line.startswith("apiToken:")]
            if len(values)==1 and values[0]:return values[0]
        except subprocess.CalledProcessError: pass
        time.sleep(2)
    raise RuntimeError("Fresh runtime did not initialize")

def wait_xray(base,auth):
    for _ in range(30):
        try:
            if m.api(base,auth,"server/status").get("xray",{}).get("state")=="running": return
        except (OSError,ValueError,RuntimeError): pass
        time.sleep(2)
    raise RuntimeError("Xray did not start with the standard profiles")

def main():
    binary=Path(sys.argv[1]).resolve(strict=True)
    suffix=secrets.token_hex(4)
    node="wpo-smoke-node-"+suffix
    panel="wpo-smoke-panel-"+suffix
    with tempfile.TemporaryDirectory(prefix="wpo-smoke-") as work:
        root=Path(work)
        certs=root/"certs"
        certdir=certs/"live"/DOMAIN
        certdir.mkdir(parents=True)
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                        "-subj","/CN="+DOMAIN,"-addext","subjectAltName=DNS:"+DOMAIN,
                        "-keyout",str(certdir/"privkey.pem"),"-out",str(certdir/"fullchain.pem")],
                       check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            nodebase=launch(node,root/"node",binary,certs)
            panelbase=launch(panel,root/"panel",binary,certs)
            nt=token(node);pt=token(panel)
            m.wait_api(nodebase,nt);m.wait_api(panelbase,pt)
            nodecfg=m.api(nodebase,nt,"setting/all",{})
            nodecfg["subEnable"]=False
            m.api(nodebase,nt,"setting/update",nodecfg)
            docker("restart",node)
            m.wait_api(nodebase,nt)
            m.profiles(nodebase,nt,DOMAIN)
            wait_xray(nodebase,nt)
            pair=m.standard_profiles(m.api(nodebase,nt,"inbounds/list"))
            assert all(not m.profile_members(row) for row in pair.values()),"Fresh node contains unexpected clients"
            cfg=m.api(panelbase,pt,"setting/all",{})
            cfg.update(m.initial_happ_settings())
            m.api(panelbase,pt,"setting/update",cfg)
            docker("restart",panel)
            m.wait_api(panelbase,pt)
            actual=m.api(panelbase,pt,"setting/all",{})
            assert all(actual.get(k)==v for k,v in m.initial_happ_settings().items()),"Happ settings not persisted"
            print("Fresh runtime: both 443 profiles, running Xray, separate panel DB and persisted Happ settings verified")
        finally:
            for name in (node,panel):
                subprocess.run(["docker","rm","-f","-v",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False,timeout=60)

if __name__=="__main__":main()
