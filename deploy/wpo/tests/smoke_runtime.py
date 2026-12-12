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
    return address(name)

def address(name):
    port=docker("port",name,"2053/tcp").rsplit(":",1)[1]
    return "http://127.0.0.1:"+port

def initialize(name):
    # Mirror the production installer's persisted port and base path.
    password=secrets.token_urlsafe(24)
    docker("exec",name,"/app/x-ui","setting","-username","admin","-password",password,
           "-port","2053","-webBasePath","/")
    docker("restart",name)
    return address(name)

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
            nodebase=initialize(node);panelbase=initialize(panel)
            nt=token(node);pt=token(panel)
            m.wait_api(nodebase,nt);m.wait_api(panelbase,pt)
            print("Initial authenticated APIs ready",flush=True)
            nodecfg=m.api(nodebase,nt,"setting/all",{})
            nodecfg["subEnable"]=False
            m.api(nodebase,nt,"setting/update",nodecfg)
            docker("restart",node)
            nodebase=address(node) # Docker may reassign an ephemeral published port.
            m.wait_api(nodebase,nt)
            print("Node API ready after restart",flush=True)
            m.profiles(nodebase,nt,DOMAIN)
            wait_xray(nodebase,nt)
            pair=m.standard_profiles(m.api(nodebase,nt,"inbounds/list"))
            assert all(not m.profile_members(row) for row in pair.values()),"Fresh node contains unexpected clients"
            reality=m.api_object(pair["vless"]["streamSettings"])["realitySettings"]
            assert reality["minClientVer"]=="1.0.0","REALITY version floor not persisted"
            runtime_cfg=json.loads(docker("exec",node,"cat","/app/bin/config.json"))
            runtime_reality=[ib["streamSettings"]["realitySettings"] for ib in runtime_cfg["inbounds"]
                             if ib.get("tag")=="in-443-tcp" and ib.get("streamSettings",{}).get("security")=="reality"]
            assert len(runtime_reality)==1 and runtime_reality[0].get("minClientVer")=="1.0.0","REALITY version floor missing in running configuration"
            cfg=m.api(panelbase,pt,"setting/all",{})
            cfg.update(m.initial_happ_settings())
            m.api(panelbase,pt,"setting/update",cfg)
            docker("restart",panel)
            panelbase=address(panel)
            m.wait_api(panelbase,pt)
            print("Panel API ready after restart",flush=True)
            actual=m.api(panelbase,pt,"setting/all",{})
            assert all(actual.get(k)==v for k,v in m.initial_happ_settings().items()),"Happ settings not persisted"
            assert actual.get("subProfileMode")=="builtin","Personal subscription page not enabled"
            # Verify the profile library and persisted settings through restart.
            library=m.api(panelbase,pt,"hosts/jsonProfiles")
            assert {x["id"] for x in library}=={"ru-fin","full-warp","ru-fin-warp"},"Missing built-in profiles"
            actual["subWpoProfiles"]=json.dumps([{"id":"smoke-custom","name":"Smoke profile","warp":False,"rules":json.dumps({"DirectSites":["domain:example.org"],"BlockSites":[]})}])
            m.api(panelbase,pt,"setting/update",actual)
            docker("restart",panel)
            panelbase=address(panel)
            m.wait_api(panelbase,pt)
            assert any(x["id"]=="smoke-custom" for x in m.api(panelbase,pt,"hosts/jsonProfiles")),"Profile not persisted"
            print("Fresh runtime: both 443 profiles, running Xray, separate panel DB and persisted Happ settings and profiles verified")
        except Exception:
            # Print only container health, not API payloads or credentials.
            for name in (node,panel):
                try:
                    print(name,docker("inspect","--format","{{.State.Status}} exit={{.State.ExitCode}}",name),docker("port",name),flush=True)
                except subprocess.CalledProcessError: pass
            raise
        finally:
            for name in (node,panel):
                subprocess.run(["docker","rm","-f","-v",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False,timeout=60)

if __name__=="__main__":main()
