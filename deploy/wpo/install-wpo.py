#!/usr/bin/env python3
"""WPO installer for Ubuntu 24.04 LTS."""
import argparse
import fcntl
import signal
import base64
import gzip
import hashlib
import tempfile
import platform
from contextlib import contextmanager, ExitStack
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from threading import Thread
import getpass
import ipaddress
import socket
import re
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import tarfile
import urllib.request
import urllib.error
import http.cookiejar
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1]
spec = importlib.util.spec_from_file_location("sites", HERE / "prepare-sites.py")
sites = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sites)
ROOT = Path("/opt/wpo")
IMAGE = "wpo:0.4.29"
WPO_INBOUND_PORTS = (443, 9443, 8081, 8181, 9090, 10000)
WPO_EXTRA_PORTS = []  # Fresh installs expose only standard VPN port 443; retain legacy ports on updates.
LEGACY_RELAY_PORTS = {"9999:9999/tcp", "9999:9999/udp"}
COMPOSE = ["docker", "compose", "--project-name", "wpo", "-f", str(ROOT / "compose.json")]

INSTALL_LOG = Path("/var/log/wpo-install.log")
_install_log = None

@contextmanager
def install_logging():
    global _install_log
    fd = os.open(INSTALL_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as log:
        os.fchmod(log.fileno(), 0o600)
        _install_log = log
        try:
            yield
        finally:
            _install_log = None

def run(*args, capture=False, check=True):
    result = subprocess.run(args, check=False, text=True, stdout=subprocess.PIPE if capture else _install_log,
                            stderr=subprocess.PIPE if capture else _install_log)
    if check and result.returncode:
        # Never print arguments: CLI initialization can include credentials.
        raise RuntimeError(f"Команда {Path(args[0]).name} завершилась с кодом {result.returncode}")
    return result.stdout

def wait_dependencies(dependencies):
    if dependencies is not None:
        dependencies.result()


def local_image_present(image, dependencies=None):
    # On a fresh VPS Docker may not exist yet. Download the archive while
    # packages install, but do not load or tag an image until Docker is ready.
    if dependencies is not None and not dependencies.done():
        if not shutil.which("docker"):
            return False
    return bool(run("docker","image","inspect","--format","{{.Id}}",image,capture=True,check=False).strip())


def timed_step(label, fn, *args, **kwargs):
    started=time.monotonic()
    try:
        return fn(*args, **kwargs)
    finally:
        if _install_log is not None:
            _install_log.write(f"[WPO timing] {label}: {time.monotonic()-started:.1f} s\n")
            _install_log.flush()


def ensure_nginx_image(dependencies=None):
    image="nginx:1.28-alpine"
    if local_image_present(image, dependencies):
        wait_dependencies(dependencies)
        return
    print("Загрузка Nginx из GitHub...",flush=True)
    base="https://github.com/TonyMaster14/WPO/releases/download/wpo-nginx-1.28-alpine/"
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for name,limit in (("nginx-amd64.tar.gz",100*1024*1024),("nginx-amd64.tar.gz.sha256",1024)):
            with urllib.request.urlopen(base+name,timeout=30) as response, (tmp/name).open("wb") as out:
                total=0
                while chunk:=response.read(1024*1024):
                    total+=len(chunk)
                    if total>limit: raise RuntimeError("Слишком большой пакет Nginx")
                    out.write(chunk)
        expected=(tmp/"nginx-amd64.tar.gz.sha256").read_text().split()[0]
        with (tmp/"nginx-amd64.tar.gz").open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=expected:
                raise RuntimeError("Контрольная сумма Nginx не совпадает")
        wait_dependencies(dependencies)
        run("docker","load","-i",str(tmp/"nginx-amd64.tar.gz"))
        run("docker","image","inspect",image,capture=True)
    print("Nginx готов",flush=True)

def load_published_runtime(release_image, dependencies=None):
    """Use the verified GitHub release archive rather than GHCR on the VPS."""
    if local_image_present(release_image, dependencies):
        wait_dependencies(dependencies)
        run("docker","tag",release_image,IMAGE)
        print("Готовый образ уже загружен",flush=True)
        return
    tag=os.environ.get("WPO_RELEASE_TAG") or HERE.name
    if not re.fullmatch(r"wpo-app-[a-f0-9]{40}",tag):
        if os.environ.get("WPO_RELEASE_TAG"):
            raise RuntimeError("Некорректная версия сборки WPO")
        url="https://api.github.com/repos/TonyMaster14/WPO/releases/latest"
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"WPO"}),timeout=30) as response:
            release=json.load(response)
        tag=release.get("tag_name","")
        if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"wpo-app-[a-f0-9]{40}",tag):
            raise RuntimeError("Готовый образ WPO не опубликован")
    base="https://github.com/TonyMaster14/WPO/releases/download/"+tag+"/"
    print("Загрузка готового образа WPO из GitHub Releases...",flush=True)
    with tempfile.TemporaryDirectory() as work:
        tmp=Path(work)
        for name,limit in (("wpo-runtime-amd64.tar.gz",512*1024*1024),("wpo-runtime-amd64.tar.gz.sha256",1024)):
            with urllib.request.urlopen(base+name,timeout=60) as response, (tmp/name).open("wb") as out:
                total=0
                while chunk:=response.read(1024*1024):
                    total+=len(chunk)
                    if total>limit: raise RuntimeError("Слишком большой пакет образа WPO")
                    out.write(chunk)
        expected=(tmp/"wpo-runtime-amd64.tar.gz.sha256").read_text().split()[0]
        with (tmp/"wpo-runtime-amd64.tar.gz").open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=expected:
                raise RuntimeError("Контрольная сумма образа WPO не совпадает")
        wait_dependencies(dependencies)
        print("Образ WPO скачан, загрузка в Docker...",flush=True)
        run("docker","load","-i",str(tmp/"wpo-runtime-amd64.tar.gz"))
        run("docker","image","inspect",release_image,capture=True)
        run("docker","tag",release_image,IMAGE)
    print("Готовый образ загружен",flush=True)


def build_image(dependencies=None):
    release_image=os.environ.get("WPO_RELEASE_IMAGE","").strip()
    if release_image:
        if release_image == "ghcr.io/tonymaster14/wpo:wpo-0.4.29":
            load_published_runtime(release_image, dependencies)
            return
        wait_dependencies(dependencies)
        if not re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}",release_image):
            raise RuntimeError("Укажите готовый образ с SHA-256 digest в WPO_RELEASE_IMAGE")
        print("Загрузка готового образа панели и ноды...",flush=True)
        run("docker","pull",release_image)
        run("docker","tag",release_image,IMAGE)
        print("Готовый образ загружен",flush=True)
        return
    wait_dependencies(dependencies)
    machine=platform.machine().lower()
    arch={"x86_64":"amd64","aarch64":"arm64","armv7l":"arm","armv6l":"arm","i686":"386"}.get(machine)
    if not arch: raise RuntimeError("Неподдерживаемая архитектура: "+machine)
    variant={"armv7l":"v7","armv6l":"v6"}.get(machine,"")
    dockerfile=SOURCE/"deploy/docker/Dockerfile.fast" if (SOURCE/"internal/web/dist/index.html").is_file() else SOURCE/"deploy/docker/Dockerfile"
    run("docker","build","-f",str(dockerfile),"--build-arg","TARGETARCH="+arch,"--build-arg","TARGETVARIANT="+variant,"-t",IMAGE,str(SOURCE))

def write(path, content, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Set permissions before writing, including for credentials.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as out:
            fd = -1
            out.write(content)
    finally:
        if fd >= 0: os.close(fd)

def compose(*args, **kwargs):
    return run(*COMPOSE, *args, **kwargs)

def proxy(port, path="/"):
    backup_limits = "client_max_body_size 256m; proxy_read_timeout 600s;" if port=="panel:2053" and path=="/" else ""
    return f"""location {path} {{
 proxy_pass http://{port};
 proxy_http_version 1.1;
 {backup_limits}
 proxy_set_header Host $host;
 proxy_set_header X-Forwarded-Proto https;
 proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
 proxy_set_header Upgrade $http_upgrade;
 proxy_set_header Connection $connection_upgrade;
 }}"""

def subscription_title_proxy(port, path):
    return proxy(port,path).rstrip()[:-1] + """
 proxy_hide_header Profile-Title;
 add_header Profile-Title $wpo_profile_title;
 }"""

def subscription_proxy():
    # The release binary owns the Sapphire HTML and Vite assets.
    # Do not inject a second UI: the old overlay hid the React application.
    return subscription_title_proxy("panel:2096","/sub/")

def nginx_config(panel, node, sub, tls=True, node_site_direct=False):
    for domain in [x for x in (panel,node,sub) if x]:
        if sites.domain_name(domain) != domain: raise ValueError("Некорректный домен")
    http = """events {}
http {
 # Routing and subscription metadata share the upstream response header buffer.
 proxy_buffer_size 32k;
 proxy_buffers 8 32k;
 proxy_busy_buffers_size 64k;
 include /etc/nginx/mime.types;
 map $http_upgrade $connection_upgrade { default upgrade; '' close; }
 map $upstream_http_profile_title $wpo_profile_title { "" "base64:V1BPIFZQTg=="; "base64:" "base64:V1BPIFZQTg=="; default $upstream_http_profile_title; }
 server { listen 80; server_name _; location ^~ /.well-known/acme-challenge/ { root /acme; } location / { return 301 https://$host$request_uri; } }
"""
    if not tls:
        return http + "}\n"
    def server(domain, port, body):
        return f"""server {{ listen {port} ssl; server_name {domain};
 ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;
 ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 http2 on;
 {body}
 }}\n"""
    http += server(node, 9443, f"root /sites/{node}; index index.html; location ~ /\\. {{ deny all; }} location / {{ try_files $uri $uri/ =404; }}")
    http += server(node, 2053, proxy("node:2053", "/panel/api/") + f" location = / {{ return 302 https://{node}/; }} location / {{ return 404; }}")
    mappings = ""
    if panel:
        http += server(panel, 9443, f"location = /manifest.webmanifest {{ root /sites/{sub}; try_files $uri =404; default_type application/manifest+json; add_header Cache-Control no-cache; }} location ^~ /favicons/ {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-cache; }} location = /wpo-favicon-v15.ico {{ alias /sites/{sub}/favicon.ico; add_header Cache-Control no-cache; }} location = /favicon.ico {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-cache; }} location = /wpo-icon.png {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-cache; }} location = /wpo-icon.svg {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-cache; }} location = /wpo-panel.css {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }}" + " location = /wpo-panel.js { root /sites/"+sub+"; try_files $uri =404; add_header Cache-Control no-store; }" + proxy("panel:2053").rstrip()[:-1] + """
 proxy_set_header Accept-Encoding "";
 sub_filter_once off;
 sub_filter '<link rel="icon" type="image/svg+xml" href="/icons/wpo.svg">' '';
 proxy_hide_header Cache-Control;
 proxy_hide_header Expires;
 add_header Cache-Control "no-store, no-cache, must-revalidate" always;
 sub_filter '</head>' '<link rel="icon" href="/favicons/wpo-16x16.png?v=18" sizes="16x16" type="image/png"><link rel="icon" href="/favicons/wpo-32x32.png?v=18" sizes="32x32" type="image/png"><link rel="apple-touch-icon" href="/favicons/wpo-180x180.png?v=18" sizes="180x180"><link rel="stylesheet" href="/wpo-panel.css?v=23"><script defer src="/wpo-panel.js?v=23"></script></head>';
 }""")
        http += server(sub, 9443, f"root /sites/{sub}; index index.html; location = / {{ try_files /index.html =404; }} location / {{ return 404; }}" + proxy("panel:2096","/assets/") + " location = /wpo-sub.css { try_files $uri =404; } location = /wpo-sub.js { try_files $uri =404; }" + subscription_proxy() + subscription_title_proxy("panel:2096","/json/") + subscription_title_proxy("panel:2096","/clash/"))
        mappings = f"{panel} nginx:9443; {sub} nginx:9443;"
    if node_site_direct: mappings += f" {node} nginx:9443;"
    return http + "}\n" + f"""stream {{
 resolver 127.0.0.11 valid=10s ipv6=off;
 upstream node_https {{ zone node_https 64k; server node:443 resolve max_fails=1 fail_timeout=5s; server nginx:9443 resolve backup; }}
 map $ssl_preread_server_name $upstream {{ {mappings} default node_https; }}
 server {{ listen 443; ssl_preread on; proxy_pass $upstream; proxy_connect_timeout 10s; proxy_timeout 1h; }}
}}\n"""

def compose_config(panel, node, sub, tls=True):
    services = {"nginx": {"image":"nginx:1.28-alpine", "restart":"unless-stopped",
        "ports":["80:80"] + (["443:443/tcp", "2053:2053/tcp"] if tls else []),
        "volumes":[str(ROOT/"nginx.conf")+":/etc/nginx/nginx.conf:ro", str(ROOT/"sites")+":/sites:ro",
                   str(ROOT/"acme")+":/acme:ro","/etc/letsencrypt:/etc/letsencrypt:ro"]}}
    if tls:
        def runtime(name, ports):
            return {"image":IMAGE, "restart":"unless-stopped", "environment":{
                "XUI_ENABLE_FAIL2BAN":"false","XUI_INIT_WEB_BASE_PATH":"/","XUI_PORT":"2053"},
                "ports":ports, "volumes":[str(ROOT/name)+":/etc/x-ui","/etc/letsencrypt:/etc/letsencrypt:ro"]}
        services["node"] = runtime("node", ["127.0.0.1:12053:2053","443:443/udp"])
        if panel:
            services["panel"] = runtime("panel", ["127.0.0.1:12054:2053"])
            services["panel"]["volumes"].append(str(ROOT/"backup-control")+":/run/wpo-backup:ro")
    return {"services":services}

def api(base, token, endpoint, data=None):
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
    req=urllib.request.Request(base.rstrip("/")+"/panel/api/"+endpoint,
        data=None if data is None else json.dumps(data).encode(), headers=headers)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=180 if endpoint.startswith("nodes/replaceWPO/") else 20) as response:
        result=json.load(response)
    if not result.get("success"):
        raise RuntimeError("API отклонил запрос: "+endpoint)
    return result.get("obj")

def low_memory_install():
    try:
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        return int(mem["MemTotal"].split()[0]) < 1536 * 1024
    except (OSError, KeyError, ValueError):
        return False

def wait_initial_port(port):
    for _ in range(60):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2): pass
            return
        except OSError:
            time.sleep(2)
    raise RuntimeError("Служба не запустилась")

def configure_initial_credentials(name, username, password, port, low_memory=False):
    # Only used on fresh installations. Never reset credentials during updates.
    for attempt in range(3):
        wait_initial_port(port)
        try:
            env = ("-e", "GOMEMLIMIT=128MiB", "-e", "GOGC=50") if low_memory else ()
            out = compose("exec", "-T", *env, name, "/app/x-ui", "setting",
                          "-username", username, "-password", password,
                          "-port", "2053", "-webBasePath", "/", capture=True)
            if "Username and password updated successfully" not in out.splitlines():
                raise RuntimeError("Запись учётных данных не подтверждена")
            compose("restart", name)
            wait_initial_port(port)
            return
        except RuntimeError as err:
            if "137" in str(err):
                print("Docker: код 137 (SIGKILL). Проверьте память и SWAP.", flush=True)
            if attempt == 2:
                raise RuntimeError("Не удалось настроить учётные данные " + name + ". " + str(err)) from None
            print("Повторная настройка учётных данных...", flush=True)
            time.sleep(5)

def verify_panel_login(panel, username, password):
    # Exercise the same CSRF-protected HTTPS login as the browser.
    # No redirect following: never forward credentials to a different endpoint.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    base = "https://" + panel
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar), NoRedirect())
    for attempt in range(6):
        try:
            with opener.open(base + "/csrf-token", timeout=10) as response:
                csrf = json.load(response)
            break
        except (OSError, ValueError):
            if attempt == 5:
                raise RuntimeError("Панель не готова к проверке авторизации") from None
            time.sleep(2)
    if csrf.get("success") is not True or not isinstance(csrf.get("obj"), str) or not csrf["obj"]:
        raise RuntimeError("Не получен CSRF-токен панели")
    request = urllib.request.Request(base + "/login",
        data=json.dumps({"username":username,"password":password,"twoFactorCode":""}).encode(),
        headers={"Content-Type":"application/json","X-CSRF-Token":csrf["obj"]})
    try:
        with opener.open(request, timeout=20) as response:
            result = json.load(response)
    except (OSError, ValueError):
        raise RuntimeError("Не удалось проверить авторизацию панели") from None
    if result.get("success") is not True:
        raise RuntimeError("Панель не подтвердила вход с выданным паролем")
    # The login response must also have established a usable session.
    try:
        with opener.open(base + "/", timeout=10):
            pass
    except urllib.error.HTTPError as err:
        if err.code == 307 and err.headers.get("Location") in ("/panel/", base + "/panel/"):
            return
    except OSError:
        pass
    raise RuntimeError("Панель не подтвердила сессию администратора")

def get_token(name, scope, token_name="wpo-installer"):
    out=compose("exec","-T",name,"/app/x-ui","setting","-getApiToken","-tokenName",token_name,"-tokenScope",scope,capture=True)
    lines=[x.split(":",1)[1].strip() for x in out.splitlines() if x.startswith("apiToken:")]
    if len(lines)!=1 or not lines[0]:
        raise RuntimeError("Не удалось получить API-токен")
    return lines[0]

def wait_api(base, token):
    for _ in range(45):
        try: return api(base,token,"server/status")
        except Exception: time.sleep(2)
    raise RuntimeError("API не запустился")

def api_object(value):
    """The live API emits nested JSON objects; older APIs may use JSON strings."""
    if value is None or value=="": return {}
    if isinstance(value,str): value=json.loads(value)
    if not isinstance(value,dict): raise ValueError("Некорректный объект JSON в ответе API")
    return value


def standard_profiles(rows, node_id=None):
    """Recognize the two installer-created profiles, not just protocol names."""
    if not isinstance(rows,list): raise RuntimeError("API не вернул список подключений")
    found={}
    for row in rows:
        if not isinstance(row,dict) or row.get("nodeId") not in (None,0) and node_id is None:
            continue
        if node_id is not None and row.get("nodeId")!=node_id: continue
        if not row.get("enable") or row.get("port") not in WPO_INBOUND_PORTS: continue
        proto=row.get("protocol")
        if proto not in ("vless","hysteria"): continue
        stream=api_object(row.get("streamSettings"))
        tag=row.get("tag","")
        if node_id is not None: tag=tag.removeprefix(f"n{node_id}-")
        if proto=="vless":
            valid=(row.get("remark")=="VLESS Reality" and tag=="in-443-tcp"
                   and stream.get("network")=="tcp" and stream.get("security")=="reality")
        else:
            valid=(row.get("remark")=="Hysteria 2" and tag=="in-443-udp"
                   and stream.get("network")=="hysteria" and stream.get("security")=="tls"
                   and stream.get("hysteriaSettings",{}).get("version")==2)
        if not valid or proto in found: raise RuntimeError("Неоднозначное стандартное подключение: "+proto)
        found[proto]=row
    if set(found)!={"vless","hysteria"}: raise RuntimeError("Не подтверждены оба стандартных подключения WPO")
    return found


def profile_members(row):
    """Compare identities without ever logging keys or subscription IDs."""
    members={}
    for client in api_object(row.get("settings")).get("clients") or []:
        email=client.get("email")
        key=client.get("id") if row["protocol"]=="vless" else client.get("auth")
        if not email or not key or email in members:
            raise RuntimeError("Некорректная запись пользователя в подключении")
        members[email]=(key,client.get("subId",""))
    return members


def expected_new_members(base,token):
    """Capture existing standard profile membership before enrolling a new node."""
    nodes=api(base,token,"nodes/list")
    if not isinstance(nodes,list): raise RuntimeError("Не удалось прочитать список нод")
    rows=api(base,token,"inbounds/list")
    expected={"vless":{},"hysteria":{}}
    guids=[n.get("guid") for n in nodes if n.get("enable") and not n.get("transitive")]
    for n in nodes:
        guid=n.get("guid")
        if not (n.get("enable") and not n.get("transitive") and guid and guids.count(guid)==1
                and n.get("scheme")=="https" and n.get("port")==2053
                and n.get("tlsVerifyMode")=="verify" and n.get("inboundSyncMode")=="all"
                and not n.get("outboundTag")): continue
        try: pair=standard_profiles(rows,n["id"])
        except RuntimeError: continue
        for kind,row in pair.items():
            if row.get("originNodeGuid")!=guid: continue
            for email,identity in profile_members(row).items():
                if email in expected[kind] and expected[kind][email]!=identity:
                    raise RuntimeError("Несовпадающие идентификаторы пользователя в исходных подключениях")
                expected[kind][email]=identity
    return expected


def verify_registration(base,token,node,node_token,node_id,expected=None, *, attempts=60):
    """Wait for central adoption AND remote delivery, including existing users."""
    for attempt in range(attempts):
        try:
            nodes=api(base,token,"nodes/list")
            record=next((n for n in nodes if n.get("id")==node_id),None)
            if not record or record.get("address")!=node or not record.get("enable") or record.get("status")!="online" or record.get("configDirty"):
                raise RuntimeError("Нода ещё не синхронизирована")
            central=standard_profiles(api(base,token,"inbounds/list"),node_id)
            remote=standard_profiles(api("https://"+node+":2053",node_token,"inbounds/list"))
            for kind in central:
                if central[kind].get("port")!=remote[kind].get("port"):
                    raise RuntimeError("Общий порт подключения ещё не применён")
                a,b=profile_members(central[kind]),profile_members(remote[kind])
                if a!=b: raise RuntimeError("Привязки пользователей ещё не синхронизированы")
                if expected is not None and any(a.get(email)!=identity for email,identity in expected[kind].items()):
                    raise RuntimeError("Не подтверждён перенос существующих пользователей")
            status=api("https://"+node+":2053",node_token,"server/status")
            if status.get("xray",{}).get("state")!="running":
                raise RuntimeError("Xray ещё не запущен")
            print("Оба протокола и привязки пользователей синхронизированы.",flush=True)
            return
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as error:
            if attempt==attempts-1:
                raise RuntimeError("Не подтверждена готовность ноды и пользователей") from error
            time.sleep(2)


def register(base, token, node, node_token, name=None, replacement=None):
    if replacement is not None:
        payload={"expectedAddress":replacement["address"],"address":node,"apiToken":node_token}
        payload.update(replacement.get("route_choice",{}))
        return api(base,token,"nodes/replaceWPO/"+str(replacement["id"]),payload)
    return api(base,token,"nodes/add",{"name":name or node,"address":node,"scheme":"https","port":2053,
        "basePath":"/","apiToken":node_token,"enable":True,"tlsVerifyMode":"verify","inboundSyncMode":"all"})

def choose_replacement(base, token):
    rows=api(base,token,"nodes/list")
    if not isinstance(rows,list): raise RuntimeError("Не удалось получить список нод")
    candidates=[n for n in rows if isinstance(n,dict) and isinstance(n.get("id"),int)
                and n["id"]>0 and not n.get("transitive") and (not n.get("enable") or n.get("status")=="offline")]
    if not candidates: return None
    print("0. Добавить новую ноду",flush=True)
    for i,n in enumerate(candidates,1):
        print(f"{i}. Заменить {n['name']} — {n['address']} (сохранить привязки)",flush=True)
    while True:
        choice=input("Выберите новую или заменяемую ноду [0]: ").strip() or "0"
        if choice.isdecimal() and len(choice)<10 and 0<=int(choice)<=len(candidates):
            return candidates[int(choice)-1] if int(choice) else None
        print("Выберите номер из списка.",flush=True)

def choose_replacement_route(base, token, replacement):
    return {"direct": True}

def node_label(name, country):
    name=name.strip()
    country=country.strip().upper()
    if country and not re.fullmatch(r"[A-Z]{2}", country): raise ValueError("Код страны: две латинские буквы")
    if not name or len(name)>100 or any(ord(c)<32 for c in name): raise ValueError("Некорректное название ноды")
    return ("".join(chr(127397+ord(c)) for c in country)+" " if country else "")+name

def profiles(base, token, node, label=None):
    keys=api(base,token,"server/getNewX25519Cert")
    # Explicit REALITY client version floor for newly installed WPO profiles.
    reality={"network":"tcp","security":"reality","realitySettings":{"show":False,"target":"nginx:9443",
        "minClientVer":"1.0.0","serverNames":[node],"privateKey":keys["privateKey"],"shortIds":[secrets.token_hex(8)],"settings":{"publicKey":keys["publicKey"],"fingerprint":"chrome","serverName":node}}}
    hysteria={"network":"hysteria","security":"tls","tlsSettings":{"serverName":node,"minVersion":"1.3","maxVersion":"1.3","alpn":["h3"],"settings":{"fingerprint":""},
        "certificates":[{"certificateFile":f"/etc/letsencrypt/live/{node}/fullchain.pem",
                         "keyFile":f"/etc/letsencrypt/live/{node}/privkey.pem"}]},
        "hysteriaSettings":{"version":2,"udpIdleTimeout":60}}
    for name,protocol,stream in [("VLESS Reality","vless",reality),("Hysteria 2","hysteria",hysteria)]:
        settings={"clients":[]}
        if protocol=="vless": settings["decryption"]="none"
        else: settings["version"]=2
        api(base,token,"inbounds/add",{"remark":name,"enable":True,"listen":"0.0.0.0","port":443,
            "protocol":protocol,"shareAddrStrategy":"custom","shareAddr":node,
            "settings":json.dumps(settings),"streamSettings":json.dumps(stream),
            "sniffing":json.dumps({"enabled":True,"destOverride":["http","tls","quic"]})})
    api(base,token,"server/restartXrayService",{})


def warp_api(base, token, endpoint, data=None, timeout=90):
    """Xray controls in Build 90 accept form data, not JSON."""
    from urllib.parse import urlencode
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    request=urllib.request.Request(base.rstrip("/")+"/panel/api/"+endpoint,
        data=urlencode(data or {}).encode(),
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/x-www-form-urlencoded"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(request,timeout=timeout) as response:
        result=json.load(response)
    if not result.get("success"):
        raise RuntimeError("WARP: API отклонил запрос "+endpoint)
    return api_object(result.get("obj"))


def warp_key(value):
    """Normalize X25519 API keys to WireGuard standard base64."""
    raw=base64.b64decode(value+"="*((-len(value))%4),altchars=b"-_",validate=True)
    if len(raw)!=32:
        raise ValueError("WARP: неверная длина ключа")
    return base64.b64encode(raw).decode()


def build_warp_outbound(data, response):
    cfg=response["config"]
    peer=cfg["peers"][0]
    addresses=[]
    for family,bits in (("v4",32),("v6",128)):
        value=cfg["interface"]["addresses"].get(family)
        if value:
            addr=ipaddress.ip_address(value)
            if addr.version!=(4 if family=="v4" else 6):
                raise ValueError("WARP: неверный адрес туннеля")
            addresses.append(str(addr)+"/"+str(bits))
    if not addresses:
        raise ValueError("WARP: отсутствуют адреса туннеля")
    reserved=list(base64.b64decode(cfg.get("client_id") or data["client_id"],validate=True))
    if len(reserved)!=3:
        raise ValueError("WARP: неверный client_id")
    endpoint=peer["endpoint"]["host"]
    if not isinstance(endpoint,str) or not endpoint or ":" not in endpoint:
        raise ValueError("WARP: отсутствует endpoint")
    return {"tag":"warp","protocol":"wireguard",
        "streamSettings":{"sockopt":{"domainStrategy":"ForceIPv4v6"}},
        "targetStrategy":"ForceIPv4v6",
        "settings":{"mtu":1420,"secretKey":warp_key(data["private_key"]),
        "address":addresses,"reserved":reserved,"noKernelTun":True,
        "peers":[{"publicKey":warp_key(peer["public_key"]),"endpoint":endpoint}]}}


def warp_routed_template(template, outbound, tags):
    """Only VPN inbounds go via WARP; retain API and existing block rules."""
    if set(tags)!={"in-443-tcp","in-443-udp"}:
        raise ValueError("WARP: не подтверждены стандартные теги ноды")
    cfg=json.loads(json.dumps(template))
    outbounds=cfg["outbounds"]
    if not isinstance(outbounds,list) or not any(o.get("protocol")=="freedom" for o in outbounds):
        raise ValueError("WARP: не подтверждён исходный конфиг Xray")
    for item in outbounds:
        if item.get("tag")=="warp" and item.get("protocol")!="wireguard":
            raise ValueError("WARP: конфликт тега warp")
    cfg["outbounds"]=[o for o in outbounds if o.get("tag")!="warp"]+[outbound]
    blocked={o["tag"] for o in outbounds if o.get("protocol")=="blackhole"}
    rules=cfg.setdefault("routing",{}).get("rules",[])
    priority=[]; remainder=[]
    for rule in rules:
        # Re-applying must not accumulate rules. No alternate direct route
        # can win for these two VPN inbounds after the managed rule.
        if (rule.get("outboundTag")=="warp" and set(rule.get("inboundTag",[]))==set(tags)
                and set(rule)=={"type","inboundTag","network","outboundTag"}):
            continue
        if rule.get("outboundTag") in blocked or rule.get("outboundTag")=="api":
            priority.append(rule)
        else:
            remainder.append(rule)
    cfg["routing"]["rules"]=priority+[{"type":"field","inboundTag":list(tags),
        "network":"tcp,udp","outboundTag":"warp"}]+remainder
    return cfg


def configure_warp_egress(base, token):
    """Enroll and verify the WARP outbound before installing its route."""
    tags=[row["tag"] for row in standard_profiles(api(base,token,"inbounds/list")).values()]
    settings=warp_api(base,token,"xray/")
    previous=api_object(settings["xraySetting"])
    data=warp_api(base,token,"xray/warp/data")
    if data:
        response=warp_api(base,token,"xray/warp/config")
    else:
        keys=api(base,token,"server/getNewX25519Cert")
        registered=warp_api(base,token,"xray/warp/reg",
            {"privateKey":warp_key(keys["privateKey"]),"publicKey":warp_key(keys["publicKey"])})
        data=registered["data"]
        response=registered["config"]
    outbound=build_warp_outbound(data,response)
    candidate=warp_routed_template(previous,outbound,tags)
    def verify_outbound():
        result=warp_api(base,token,"xray/testOutbound",
            {"outbound":json.dumps(outbound),"allOutbounds":json.dumps(candidate["outbounds"]),"mode":"http"})
        egress=result.get("egress") or {}
        if not result.get("success") or egress.get("warp") not in ("on","plus"):
            raise RuntimeError("WARP: выход через Cloudflare не подтверждён")
        if not any(egress.get(k) for k in ("ipv4","ipv6")):
            raise RuntimeError("WARP: внешний IP не подтверждён")
    verify_outbound()
    warp_api(base,token,"xray/update",
        {"xraySetting":json.dumps(candidate),"outboundTestUrl":settings["outboundTestUrl"]})
    api(base,token,"server/restartXrayService",{})
    saved=api_object(warp_api(base,token,"xray/")["xraySetting"])
    verify_warp_routes(base,token,tags)
    if not any(o.get("tag")=="warp" and o.get("protocol")=="wireguard" for o in saved["outbounds"]):
        raise RuntimeError("WARP: сохранённый outbound не подтверждён")
    verify_outbound()
    print("Cloudflare WARP: выходной туннель и маршруты TCP/UDP проверены.",flush=True)


def verify_warp_routes(base,token,tags):
    for tag in tags:
        for network,port in (("tcp",443),("udp",443)):
            result=warp_api(base,token,"xray/routeTest",
                {"inboundTag":tag,"domain":"www.cloudflare.com","network":network,"port":str(port)})
            if not result.get("matched") or result.get("outboundTag")!="warp":
                raise RuntimeError("WARP: рабочий маршрут "+tag+"/"+network+" не подтверждён")


def warp_management():
    """Root-only management against the actual local VPN node, not the panel core."""
    state=api_object((ROOT/"state.json").read_text())
    if not state.get("panel"):
        raise RuntimeError("WARP доступен только на сервере панели с основной нодой")
    nodebase="http://127.0.0.1:12053"
    panelbase="http://127.0.0.1:12054"
    choice=input("WARP: 1 — включить/переподключить, 2 — отключить, 3 — проверить, 0 — выход: ").strip()
    if choice=="0": return
    if choice not in ("1","2","3"): raise RuntimeError("Неверный пункт")
    if choice=="1" and input("Вы принимаете условия Cloudflare WARP? [y/N]: ").strip().lower()!="y":
        return
    token=get_token("node","admin","wpo-warp-maintenance")
    paneltoken=get_token("panel","admin","wpo-warp-maintenance")
    tags=[row["tag"] for row in standard_profiles(api(nodebase,token,"inbounds/list")).values()]
    settings=warp_api(nodebase,token,"xray/")
    cfg=api_object(settings["xraySetting"])
    def managed(rule):
        return (rule.get("outboundTag")=="warp" and set(rule.get("inboundTag",[]))==set(tags)
                and set(rule)=={"type","inboundTag","network","outboundTag"})
    rules=cfg.get("routing",{}).get("rules",[])
    active=any(managed(r) for r in rules)
    saved=ROOT/"warp-happ-previous.json"
    if choice=="3":
        if not active:
            print("WARP Full: маршрут не включён."); return
        verify_warp_routes(nodebase,token,tags)
        outbound=next((o for o in cfg["outbounds"] if o.get("tag")=="warp"),None)
        if not outbound: raise RuntimeError("WARP: отсутствует outbound")
        result=warp_api(nodebase,token,"xray/testOutbound",
            {"outbound":json.dumps(outbound),"allOutbounds":json.dumps(cfg["outbounds"]),"mode":"http"})
        egress=result.get("egress") or {}
        if not result.get("success") or egress.get("warp") not in ("on","plus"):
            raise RuntimeError("WARP: выход через Cloudflare не подтверждён")
        print("WARP: "+str(egress.get("warp"))+"; IPv4: "+str(egress.get("ipv4","—"))+
              "; IPv6: "+str(egress.get("ipv6","—")),flush=True)
        return
    panelsettings=api(panelbase,paneltoken,"setting/all",{})
    if choice=="1":
        if not active and not saved.exists():
            write(saved,json.dumps({k:panelsettings.get(k) for k in ("subEnableRouting","subRoutingRules","subJsonRoutingRules")}),0o600)
        configure_warp_egress(nodebase,token)
        panelsettings.update({"subEnableRouting":False,"subRoutingRules":"","subJsonRoutingRules":""})
        api(panelbase,paneltoken,"setting/update",panelsettings)
    else:
        if active:
            if input("Отключить WARP и разрешить обычный выход через IP VPS? [y/N]: ").strip().lower()!="y":
                return
            cfg["routing"]["rules"]=[r for r in rules if not managed(r)]
            warp_api(nodebase,token,"xray/update",
                {"xraySetting":json.dumps(cfg),"outboundTestUrl":settings["outboundTestUrl"]})
            api(nodebase,token,"server/restartXrayService",{})
        if saved.exists():
            previous=api_object(saved.read_text())
            panelsettings.update({k:v for k,v in previous.items() if v is not None})
            api(panelbase,paneltoken,"setting/update",panelsettings)
            saved.unlink()
        print("WARP Full отключён.",flush=True)
    print("Обновите подписку в Happ и проверьте глобальный режим без прямых исключений.",flush=True)


def warp_happ_settings():
    # The server cannot route traffic that Happ already sends directly.
    # Do not silently attach the legacy RU-FIN bypass to a WARP-full install.
    return dict(initial_happ_settings(),subEnableRouting=False,
                subRoutingRules="",subJsonRoutingRules="")


def collect_domains(args):
    panel=sites.domain_name(args.panel or input("Домен панели: ")) if args.mode=="panel" else None
    sub=sites.domain_name(args.sub or input("Домен подписки: ")) if panel else None
    node=sites.domain_name(args.node or input("Домен ноды: "))
    domains=[x for x in [panel,node,sub] if x]
    if len(set(domains))!=len(domains): raise RuntimeError("Домены должны различаться")
    return panel,node,sub,domains


def collect_panel_credentials():
    """Ask for custom panel credentials after the installation domains."""
    while True:
        username=input("Логин панели: ").strip()
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", username):
            break
        print("Логин: 3–32 символа, латиница, цифры, точка, дефис или подчёркивание.",flush=True)
    while True:
        password=input("Пароль панели: ")
        if password.strip() and "\x00" not in password:
            return username,password
        print("Введите непустой пароль.",flush=True)


def check_addresses(domains, expected_ips, resolver=socket.getaddrinfo):
    expected={ipaddress.ip_address(ip) for ip in expected_ips}
    for d in domains:
        actual={ipaddress.ip_address(info[4][0]) for info in resolver(d,None)}
        if not actual or any(not ip.is_global for ip in actual):
            raise RuntimeError(f"Домен {d} не имеет корректного публичного DNS")
        if expected and not actual.issubset(expected):
            raise RuntimeError(f"Домен {d} указывает на другой IP: {', '.join(map(str, actual))}")
    return True

def preflight(domains, expected_ips, resume=False):
    if os.geteuid()!=0: raise RuntimeError("Запустите от root")
    if ROOT.exists() and not resume: raise RuntimeError("/opt/wpo уже существует; установка не перезаписывает данные")
    osrelease={}
    for line in Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            k,v=line.split("=",1); osrelease[k]=v.strip('"')
    if osrelease.get("ID")!="ubuntu" or osrelease.get("VERSION_ID")!="24.04":
        raise RuntimeError("WPO поддерживает Ubuntu 24.04 LTS")
    required_space = 4 if os.environ.get("WPO_RELEASE_IMAGE") else 10
    if shutil.disk_usage("/opt").free < required_space*1024**3:
        raise RuntimeError(f"Нужно минимум {required_space} ГиБ свободного места для установки")
    check_addresses(domains, expected_ips)
    # Check host ports across available IP families before any package changes.
    for port,kind in [(80,socket.SOCK_STREAM),(443,socket.SOCK_STREAM),(443,socket.SOCK_DGRAM),
                      (2053,socket.SOCK_STREAM),(12053,socket.SOCK_STREAM),(12054,socket.SOCK_STREAM)]:
        for family,addr in [(socket.AF_INET,"0.0.0.0"),(socket.AF_INET6,"::")]:
            try: sock=socket.socket(family,kind)
            except OSError:
                if family==socket.AF_INET6: continue
                raise
            with sock:
                if family==socket.AF_INET6: sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
                try: sock.bind((addr,port))
                except OSError as e:
                    if family==socket.AF_INET6 and e.errno in (97,99): continue
                    raise RuntimeError(f"Порт {port} занят или недоступен") from e
    print("Проверка Ubuntu, DNS, места и портов: готово",flush=True)

def stage(name):
    write(ROOT/"install-stage",name+"\n",0o600)
    print(name,flush=True)

OWNERSHIP = Path("/var/lib/wpo-install/ownership.json")
MANAGED_PACKAGES = ("docker.io", "docker-compose-v2", "certbot")

def installed_packages():
    return set(run("dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev}\n", capture=True).splitlines())

def package_present(name, packages):
    return any(row.startswith(name + " ii") for row in packages)

def record_ownership():
    if OWNERSHIP.exists():
        return
    packages = installed_packages()
    nginx_present = bool(shutil.which("docker") and run("docker","image","inspect","--format","{{.Id}}","nginx:1.28-alpine",capture=True,check=False).strip())
    write(OWNERSHIP, json.dumps({"packages":[p for p in MANAGED_PACKAGES if not package_present(p,packages)],"nginx":not nginx_present}),0o600)

def cleanup_dependencies(ownership):
    packages = set(ownership.get("packages", []))
    if shutil.which("docker"):
        other = any(run("docker",kind,"ls","-q",*extra,capture=True).strip() for kind,extra in (("container",["-a"]),("volume",[])))
        # Standard networks do not imply another workload; custom ones do.
        networks = run("docker","network","ls","--format","{{.Name}}",capture=True).splitlines()
        other = other or bool(set(networks)-{"bridge","host","none"})
        if ownership.get("nginx") and not other:
            images = run("docker","image","ls","--format","{{.Repository}}:{{.Tag}}",capture=True).splitlines()
            if "nginx:1.28-alpine" in images:
                run("docker","image","rm","nginx:1.28-alpine")
        remaining = run("docker","image","ls","-q",capture=True).strip()
        if other or remaining:
            packages.difference_update(("docker.io","docker-compose-v2"))
        elif "docker.io" in packages:
            run("docker","builder","prune","-a","-f")
            run("systemctl","disable","--now","docker.service","docker.socket")
    renewal = Path("/etc/letsencrypt/renewal")
    if any(renewal.glob("*.conf")):
        packages.discard("certbot")
    elif "certbot" in packages:
        run("systemctl","disable","--now","certbot.timer",check=False)
    present = installed_packages()
    remove = sorted(p for p in packages.intersection(MANAGED_PACKAGES) if package_present(p,present))
    if remove:
        run("apt-get","purge","-y",*remove)
    return remove

def collect_email(initial=None):
    email = initial
    while True:
        if email is None:
            email = input("Email ACME: ")
        email = email.strip()
        if (len(email) <= 254 and re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+@[A-Za-z0-9.-]+", email)):
            local, domain = email.rsplit("@", 1)
            if len(local) <= 64 and not local.startswith(".") and not local.endswith(".") and ".." not in local:
                try:
                    sites.domain_name(domain)
                    return email
                except ValueError:
                    pass
        print("Некорректный email. Введите действующий адрес латиницей.",flush=True)
        email = None

def issue_certificate(domain, email, index, total):
    print(f"[{index}/{total}] Установка сертификата: {domain}",flush=True)
    run("certbot","certonly","--webroot","-w",str(ROOT/"acme"),"-d",domain,"--cert-name",domain,"--email",email,
        "--agree-tos","--non-interactive","--keep-until-expiring")
    verify_certificate(domain)
    print("Сертификат установлен",flush=True)

class ACMEHandler(SimpleHTTPRequestHandler):
    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, fmt, *args):
        if _install_log is not None:
            _install_log.write((fmt % args) + "\n")
            _install_log.flush()


def require_app():
    binary = download_app()
    if binary is None:
        raise RuntimeError("Актуальное приложение WPO не опубликовано")
    return binary


class ACMEIPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        super().server_bind()


def prepare_components(domains,email, *, ipv6=False, site_job=None, dependency_job=None):
    """Overlap independent downloads, site preparation and ACME challenges.
    Certbot itself runs serially because its account/config directory is shared."""
    handler=partial(ACMEHandler,directory=str(ROOT/"acme"))
    with ExitStack() as stack:
        listeners=[stack.enter_context(ThreadingHTTPServer(("0.0.0.0",80),handler))]
        if ipv6:
            listeners.append(stack.enter_context(ACMEIPv6Server(("::",80),handler)))
        workers=[]
        try:
            for listener in listeners:
                worker=Thread(target=listener.serve_forever,daemon=True)
                worker.start()
                workers.append((listener,worker))
            with ThreadPoolExecutor(max_workers=5 if dependency_job else 4) as pool:
                dependencies=pool.submit(timed_step,"dependencies",dependency_job) if dependency_job else None
                image_args=(dependencies,) if dependencies is not None else ()
                nginx=pool.submit(timed_step,"nginx archive and load",ensure_nginx_image,*image_args)
                runtime=pool.submit(timed_step,"WPO archive and load",build_image,*image_args)
                app=pool.submit(timed_step,"application download",require_app)
                site=pool.submit(timed_step,"site preparation",site_job) if site_job else None
                wait_dependencies(dependencies)
                for i,domain in enumerate(domains,1):
                    timed_step("ACME certificate",issue_certificate,domain,email,i,len(domains))
                nginx.result()
                runtime.result()
                binary=app.result()
                if site: site.result()
                return binary
        finally:
            for listener,worker in workers:
                listener.shutdown()
                worker.join()


def prepare_node_components(node,email):
    return prepare_components([node],email)


def prepare_install_sites(node,sub,archive,language):
    sites.ensure_node_site(node,ROOT/"sites",archive,language=language)
    if sub: write_subscription_landing(sub)
    print("Сайты подготовлены",flush=True)


def verify_certificate(domain):
    certdir=Path("/etc/letsencrypt/live")/domain
    cert=certdir/"fullchain.pem"
    key=certdir/"privkey.pem"
    if not all(p.is_file() and p.stat().st_size for p in (cert,key)):
        raise RuntimeError(f"Сертификат или ключ не найден: {domain}")
    run("openssl","x509","-in",str(cert),"-checkend","0","-noout",capture=True)


def resumable_build(panel,node,sub,domains):
    try:
        return (not (ROOT/"state.json").exists() and not (ROOT/"credentials").exists()
            and not (ROOT/"node-local-credentials").exists()
            and (ROOT/"install-stage").read_text().strip() in ("Установка панели и ноды" if panel else "Установка ноды", "Выпуск сертификатов ACME")
            and json.loads((ROOT/"compose.json").read_text())==compose_config(panel,node,sub,False)
            and ((ROOT/"install-stage").read_text().strip()=="Выпуск сертификатов ACME"
                 or all((ROOT/"sites"/d/"index.html").is_file() for d in (node,sub) if d))
            and (not (ROOT/"sites").exists() or {p.name for p in (ROOT/"sites").iterdir() if p.is_dir()}<={d for d in (panel,node,sub) if d}))
    except (OSError,ValueError):
        return False

def report_node_installation(args, status):
    info=getattr(args,"installation_report",None)
    if not info: return
    base,token,node,label=info
    try:
        api(base,token,"nodes/installation",{"name":label,"address":node,"status":status})
    except Exception:
        # Status reporting must not prevent installation on older panels.
        if status=="installing":
            print("Панель пока не поддерживает отображение этапов установки.",flush=True)

def install(args):
    with install_logging():
        try:
            timed_step("complete installation",install_impl,args)
        except (Exception, KeyboardInterrupt):
            report_node_installation(args,"installationFailed")
            print("Журнал установки: "+str(INSTALL_LOG),flush=True)
            raise

def collect_site_language(initial=None, *, node_name="", node_domain=""):
    """Select a node template language, without IP lookups or prompts."""
    if initial in ("ru", "en"):
        return initial
    # Match location labels, not the domain's TLD or the language of its name.
    # A Finnish node may have a Russian name or share the same domain suffix.
    russian = r"(?:мск|москва|россия|рф|msk|moscow|moskva|moskow|moskov|russia|ru|rus|новосибирск|novosibirsk|nsk|нск)\d*"
    first_label = node_domain.split(".", 1)[0].casefold()
    name = node_name.casefold()
    if "🇷🇺" in name:
        return "ru"
    # Explicit non-Russian flags take precedence over a stale domain label.
    if re.search(r"[\U0001F1E6-\U0001F1FF]{2}", name):
        return "en"
    tokens = re.findall(r"[^\W_]+", name)
    if any(re.fullmatch(russian, token) for token in tokens):
        return "ru"
    if re.fullmatch(russian, first_label):
        return "ru"
    return "en"

def set_site_language(language, archive=None):
    state_path=ROOT/"state.json"
    state=json.loads(state_path.read_text())
    node=sites.domain_name(state["node"])
    sites.ensure_node_site(node,ROOT/"sites",archive,language=language,replace=True)
    state["site_language"]=language
    write(state_path,json.dumps(state),0o600)
    print("Язык шаблона сайта: "+("Русский" if language=="ru" else "Английский"),flush=True)


# Same base profile as internal/web/service/cascade_rufin.go.
def initial_happ_settings():
    profile = "{\"Name\":\"RU-FIN\",\"GlobalProxy\":\"true\",\"RouteOrder\":\"block-direct-proxy\",\"RemoteDNSType\":\"DoH\",\"RemoteDNSDomain\":\"https://cloudflare-dns.com/dns-query\",\"RemoteDNSIP\":\"1.1.1.1\",\"DomesticDNSType\":\"DoH\",\"DomesticDNSDomain\":\"https://common.dot.dns.yandex.net/dns-query\",\"DomesticDNSIP\":\"77.88.8.8\",\"DnsHosts\":{\"cloudflare-dns.com\":\"1.1.1.1\",\"common.dot.dns.yandex.net\":\"77.88.8.8\"},\"DirectSites\":[\"domain:tdm.mos.ru\",\"domain:avito.ru\",\"domain:gosuslugi.ru\",\"domain:mos.ru\",\"domain:2ip.io\",\"domain:ru\",\"domain:su\",\"domain:xn--p1ai\",\"geosite:category-ru\",\"geosite:private\",\"domain:connectivitycheck.gstatic.com\",\"domain:connectivitycheck.android.com\",\"domain:captive.apple.com\",\"domain:www.msftconnecttest.com\",\"domain:detectportal.firefox.com\",\"domain:common.dot.dns.yandex.net\",\"domain:yandex.ru\",\"domain:ya.ru\",\"domain:yandex.net\",\"domain:yastatic.net\",\"domain:yastat.net\",\"domain:yndx.net\",\"domain:mail.ru\",\"domain:vk.com\",\"domain:vk.ru\",\"domain:vk.me\",\"domain:vk.cc\",\"domain:vk.link\",\"domain:vkvideo.ru\",\"domain:vkuser.net\",\"domain:vkuservideo.net\",\"domain:vkuservideo.com\",\"domain:vkuseraudio.net\",\"domain:vkuseraudio.com\",\"domain:vkuserlive.net\",\"domain:vkuserlive.com\",\"domain:vk-cdn.net\",\"domain:vk-cdn.me\",\"domain:cdn-vk.net\",\"domain:vkcache.com\",\"domain:vkcdnservice.com\",\"domain:ok.ru\",\"domain:dzen.ru\",\"domain:rutube.ru\",\"domain:rambler.ru\",\"domain:sberbank.ru\",\"domain:sber.ru\",\"domain:tbank.ru\",\"domain:alfabank.ru\",\"domain:vtb.ru\",\"domain:gazprombank.ru\",\"domain:nalog.gov.ru\",\"domain:government.ru\",\"domain:kremlin.ru\",\"domain:ozon.ru\",\"domain:wildberries.ru\",\"domain:market.yandex.ru\",\"domain:2gis.ru\",\"domain:hh.ru\",\"domain:kinopoisk.ru\",\"domain:ivi.ru\",\"domain:okko.tv\",\"domain:kion.ru\",\"domain:mts.ru\",\"domain:megafon.ru\",\"domain:beeline.ru\",\"domain:tele2.ru\",\"domain:t2.ru\",\"domain:rt.ru\",\"domain:rostelecom.ru\",\"domain:domclick.ru\",\"domain:cian.ru\",\"domain:utair.ru\",\"domain:aeroflot.ru\",\"domain:rzd.ru\",\"domain:invitro.ru\",\"domain:gemotest.ru\",\"domain:prodoctorov.ru\",\"domain:kaspersky.ru\",\"domain:xn--d1aqf.xn--p1ai\",\"domain:vkplay.live\",\"domain:mradx.net\",\"domain:mvk.com\",\"domain:vkontakte.com\",\"domain:vkpay.com\",\"domain:vkmessenger.com\",\"domain:naydex.net\",\"domain:turbopages.org\",\"domain:yadi.sk\",\"domain:ya.cc\",\"domain:webvisor.com\",\"domain:webvisor.org\",\"domain:static-storage.net\",\"domain:yads.tech\",\"domain:ydb.tech\",\"domain:shedevrum.com\",\"domain:sourcecraft.dev\",\"domain:meteum.ai\",\"domain:yango.com\",\"domain:rdp-onedash.ru\",\"domain:my.hip.hosting\"],\"DirectIp\":[\"geoip:ru\",\"geoip:private\",\"77.88.8.8\",\"77.88.8.1\",\"127.0.0.0/8\",\"10.0.0.0/8\",\"172.16.0.0/12\",\"192.168.0.0/16\"],\"ProxySites\":[],\"ProxyIp\":[],\"BlockSites\":[],\"BlockIp\":[],\"DomainStrategy\":\"IPOnDemand\",\"FakeDNS\":\"false\"}"
    link = "happ://routing/onadd/" + base64.b64encode(profile.encode()).decode()
    return {"subHappAutoDetect": True, "subEnableRouting": True, "subProfileMode": "builtin",
            "subRoutingRules": link, "subJsonRoutingRules": link}

def show_panel_install_result(panel, username, password):
    """Show the custom panel credentials on a fresh interactive screen."""
    if sys.stdout.isatty() and os.environ.get("TERM", "") not in ("", "dumb"):
        # Clear the visible screen only; preserve terminal scrollback.
        print("\033[2J\033[H", end="", flush=True)
    width=54
    print("═"*width+"\n")
    print("Web Panel Online".center(width))
    print()
    print("УСТАНОВКА ЗАВЕРШЕНА ✓".center(width))
    print("\n"+"─"*width+"\n")
    print(f"  Панель:  https://{panel}")
    print(f"  Логин:   {username}")
    print(f"  Пароль:  {password}")
    print("\n"+"─"*width+"\n")
    print("Управление: sudo wpo".center(width))
    print("\n"+"═"*width,flush=True)


def prepare_install_dependencies():
    print("Подготовка зависимостей для установки и сертификатов...",flush=True)
    required=("docker.io","docker-compose-v2","certbot","ca-certificates","python3","openssl")
    present=installed_packages()
    missing=[p for p in required if not package_present(p,present)]
    if missing:
        timed_step("apt update",run,"apt-get","update")
        timed_step("apt install",run,"apt-get","install","-y","--no-install-recommends",*missing)
    timed_step("Docker service",run,"systemctl","enable","--now","docker")


def install_impl(args):
    panel,node,sub,domains=collect_domains(args)
    if getattr(args,"warp",False):
        if not panel:
            raise RuntimeError("WARP: режим предназначен только для панели с основной нодой")
        print("Cloudflare WARP: регистрация устройства требует принятия условий Cloudflare.")
        if input("Вы принимаете условия Cloudflare WARP? [y/N]: ").strip().lower()!="y":
            raise RuntimeError("WARP: согласие не подтверждено")
    panel_username,panel_password=collect_panel_credentials() if panel else (None,None)
    label=node_label(args.name or input("Название ноды ["+node+"]: ").strip() or node,
        "")
    language=collect_site_language(getattr(args,"site_language",None), node_name=label, node_domain=node)
    # Installation details remain in internal state; keep technical setup blocks off-screen.
    resume=resumable_build(panel,node,sub,domains)
    resume_acme=resume and (ROOT/"install-stage").read_text().strip()=="Выпуск сертификатов ACME"
    preflight(domains,args.expected_ip,resume=resume)
    ipv6=any(info[0]==socket.AF_INET6 for domain in domains for info in socket.getaddrinfo(domain,None))
    os.umask(0o022)  # Nginx workers must read ACME webroot and public assets.
    email=collect_email(args.email)
    remote=None; remote_token=None; replacement=None
    if not panel:
        remote="https://"+sites.domain_name(args.manager or input("Домен панели: "))
        remote_token=getpass.getpass("Ключ подключения из раздела Ноды → Добавить ноду: ").strip()
        if not remote_token: raise RuntimeError("Токен обязателен")
        api(remote,remote_token,"server/status")
        replacement=choose_replacement(remote,remote_token)
        if replacement is not None:
            replacement=dict(replacement,route_choice=choose_replacement_route(remote,remote_token,replacement))
        args.installation_report=(remote,remote_token,node,label)
        report_node_installation(args,"installing")
    binary=None
    if resume_acme:
        print("Продолжение установки с выпуска сертификатов.",flush=True)
        binary=prepare_components(domains,email,ipv6=ipv6,site_job=partial(prepare_install_sites,node,sub,args.archive,language),
                                  dependency_job=prepare_install_dependencies if not panel else None)
    elif resume:
        print("Продолжение установки после ошибки сборки.",flush=True)
        for i,d in enumerate(domains,1):
            verify_certificate(d)
            print(f"[{i}/{len(domains)}] Сертификат установлен: {d}",flush=True)
        print(f"Все сертификаты установлены: {len(domains)}/{len(domains)}.",flush=True)
    else:
        record_ownership()
        # Panel installation keeps its existing order. A node can overlap
        # dependency installation with the independent release downloads.
        if panel:
            prepare_install_dependencies()
        ROOT.mkdir(mode=0o700)
        stage("Подготовка сайтов")
        (ROOT/"acme").mkdir()
        (ROOT/"node").mkdir()
        if panel: (ROOT/"panel").mkdir()
        stage("Выпуск сертификатов ACME")
        # HTTP-only ACME listener. The same webroot is retained for renewals.
        write(ROOT/"nginx.conf",nginx_config(panel,node,sub,False))
        write(ROOT/"compose.json",json.dumps(compose_config(panel,node,sub,False),indent=2))
        binary=prepare_components(domains,email,ipv6=ipv6,site_job=partial(prepare_install_sites,node,sub,args.archive,language),
                                  dependency_job=prepare_install_dependencies if not panel else None)
        print(f"Все сертификаты установлены: {len(domains)}/{len(domains)}.",flush=True)
    if resume: sites.ensure_node_site(node,ROOT/"sites",args.archive,language=language)
    stage("Установка панели и ноды" if panel else "Установка ноды")
    print("Загрузка и запуск компонентов..." if os.environ.get("WPO_RELEASE_IMAGE") else "Сборка и запуск компонентов...",flush=True)
    if binary is None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            image=pool.submit(build_image)
            app=pool.submit(require_app)
            image.result()
            binary=app.result()
    write(ROOT/"nginx.conf",nginx_config(panel,node,sub))
    config = compose_config(panel,node,sub)
    # Fresh installations must use the same released application as updates.
    for name in (["node","panel"] if panel else ["node"]):
        config["services"][name]["volumes"].append(str(binary)+":/app/x-ui:ro")
    if panel: (ROOT/"backup-control").mkdir(mode=0o700,exist_ok=True)
    write(ROOT/"compose.json",json.dumps(config,indent=2))
    stage("Настройка учётных данных")
    # Start and configure one service at a time; reduce first-start memory peaks.
    low_memory = low_memory_install()
    node_password=secrets.token_urlsafe(32)
    if panel:
        write(ROOT/"credentials",f"https://{panel}\n{panel_username}\n{panel_password}\n",0o600)
    write(ROOT/"node-local-credentials",f"admin\n{node_password}\n",0o600)
    compose("up","-d","--pull","never","node")
    timed_step("node credentials",configure_initial_credentials,"node", "admin", node_password, 12053, low_memory)
    if panel:
        if low_memory:
            compose("stop","node")
        compose("up","-d","--pull","never","panel")
        configure_initial_credentials("panel", panel_username, panel_password, 12054, low_memory)
        if low_memory:
            compose("start","node")
            wait_initial_port(12053)
    stage("Создание подключений")
    node_token=get_token("node","admin")
    nodebase="http://127.0.0.1:12053"
    wait_api(nodebase,node_token)
    node_settings=api(nodebase,node_token,"setting/all",{})
    node_settings["subEnable"]=False
    api(nodebase,node_token,"setting/update",node_settings)
    compose("restart","node")
    wait_api(nodebase,node_token)
    if panel: compose("run","--rm","--no-deps","nginx","nginx","-t")
    compose("up","-d","--pull","never","nginx")
    profiles(nodebase,node_token,node,label)
    if getattr(args,"warp",False):
        stage("Настройка Cloudflare WARP")
        configure_warp_egress(nodebase,node_token)
    compose("exec","-T","nginx","nginx","-t")
    if panel:
        remote="http://127.0.0.1:12054"
        remote_token=get_token("panel","admin")
        wait_api(remote,remote_token)
        settings=api(remote,remote_token,"setting/all",{})
        settings.update({"subEnable":True,"subDomain":sub,"subTitle":"WPO VPN","remarkTemplate":"{{HOST}}","subInfoNodeEnable":False,"subHappNoLimit":False,"subPath":"/sub/","subJsonPath":"/json/","subClashPath":"/clash/",
                         "subURI":"https://"+sub+"/sub/","subJsonURI":"https://"+sub+"/json/",
                         "subClashURI":"https://"+sub+"/clash/"})
        happ_settings=warp_happ_settings() if getattr(args,"warp",False) else initial_happ_settings()
        if getattr(args,"warp",False):
            write(ROOT/"warp-happ-previous.json",json.dumps({k:initial_happ_settings()[k] for k in ("subEnableRouting","subRoutingRules","subJsonRoutingRules")}),0o600)
        settings.update(happ_settings)
        api(remote,remote_token,"setting/update",settings)
        compose("restart","panel")
        wait_api(remote,remote_token)
        actual=api(remote,remote_token,"setting/all",{})
        for key,value in happ_settings.items():
            if actual.get(key)!=value: raise RuntimeError("Не подтверждена настройка Happ: "+key)
    stage("Регистрация и проверка ноды")
    report_node_installation(args,"registering")
    # Rotate the bootstrap admin token into least-privilege node-sync.
    node_token=get_token("node","node-sync")
    expected=expected_new_members(remote,remote_token) if not panel and replacement is None else None
    registered=register(remote,remote_token,node,node_token,label,replacement=replacement)
    node_id=registered.get("id") if isinstance(registered,dict) else None
    if not node_id: raise RuntimeError("Не подтверждён ID зарегистрированной ноды")
    timed_step("node registration and sync",verify_registration,remote,remote_token,node,node_token,node_id,expected)
    if getattr(args,"warp",False):
        verify_warp_routes(nodebase,get_token("node","admin","wpo-warp-maintenance"),["in-443-tcp","in-443-udp"])
    timed_step("node site verification",verify_node_site,node)
    if panel:
        verify_panel_assets({"panel":panel,"sub":sub})
    print("HTTPS, сайты, логотип и интерфейс проверены.",flush=True)
    if replacement is not None:
        print("Старая запись ноды и привязки сохранены.",flush=True)

    # Persist renewal hook and settings only after API registration succeeds.
    write(Path("/etc/letsencrypt/renewal-hooks/deploy/wpo.sh"),
          "#!/bin/sh\nset -eu\n"+ " ".join(COMPOSE)+" exec -T nginx nginx -s reload\n"+
          " ".join(COMPOSE)+" restart node\n",0o755)
    run("systemctl","enable","--now","certbot.timer")
    run("systemctl","is-active","--quiet","certbot.timer")
    print("Автоматическое продление сертификатов включено.",flush=True)
    write(ROOT/"state.json",json.dumps({"panel":panel,"node":node,"sub":sub,"image":IMAGE,"site_language":language}),0o600)
    if panel:
        setup_full_backup()
        stage("Проверка авторизации")
        verify_panel_login(panel, panel_username, panel_password)
        print("Вход в панель проверен.", flush=True)
    write(ROOT/"install-stage","complete\n",0o600)
    if panel:
        write(ROOT/"credentials",f"https://{panel}\n{panel_username}\n{panel_password}\n",0o600)
        show_panel_install_result(panel,panel_username,panel_password)
    else:
        report_node_installation(args,"complete")
        print("\n"+"═"*54+"\n  Web Panel Online\n  НОДА УСТАНОВЛЕНА\n"+"═"*54,flush=True)
        print(f"Нода: {label} · {node}\nПанель: {remote}")
        print("Подключения: VLESS Reality и Hysteria 2")
        print("Управление установкой: sudo wpo\n"+"─"*54,flush=True)

@contextmanager
def maintenance_lock():
    fd=os.open("/run/lock/wpo-maintenance.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError("Уже выполняется операция WPO")
        yield
    finally:
        os.close(fd)

def backup_filter(config):
    # Keep every binary referenced by the saved configuration, not obsolete builds.
    active=set()
    for service in config["services"].values():
        for volume in service.get("volumes",[]):
            if isinstance(volume,str) and ":/app/x-ui" in volume:
                active.add(Path(volume.split(":",1)[0]).name)
    def accept(info):
        parts=Path(info.name).parts
        if len(parts)>2 and parts[:2]==("wpo","runtime") and parts[2] not in active:
            return None
        return info
    return accept

def backup():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    config=json.loads((ROOT/"compose.json").read_text())
    dest=Path("/var/backups/wpo")
    dest.mkdir(parents=True,exist_ok=True,mode=0o700)
    path=dest/("wpo-"+time.strftime("%Y%m%d-%H%M%S")+".tar.gz")
    # Snapshot consistent files while stopped, then compress with services running.
    print("Резервное копирование: подготовка снимка данных...",flush=True)
    with tempfile.TemporaryDirectory(prefix=".snapshot-",dir=dest) as tmp:
        snapshot=Path(tmp)/"snapshot.tar"
        try:
            compose("stop")
            with tarfile.open(snapshot,"w") as archive:
                archive.add(ROOT,arcname="wpo",recursive=True,filter=backup_filter(config))
        finally:
            compose("up","-d","--pull","never")
        print("Службы запущены. Сжатие резервной копии...",flush=True)
        packed=Path(tmp)/"backup.tar.gz"
        fd=os.open(packed,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"wb") as out:
            with gzip.GzipFile(fileobj=out,mode="wb",compresslevel=1) as zipped, snapshot.open("rb") as src:
                shutil.copyfileobj(src,zipped,1024*1024)
            out.flush()
            os.fsync(out.fileno())
        os.link(packed,path)  # Atomic publication, never overwrite a prior backup.
    print("Резервная копия данных:",path,flush=True)

def download_app():
    tag_hint = os.environ.get("WPO_RELEASE_TAG")
    if tag_hint and not re.fullmatch(r"wpo-app-[a-f0-9]{40}", tag_hint):
        raise RuntimeError("Некорректная версия сборки WPO")
    base = "https://api.github.com/repos/TonyMaster14/WPO/releases/" + ("tags/"+tag_hint if tag_hint else "latest")
    try:
        with urllib.request.urlopen(urllib.request.Request(base, headers={"User-Agent":"WPO"}), timeout=30) as response:
            release = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code==404: return None
        raise
    if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"wpo-app-[a-f0-9]{40}", release.get("tag_name", "")):
        raise RuntimeError("Готовое обновление приложения пока не опубликовано")
    assets = {a["name"]:a for a in release["assets"]}
    tag = release["tag_name"]
    if tag_hint and tag != tag_hint:
        raise RuntimeError("Версия приложения не соответствует версии установщика")
    runtime = ROOT/"runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    binary = runtime/tag
    if binary.is_file():
        return binary
    with tempfile.TemporaryDirectory(dir=runtime) as tmp:
        tmp=Path(tmp)
        for name, limit in (("wpo-amd64.gz", 150*1024*1024), ("wpo-amd64.gz.sha256", 1024)):
            url=assets[name]["browser_download_url"]
            expected="https://github.com/TonyMaster14/WPO/releases/download/"+tag+"/"+name
            if url != expected:
                raise RuntimeError("Некорректная ссылка обновления")
            with urllib.request.urlopen(url, timeout=60) as response, (tmp/name).open("wb") as out:
                total=0
                while chunk:=response.read(1024*1024):
                    total+=len(chunk)
                    if total>limit: raise RuntimeError("Слишком большой файл обновления")
                    out.write(chunk)
        digest=(tmp/"wpo-amd64.gz.sha256").read_text().split()[0]
        with (tmp/"wpo-amd64.gz").open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                raise RuntimeError("Контрольная сумма обновления не совпадает")
        with gzip.open(tmp/"wpo-amd64.gz","rb") as src, (tmp/"x-ui").open("wb") as out:
            total=0
            while chunk:=src.read(1024*1024):
                total+=len(chunk)
                if total>400*1024*1024: raise RuntimeError("Слишком большой бинарный файл")
                out.write(chunk)
        with (tmp/"x-ui").open("rb") as f:
            if f.read(4)!=b"\x7fELF": raise RuntimeError("Некорректный бинарный файл")
        (tmp/"x-ui").chmod(0o755)
        (tmp/"x-ui").rename(binary)
    return binary

def write_subscription_landing(domain):
    target=ROOT/"sites"/sites.domain_name(domain)
    target.mkdir(parents=True,exist_ok=True)
    write(target/"wpo-panel.js", "(() => {\n const expirySelector='.client-form-modal input[id$=\"-expiry\"]';\n const renameUsers=()=>{\n  const labels={'Клиенты':'Пользователи','Добавить клиента':'Добавить пользователя','Редактировать клиента':'Редактировать пользователя','Создать клиента':'Создать пользователя'};\n  for(const el of document.querySelectorAll('.ant-menu-title-content,.ant-breadcrumb-link,.ant-modal-title')){\n   const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);let n;\n   while(n=walker.nextNode()){const label=n.nodeValue.trim();if(labels[label])n.nodeValue=n.nodeValue.replace(label,labels[label]);}\n  }\n };\n let popup=null, active=null, shade=null; const initialized=new WeakSet();\n const closeCalendar=()=>{if(popup)popup.remove();if(shade)shade.remove();shade=null;popup=null;active=null;};\n const openCalendar=input=>{\n  if(active===input&&popup){closeCalendar();return;}\n  closeCalendar();active=input;\n  const key=Object.keys(input).find(k=>k.startsWith('__reactFiber$'));\n  let f=key&&input[key], callback=null, sample=null, factory=null;\n  while(f){const p=f.memoizedProps||{};if(p.generateConfig?.getNow)factory=p.generateConfig;if(p.id===input.id&&typeof p.onChange==='function'&&'value' in p&&!p.generateConfig){callback=p.onChange;sample=p.value;}f=f.return;}\n  const current=sample&&Number(sample.valueOf());let selected=new Date(current||Date.now());\n  if(!Number.isFinite(+selected))selected=new Date();\n  let view=new Date(selected.getFullYear(),selected.getMonth(),1);\n  popup=document.createElement('section');popup.className='wpo-calendar';popup.setAttribute('role','dialog');popup.setAttribute('aria-label','Дата окончания');\n  popup.innerHTML='<div class=\"wpo-cal-title\">Дата окончания <button type=\"button\" data-close aria-label=\"Закрыть\">×</button></div><div class=\"wpo-cal-body\"><div class=\"wpo-expiry-presets\"></div><div class=\"wpo-cal-main\"><div class=\"wpo-cal-nav\"><button type=\"button\" data-prev aria-label=\"Предыдущий месяц\">‹</button><strong></strong><button type=\"button\" data-next aria-label=\"Следующий месяц\">›</button></div><div class=\"wpo-cal-grid\"></div></div></div><div class=\"wpo-cal-footer\"><label aria-label=\"Время\"><input aria-label=\"Время\" type=\"time\" step=\"60\" required></label><button type=\"button\" data-apply aria-label=\"Подтвердить дату и время\">✓</button></div><div class=\"wpo-cal-error\" role=\"alert\"></div>';\n  shade=document.createElement('div');shade.className='wpo-cal-shade';shade.onclick=closeCalendar;document.body.append(shade,popup);\n  const root=popup,q=x=>root.querySelector(x),pad=n=>String(n).padStart(2,'0'),time=q('input');\n  time.value=pad(selected.getHours())+':'+pad(selected.getMinutes());\n  const button=(label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;return b;};\n  const render=()=>{q('strong').textContent=new Intl.DateTimeFormat('ru',{month:'long',year:'numeric'}).format(view);const grid=q('.wpo-cal-grid');grid.replaceChildren();for(const label of ['Пн','Вт','Ср','Чт','Пт','Сб','Вс']){const e=document.createElement('span');e.textContent=label;grid.append(e);}const offset=(view.getDay()+6)%7;for(let i=0;i<42;i++){const d=new Date(view.getFullYear(),view.getMonth(),i-offset+1);const el=button(d.getDate(),()=>{selected=d;view=new Date(d.getFullYear(),d.getMonth(),1);render();});if(d.toDateString()===new Date().toDateString())el.classList.add('today');if(d.getDay()===0||d.getDay()===6)el.classList.add('weekend');if(d.getMonth()!==view.getMonth())el.classList.add('muted');if(d.toDateString()===selected.toDateString())el.classList.add('selected');grid.append(el);}};\n  for(const [label,n] of [['+1 месяц',1],['+3 месяца',3],['+1 год',12],['До 2099 года',-1]])q('.wpo-expiry-presets').append(button(label,()=>{const d=new Date();if(n<0)d.setFullYear(2099,11,31);else{const day=d.getDate();d.setDate(1);d.setMonth(d.getMonth()+n);d.setDate(Math.min(day,new Date(d.getFullYear(),d.getMonth()+1,0).getDate()));}selected=d;view=new Date(d.getFullYear(),d.getMonth(),1);render();}));\n  q('[data-prev]').onclick=()=>{view.setMonth(view.getMonth()-1);render();};q('[data-next]').onclick=()=>{view.setMonth(view.getMonth()+1);render();};q('[data-close]').onclick=closeCalendar;\n  q('[data-apply]').onclick=()=>{if(!time.reportValidity())return;const [h,m]=time.value.split(':').map(Number);selected.setHours(h,m,0,0);try{if(!callback)throw Error();const d=sample||factory?.getNow();callback(d&&typeof d.year==='function'?d.date(1).year(selected.getFullYear()).month(selected.getMonth()).date(selected.getDate()).hour(h).minute(m).second(0).millisecond(0):new Date(selected));closeCalendar();}catch{q('.wpo-cal-error').textContent='Не удалось сохранить дату. Выберите её штатным календарём.';closeCalendar();input.focus();}};\n  render();q('[data-prev]').focus();\n };\n document.addEventListener('click',e=>{const picker=e.target.closest('.client-form-modal .ant-picker');const input=picker?.querySelector('input[id$=\"-expiry\"]');if(input&&!input.disabled&&!e.target.closest('.ant-picker-clear')){e.preventDefault();e.stopPropagation();openCalendar(input);}else if(popup&&!popup.contains(e.target))closeCalendar();},true);\n document.addEventListener('keydown',e=>{if(e.key==='Escape'&&popup){e.stopPropagation();closeCalendar();}else if(e.target.matches(expirySelector)&&['Enter',' '].includes(e.key)){e.preventDefault();e.stopPropagation();openCalendar(e.target);}},true);\n const enhanceExpiry=()=>{if(active&&!active.isConnected)closeCalendar();for(const input of document.querySelectorAll(expirySelector)){const picker=input.closest('.ant-picker'),item=input.closest('.ant-form-item');if(!picker)continue;if(!picker.classList.contains('wpo-expiry-field'))picker.classList.add('wpo-expiry-field');const label=item?.querySelector('label[for]');if(label&&label.textContent.trim()==='Срок действия')label.textContent='Дата окончания';const wrap=item?.querySelector('.ant-form-item-control-input-content');if(wrap&&!wrap.querySelector('.wpo-expiry-note')){const note=document.createElement('div');note.className='wpo-expiry-note';note.textContent='Дата и время, когда закончится подписка пользователя.';wrap.prepend(note);}if(!initialized.has(input)){initialized.add(input);const title=input.closest('.ant-modal')?.querySelector('.ant-modal-title')?.textContent||'';if(!input.value&&/Добавить|Создать/.test(title)){let f=input[Object.keys(input).find(k=>k.startsWith('__reactFiber$'))],cb=null;while(f){const p=f.memoizedProps||{};if(p.id===input.id&&typeof p.onChange==='function'&&'value' in p&&!p.generateConfig)cb=p.onChange;f=f.return;}if(cb){const tomorrow=new Date();tomorrow.setDate(tomorrow.getDate()+1);tomorrow.setSeconds(0,0);try{cb(tomorrow);}catch{}}}}if(!input.placeholder)input.placeholder='Выберите дату и время';const match=input.value.match(/^(\\d{4})-(\\d{2})-(\\d{2})[ T](\\d{2}):(\\d{2})/);let display=picker.querySelector('.wpo-expiry-display');if(!display){display=document.createElement('span');display.className='wpo-expiry-display';picker.append(display);}const value=match?new Intl.DateTimeFormat('ru',{day:'numeric',month:'long',year:'numeric'}).format(new Date(+match[1],+match[2]-1,+match[3])).replace(/ г\\.$/,'')+' · '+match[4]+':'+match[5]:'';if(display.textContent!==value)display.textContent=value;picker.classList.toggle('wpo-expiry-formatted',!!value);}};\n const hideHostEndpoint=()=>{for(const table of document.querySelectorAll('.hosts-card table')){const heads=Array.from(table.querySelectorAll('thead tr:first-child > th'));const i=heads.findIndex(x=>/^(Конечная точка|Endpoint)$/i.test(x.textContent.trim()));if(i<0)continue;for(const row of table.querySelectorAll('thead tr,tbody tr')){const cell=row.children[i];if(cell&&cell.colSpan===1&&!cell.classList.contains('wpo-host-endpoint'))cell.classList.add('wpo-host-endpoint');}const col=table.querySelectorAll('colgroup > col')[i];if(col&&!col.classList.contains('wpo-host-endpoint'))col.classList.add('wpo-host-endpoint');}};\n const refresh=()=>{renameUsers();enhanceExpiry();hideHostEndpoint();\n  for(const eye of document.querySelectorAll('.address-header .ip-toggle-icon,.card-stats .ip-toggle-icon')){if(!eye.hidden)eye.hidden=true;if(eye.tabIndex!==-1)eye.tabIndex=-1;}\n  for(const a of document.querySelectorAll('a.address-visible:not(.egress-ip),a.address-hidden:not(.egress-ip)')){try{const u=new URL(a.getAttribute('href'));if(!['http:','https:'].includes(u.protocol)||!u.hostname.includes('.')||/^\\d+\\.\\d+\\.\\d+\\.\\d+$/.test(u.hostname))continue;const link='https://'+u.hostname+'/';if(a.href!==link)a.href=link;if(a.textContent!==u.hostname)a.textContent=u.hostname;if(!a.classList.contains('wpo-node-address'))a.classList.add('wpo-node-address');}catch{}}\n };\n const observer=new MutationObserver(refresh);observer.observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['href','class']});refresh();setInterval(refresh,1000);\n})();")
    write(target/"wpo-panel.css", " body:has(.wpo-calendar) .ant-picker-dropdown{visibility:hidden!important;pointer-events:none!important}.wpo-calendar{position:fixed;z-index:100000;top:50%;left:50%;transform:translate(-50%,-50%);width:min(560px,calc(100vw - 24px));max-height:calc(100dvh - 32px);overflow:auto;background:#1b2845;color:#e8efff;border:1px solid #425778;border-radius:16px;padding:14px;box-shadow:0 16px 50px #0008;font:inherit;box-sizing:border-box}.wpo-calendar button{background:#223451;border:1px solid #394d72;color:#edf3ff;border-radius:8px;padding:8px;cursor:pointer;font:inherit}.wpo-calendar button:hover{background:#37568c}.wpo-cal-title,.wpo-cal-nav,.wpo-cal-footer{display:flex;align-items:center;justify-content:space-between;gap:8px}.wpo-cal-title{font-weight:600;padding-bottom:12px}.wpo-cal-body{display:grid;grid-template-columns:130px 1fr;gap:12px}.wpo-calendar .wpo-expiry-presets{display:flex;flex-direction:column;gap:8px;border-right:1px solid #394d72;padding-right:10px}.wpo-cal-main{min-width:0}.wpo-cal-nav strong{text-transform:capitalize;text-align:center}.wpo-cal-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px;margin:10px 0}.wpo-cal-grid span{text-align:center;color:#a6b4d0;font-size:12px;padding:7px 0}.wpo-cal-grid button{padding:8px 0;border-color:transparent;background:transparent;min-width:0}.wpo-cal-grid button.muted{opacity:.4}.wpo-cal-grid button.selected{background:#4879d0;color:white}.wpo-cal-footer{border-top:1px solid #394d72;padding-top:12px}.wpo-cal-footer label{display:flex;align-items:center;gap:8px;min-width:0}.wpo-cal-footer input{background:#14213b;color:#e8efff;border:1px solid #425778;border-radius:8px;padding:8px;max-width:110px;color-scheme:dark}.wpo-cal-footer [data-apply]{background:#3977ce}.wpo-cal-error{color:#ff9c9c}\n.hosts-card .wpo-host-endpoint{display:none!important}\n.inbound-host-remarks{display:none!important}\na.address-hidden:not(.egress-ip),a.address-visible:not(.egress-ip),a.wpo-node-address{filter:none!important;opacity:1!important;text-shadow:none!important}\n.address-header .ip-toggle-icon,.card-stats .ip-toggle-icon{display:none!important}\n\n.wpo-cal-shade{position:fixed;inset:0;z-index:99999;background:#080e1b99}\n.wpo-expiry-field{position:relative;cursor:pointer}.wpo-expiry-field .ant-picker-suffix{order:-1;margin-inline-start:0;margin-inline-end:10px}.wpo-expiry-field .ant-picker-input{display:flex;align-items:center}.wpo-expiry-field .ant-picker-input>input{cursor:pointer}.wpo-expiry-field.wpo-expiry-formatted input{color:transparent!important;caret-color:transparent}.wpo-expiry-display{position:absolute;left:36px;right:30px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;pointer-events:none;color:#e2eaff;font-size:inherit}.wpo-expiry-note{color:#a5b1cb;font-size:12px;margin:0 0 8px;line-height:1.4}\n.wpo-calendar{width:min(520px,calc(100vw - 20px));padding:12px;background:#19253b;border-radius:12px}.wpo-cal-body{grid-template-columns:minmax(88px,29%) minmax(0,1fr);gap:8px}.wpo-calendar .wpo-expiry-presets{display:flex;flex-direction:column;gap:4px;padding-right:8px;border-right:1px solid #3a4a68}.wpo-calendar .wpo-expiry-presets button{background:transparent;border:0;text-align:left;padding:11px 2px;white-space:normal;font-size:clamp(11px,3vw,14px)}.wpo-cal-nav{gap:3px}.wpo-cal-nav strong{font-size:clamp(11px,3.1vw,15px)}.wpo-cal-nav button{background:transparent;border:0;padding:4px 7px;font-size:20px}.wpo-cal-grid{gap:2px}.wpo-cal-grid button{padding:9px 0;font-size:clamp(11px,3vw,14px)}.wpo-cal-grid button.today{border-color:#7589ae}.wpo-cal-grid button.weekend:not(.selected){color:#f18c98}.wpo-cal-footer label{flex:1}.wpo-cal-footer input{max-width:none;width:100%;box-sizing:border-box;font-size:16px;padding:9px 12px}.wpo-cal-footer [data-apply]{min-width:58px;font-size:20px;line-height:1.2}\n")
    write(target/"wpo-icon.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect x="2" y="2" width="60" height="60" rx="13" fill="#101d37" stroke="#9bb4d6" stroke-width="1.5"/><path d="M13 20 L22.5 44 L32 27 L41.5 44 L51 20" fill="none" stroke="#79a8ff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    (target/"wpo-icon.png").write_bytes(base64.b64decode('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'))
    (target/"favicon.ico").write_bytes(base64.b64decode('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'))
    (target/"favicons").mkdir(exist_ok=True)
    shutil.copyfile(target/"wpo-icon.svg",target/"favicons/wpo.svg")
    (target/"favicons/wpo-16x16.png").write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAADA0lEQVR4nHWTb0idZRjGf/f9Pu9533nWLGJImXb8c8gxEVbsT0fFsg9NlgUJDSEogz4UrPqwgij6EBGjor6EFET1IYjYohmN/qxVG6tt6nTZ1DnJDZIksA3PMfWc87zP0wezFrXr+3Vx37/7vsR7LyLivzlXah0dGekql4uGq8mBmoCG+uzw7o7qA9ZaBGDf+9/2Hfv68DtTE+MqIiCA/69fRLDWUpOpY1uutf/Vpx940hw+u9T2+r6X3v384AE2VFbaJEkE/z/uvxSYkIs/T/nFQuHx/sZbZs3IyPCu85MTxFGY2OKSCeM0qnrVgOJygfS6yF2YPufGx0bvVxEVZ0tU1Tazvethong9ziX/2sAD3nu8c7S099K45W6cs4oIqiiJLXFdVR1dj+xlY00T5eISoootF7HllVV+LiGM0+x86DnqWzqx5SIqilpXJqrYwNkf9jMzdoGmrfeujvpHnpb2Xu7qfRFbWsaWVqhr7qC4Yjl+8DVMGIF36Bpd7z3TZ74ku6WTVJzmmmuraLvvCbbv7CazuYOV5QWacz3MzYxTuDSHCWOc96sBzjnCqIKJkwOYVMjNm9rZsWsPS4V5fjp+lI6eZ6iuu43qhmbOfPcBiPzNR9cwmTAiPz/LxfFBOnqeYvPt3Zw49DZHPnqZyutv4J5HX6FweZ7Z6SFSUQXeuysCrkA+duxDaptu4teZMc6fPkT+91mGvnqPpq1Zpoa/YHHhN9SkWPsVIyJ+lYEjjCv4ZXqQ00eOMjn4GYktEUYVTA5+yo0NTUyeGsCkYrxzSBAgiDeJTUJry05FEVF8Yhl4aw/GhKTi9XgPhctz7H/jMUwqwpgYweMS65xLjNZns6dqMg1ayC94wCHiojjtNAidc85575yIumhd2qkGTgS3WMgnG6uqtTZTP6S726o/2ZbL9d+6o914RDUwKhqoaqBBYDQIjKoGKqKqgVHv0Ux2U9h6Z+f3fX13vCCrBQl48+PRZyfGfux2iTUgePw/t1pro8eDkGnMDu99MPe8iFz6E2PfRcd6KfwLAAAAAElFTkSuQmCC'))
    (target/"favicons/wpo-32x32.png").write_bytes(base64.b64decode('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'))
    (target/"favicons/wpo-180x180.png").write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAYAAAA9zQYyAAAu/0lEQVR4nO2deZic1XXm33Pvt9TW3WqENrS3FrSCBJIAWxgJBhAgC3vG6mAckgFjYRInmUySJ5knz0xLM0km8TiJl3gBOxDbkNgtbAOWAcmGliWMkQRSg7aWhCS0IJBaUm+1fNu9Z/74qrQvVb1Wt77fP9it2uut85333HPPBSIiIiIiIiIiehzq6xdwNkzMwMqVKwWwFEOGlNvriwCA5mYwAGzfvpyXL1/ORMR9/ZrKAmam+vp6WdfQYNTX18u+fj0RnaOOWTQ0NBj19SyZuU+DkNEHz0n19fUCWAoiUgBU4R/q61n6NUeqOz5qnWYIirHmuSBhMjNTH39QEQATsZSSVKDesUyzlaTYG0+azbVEuRWAPnU7ZrF87VqxfMEC1dvRu9dEwsy0fO1auWLhwqDwtyfe+iBhtjjTSamPa+BWYp7CzCOlYVZJKSENCxTJuHxgAAQEvg8Gw3edrNb6BIGamPCGBK1TMtH4hUVjThbuUtfQYGDtAr1iBelLPHK30eNyOVfI9fUs01ftu52YPstBcAeIxsTiCWitEfgeVBBAqUCHd2UGR+lZuUFCEMAkhCGkYcA0LQhpwPdc+L53Qkr5G2h+TlUMev7R+UM6gPB7374d3NPC7lFB19ezrK0lBQDffeHdYWY89ZBS/kOGYV5nmBY8Jwff9xgMpVkTAQQiklISkYBhGhAkEEm6PCAADA4jNDNUEDAjDDtExEQkpGEIO5YAALhO9rAQxo+U537/0U9O2waEmli6FLqnUpEeEXRdHYvly8M3+a2fNA6Npyr+AKy/GEskh7lODp6bYzAUMwsSQpimCdO0ACJopZDuaEegAhw/dhROLgchBDiK1H1KKGZACIFhI66BNAxUVFTCME0AhMD34fselFIMghYkYJiWjMWTcHIZjxjPqsD/p9PCrpe1tbXqkk/aydfZrZwZlb/30s5HJMn/E0umrslmOqCCIGDWAiBh2TYsy4brOjjZ3IxDB/fjvaadOPrhB6GQnRyymQx8zwNFiXTZQESoqKyCNA0MGTocg4cMwcRrp2Hs+BoMGTYCiWQKKvDhOA60VixIKhJkJFKVcJ2cR0J82Wtt+cpjtXPa6pllLZEGuu8i3G1KYWZauXKlqK2tVU/+tHGymUx93Y4l7nayaQSBH7DWkoSgWDwOIoHDB/djW+NmbN3yNo4cOoh0uh1aaQgpYBgmhCAIIUFCIMqjywQigBlKKTAzgsCHVqEe44kkhg4bganXXY/rZs9BzeQpME0TuWwWSikmQVqQkKnKajjZ9G7fD/542SenrgYIdazFCuqe3LpbBF1XVydWrFihAeCpl5selab9FSlkVTbTETBrSSCKJZJg1tj+zhasf3UNdu3YinR7OwzThGlZkFLiVJaWF3CUZpQnhSvmmVdOrTV834PvebDsGMZPnIRbbr0dcz82H/FEErlsBlorJghlxWKGEAKe73310JtH/mLFioVBd6UgXRZ0HbNYQaS/9sM3KyuHXv2PlhV71MmlEahAgSEt24aUEtvf2YJXX/45drzbCK0V7Fgc0jDAzGDdKxWdiB6GiEBCgLWG6zhQKsCY8RNw+933Ye7HboVtx5DNZkAETURIVlYLL5v5TS7d8fDjn7lhz5npaqdfQ1fuzMyCiPS3Vr1bHZPxV+Kp1LyO1pOKmQUASqZSOHL4EFb95MfY9MY6AIQw5SDoSMQDGhICBILrOvBdF5OnTceSpQ9i2nWzkMvmoLUCEQXxZMpQQXAy09G26A//yw2bGhrYWLiQgss/w0Wet7N3PCXmZ9+tjg+OrbZiibmZjjafmU0pDcTicax7dTV+8szTSKfTSKZSABAJ+QqDiCCEQC6XBZhxxz1L8OkHfhdCCLiuCyIKLDtmAGjJdLTd3VVRd0rQFxRze1vAYMOybXiui+eeeRrrXl2NWDwOaZjQqtsrNBH9iELpNZPuwLXTZ+L3ln0Jw0aMRC6bAREpy4pJ0GlR1zU0GGeuKhdLyYKuq2OxYkWYZsSNs8Uci8fR1tqCJ/75y9i9YxsqBg0Cax2Zu4hTSCmRzaRRUVmFL/7pX2HytBnIpDsAQNt2XJwp6s7k1CUJOizNQThV78R8HW+IxZOnxJxMpbB3dxO+80//gLbWFsQTCagoKkdcACElAs+DZo0HH34MC+66Fx3tbSBAW3ZMgKjFzaRve+zT128tZANFP3YpL2T52rWytpaU45nfSKaqwpw5H5n37m7Cv3z5b9De1opYJOaIS6CVgjRNSGngh9/9JhrWvIREMgUGhOs5Skqj2rBjz/5gdWNy5UpQKS2pRQu6vp7lioULg++8uO3hZMWghztaTwbMbFq2jbaWFnznn/8B2UwGsXg8ypcjLgtrDSEE7FgcP3zym9jW+DaSFZVgzTKXSQeJVMXMnCO/UVtLamUJOi3qhnV1LGprST3x0tYJthX7hutklGYtpWHAc1088dUvo62lBXY8HkXmiKJhZpAQsGwbT3/rqziwdw/iiQQYbKTbWoOKQVc9/OQL79bWEqn6ei5qA0hRgp4+HVTHLEjLJ0zLSvq+BwAUi8Xx3DNPY/eObYgnElFkjigZ1hqGaaKjvQ0/eOJf4DpOuOAGLVwnq6Vpf+PpVduGb98Orqvjy+r1sjeo59Bpjlq1/aGKyuo7spmOAMwymarAuldXY92rq1FRVRVF5ohOo5VCIpnC/r27sfKHT8G2bDBD+J6nE6mKob7mv1+xgvT05ZcvYlxS0MxM25cv5+//csdgkubfO7m0BlhYdhxHDh/Ec8/8G2KxeFSWi+gySimkKiqx7tXV2PjGeiRTFWCtjXRHq7LjqYeeeHHHbcWkHpcU9EpArFixQjsO/1GyonK473oaDCGlwKqf/BiZdDukaUaCjugWGIBpWlj10x+jva0V0jShtYaUUhD0cgDYvvTSraYXFTQzUy2gv7W6cagU8ku5dAczaxlLJLH9nS3Y9MY6JFMVUd4c0W2w1rBjMRw+sB8Nq3+BeDwBaJa5TIeOJZILnvpF0+0riPSlovRFBb12LSSI2Pbsh5IVVYMD31ckBDFrvPryz3vmHUVc8WitEY8n8HrDr3Ci+RgMy4IGs5AGfBX82eXuf1FBL1gAVdfQYARQD3tujhlaxOJxbH9nC3ZsbURhY2tERHfCzDAsCyeaj2L9a2tg2zFAs3AyaTZNa+ETP906obaW1MUqHhf8Y309SyLike1DPhGPJad7To4BEkSE9a+tgVYq2hYV0WOw1rDtGH67vqGQS5PWWsUSqbgwxUMAgAUX1u6FI/TSwr+K/2pYFjRDW3YMhw+8j13bt4aVjSg6R/QQzAzTsnD86FFs3fIW7FgcDC0814EGPve1l3bbKxbggubtPEEzM9USqf+3ujFJxLe7uRyYlbQsC9ve2Yx0RzuEYUSjBSJ6AUbjpg354EnCc3NsW7GaJKuZIOL8RpKzuFCEJgAY5NtTDCs23PddFkKS5zrYtuVtGIYRbVqN6HGYGbYdw949TWg++iFMywIYyorFhNY8HwDWrj1fv+f9oXAjwXyrbcckmJVhWjjR3IwPDh2AaVpR3Tmix2FmCMNAe2srDu7fC9O0oFlTvhBxG3B6CuqZnCfowo0U+FbNDM1Mpmni0MH9yHR0hOlGJOiIXoCIwKyx/73dEEKACOR7Lgg85x/fOBivrSV1bmvpeYKuXQpd93RDDITpgeeBACIi7N21E5p1VN2I6D2YIQ0D+/bshpPLgkiIwPfYMK0hlSfbxuVvdXFBMzOBiIdVVlcS6BoV+AARKR3goyMfQERDXyJ6EWaGIQ2cOH4M2UwGUhpg1myYti20OQ4AVq68hKBXrgz/v2GZ11p2PKlUoKU0KNPegePNR2FE6UZEL8LMEFIik06j+ehHMEwDrKGlIaFIzQZw3ikPFy5OM8VFGI5BRAiCAE4uB6KSdmxFRHQZIoLveXBdJ6+/UJNEnLzQ7c9SaEHtGmqeYZpgDW2YBo43H0U2k4GQMorQEb1KOJRI4aMjh8NRCAAFQQDNmAsAaxfgrBW+C0doEmb4vxhEAk42G00BjegbiPLzPNJn6Y+IzAvd/IKC5nPGm5IQkZgj+hQhzpEqX3ixOkqKIwYUkaAjBhSRoCMGFJGgIwYUkaAjBhR9cZLseYSFchEaVz79t/CYwmgjQTlR7t9VnwuahITyXXhuFkIaEERgBpTyYZg2TDuRb/COFnT6mv7wXfWpoMNFmzZUXTUSsxZ8FiMn3AArXgEVBDh2aBve2/IqPnx/K+x4MowK0Spln9Ffvqs+EzSRgOt04Ppbfwfz7/9DVFRfBa3DZj4CMGnWzZhz53/FO7+ux+vPfxVMOjqAs4/oT99VnwhaCIlspgULP/PXuOW+z8HNAdkOlT+oPlyRDDutDNy06EEMGTUVP/uXZdAcfrhRC2vv0d++q16vcpCQyGXbMG3eEsxb9Dlk0wpKhW2ClD9ok4SAkBIAI9MeoGbGbMz/1J/Dc9JRx18v0qXvKtc331XvPiMRtAoQS1Ti5vu+BK0AMF2iTyQ8TTaXUbj+tqUYPnYmfC8b9ZX0BgSwVojFK3HzvaV8VxrX37YUI8ZdB9/N9rqoe/XZwt7WLEZOnIMh14yC7+rw6ONL3wlaA3ZMYOrcJQi8qC+7Nwjz5jTGTL0FQ0aNgueqIr8rhh0TmDT7LgS+0+vBp3cFjTBCDxszDULwxRqmzkOQQOAB46bfinhqMJQKuvGU8ogLQfkPeOL1d4HARX/c4XcMDBk9DdLo/QkBfRLqDMMGSvnlEsH3NYaMGo2xU26B72aiKN2TEMH3XVQPHYuamZ+A56Lkz1sadg+9uEvT+6oggpNtL9385m8/9aZPIUzwohDdUwgS8N0MJs++G6mqOJTSJQYghpdr75OVw14VNIMhpYkP9zciv6G86PsSCfguY+yUubh65GT4fq60DzmiaLRWsOMVuHbO4vB7KiG/YzCEIBzZtxlaBQM7h2atYdkJHNnXiEO7tyAWF8UPfSRAKY14ysa1N94D5TsQUdrR7ZAQ8NwsRk+eh6Gja+B7RRj3AswwTIH2kx3Y9fbLsGIp6F6O0n2ScjBrvPHzr8LNuSBBRS/9CxACD5g4axGsWAW0jk4P6G5CU+dj8g33IhxjWHxuyMwwTMKGV55A2/FDMAxr4C+shMcOpHBozya8v3MT7BgVn2sJAd/XuPqaazBq0hx4bqb46BFxeYgQBB6qrh6NsVNvgedy8VfBfHRuPXYcO958vk+iM9BHVY4wz5LYueH5MDiXkGYxM6QhMHXe/eHBjVH9rtsomMEJ192OQUOqEQTFm0HNGqYN7Glcg1z6JKQ0+6RFoW8EzRqmlcCBpt/i+AcfwDSLX/MXJOA5jPEzbkX10HHwfTcyh90Es4ZhxjB17hKEpf7iP1chBNycQtOmVWH9uY9aSPvmes2AlAZy6ZPY9fZLkCaKvzwRQSmNVFUck2ffBd/NROawGyiYwWtqZmFEzRR4xazi5gnNPuHQ7i04dnAHTCvRZyc89JkSNDQMK4b3GtfAc9T5cxcuAYEQ+MC1cxbDjkfmsDsgEJTyMWXe/TDM0lo/GQwhgT2bX0Kg+nYgUd+FNs0wzTiOH3kPh/c0wrKp6F81CQHf0xg6pgajJs0tf3NIVN5pUcEMDh6FCTMXwC/VDBoCbcfb8P6O38Cyk31iBgv0qQqICCpwsXPjC6Diq3cA8uZQomzNIVHYfYZ8/4oOAoBDM1xuy/ZnmsGqwVWdMIOEvVvXorWPSnVn0qefrGYNK5bC/m2/Rsux4wPGHJKQUMpHNt0CrQPEk4OQqBgEkhK5dCt8L5cXe3lwlhlUpZlBIkLgazRtfAHSMPvMDBbo202yHC6Fp9uOYU/jGty06EH4voagIr5sovDA87w5fPPlb8M0r4Lmvs2niQTcbDtSg4bhpkXLMH76fKSqR4EIyKVP4Mi+LWhc+2McPbgddjyFsGbZdyIgIeA5GYyaeGPnzGBM4IP3duDIvkZYdt+ZwQJ9fu1jMAzTRtOmVXBz/dscFioF42cswOf+6keY/6llGDZuGuLJSsQSlbhq+HjMWvCf8eBfPYu5dz0CFXh93gbbVTMoJbBz04v53uc+l1MZCFqHNemjB3f0a3NIQsLNdWDctPn4zJ98A4nKq5FtV/BdDa0YWjECXyPXocBK4q7f/e+46Z4/gJNt67v0ozvM4Ik27H33NZh9bAYL9LmggfxQa+V32Ryir8whEVTgITVoGO763f8N5TOUr8O9dyROVTmICvvvgHRbgFsWP4qa6Z+Ak+vokx9id5nBthOH+9wMFigLQYfmMNllczhoyJg+MYeCBDw3g+tvfQDVQ6+6fIcaEcACgoA5dy7L747uvddbIGwjsDGlq2ZQ9r0ZLFAWgj7XHJp26SuHyco4xk27FYGX7d2VQwr7h2PxSky+4Z6woaeIaBvm24xRk67H0NFT4XnZXo3SYbqWw9DRUzFszCT4Hpe4Mijw4b6msjGDBcpD0Oi6OdQqTDsMM9arOyUESTjZNtx4x8MYMmokfI+LvkKwZpiWxMc/+d8A1r0apUND7WDK3MWIJUzoEgRZjmawQNm8kq6aQ8/VGFEzBdfUzILn9lK0I0KQ33s3a8Fn86aqhMu2EHAdjZrrbkLNzIVwnV7KpSmsbKSqhmLSrLvgu+j3ZrBA2Qga6Lo5NEyBKfPuh1J+r5hDQQK+l8Ut9/0xKqsrSzJVp+AwUs+//89g2cleuXSHviOD8TNuQ/XQq+H7/d8MFigrQZ82h+vQ0nyyZHPou4wJMxegavAoBIHXo+YwvCpkMGzMDFw75044Od2p8lvh6jJszBhMmbsYTra9x8t44eguM982UFopPGxXAJo2vlhWZrBAWQm6YA4z7c04sGM9DKs0cxgEGlWDqzDhutt7vq2Uw9/a/Pv/HJZtoitX3TDSM26+93FUDb6mR3+MoRnMYtiYaRg1aRY8tzQzaFoCxw7tw9GD22Fa8bIxgwXKS9AotCJK7Nz4AgJfl7YzHASlgKlzl/SoOQwXUdoxdurHUHPdPLhOCRtJL/iAYQnsqmGDMXP+A3BzPRelQzPoYsrcxbDjsmQzaJjArrdW9e2C0CUoP0FrDctO4si+Rny4rwmWXfzO8N4yh6wVTDuBjy3+Y0Cfe6pj5xAk4GQ1Zi98AMNGT8/PhevmKN1FMyilQLoth91b1pSdGSxQdoIGwgafwHewc9OLkPKiZyxekJ42h0KEZbqp85Zg9OQpcEto5rkkRFCKkapKYc5dX4DfAzP8umoGrRhh/7b1aDn2PkzTLiszWKAsBR066ST2vvsa2k60wTDKxBye6n0YiZvvfRyeo7s1Ty9MWp12092ombGg28t4XTaDCvkKFJWdGSxQloIOa50W2k4cxt6ta2HaVBbmUORz55nzH8BVwwYjCIpfRCkaJkgpMOeuL4Sdb92km24xgwf34fCeTb1WXuwM5SlonB4b1lQm5pCI4LtZDBs9HbMXPgAn273R+dTzCAE3pzFu2g2YNm8J3Fw7qBvMV3eZQTfXUZZmsED5CvqMsWFdMocTZneLOQxn62Ux584vIFWVglI9EJ3PgDUwb9EX8ydLqa71TRfM4KBhA9YMFihbQQNdN4emJTBh5u1QQdfMYWERZfS1N2PK3P8URucejFKFH+TQUaNx3fzfCaNiMbt4LvZ4+avLqIlzMGjI1SW3ifYHM1igrAXddXMITJq9CKmqIVDK73xEZUArhY8t/pNOLqJwyYO/BRF8jzFv0TJUVA9HEHShLZYJAGHqTZ8OH6KEl9JfzGCBshZ0V82h72tUDx2M8TNug+d0zhwWFlGm3bQEY6fNhpMtvUxHRJCyxOYUIgQBo6K6AjctejzcWNuZnJ0Ivp/D1SMnY+yUOaEZLPJx+pMZLFDegkZXzWEY0KfOux9CmqUfj0CnF1HmLfpip5a3STBcJ4t06wkIo7RILYjg5jRmzv80ho6a1qktZuFxHjlce+M9iKfs/PDy4u7bn8xggfIXdJfNIWPUpFkYNmZaeIJWCYIQFO4TvG7+72DoqNEl7YgG8o3/CULTxp9j/c/+H+x4CZNWgXD0sAZMW+KmRY+XHh0JUCpAPHUVJt9wDwKvs2ZwddmbwQJlL2jgDHO48QWIEs2h1hp2XGLK3MUIfLd4c5hfRKm4agTmLVoG3yut1zlMlwitzW3Y/Nq/Yedbq7BvayPsWAlD3nG6jDd13u0YN/1WuCXsP6T8nsGxU27B1SNHlrQyyBzOq9u3dR1ajh0oezNYoF8IWrOGYSXw/o71yLTnIGUnzOGsu5CqGlq0OSzsE5x92++isrqi5F7n8IcksPX159DafABSmti05rthylSqt+OwajPnzkchpFF8Ln7KDH7q1OMUDREYwHuNa/J3LX8xA/1E0GCGadpobT6I/dvWw4p1xhxeXbQ5PNXrPHoabrjjc2GvcwmGjJlh2gLHDh3GloYfwIqlYNoJvL99PXZueq20ozhwxs6WGbMx/eZPI5dpuXw+e5YZnAu/BDMYft4Cxz/4AId2vRmawX6QbgD9RdDIRwgi7Nz4QrhDuYfNIWuNm+75A9ixfJmuhOcL518TNv3yKaTbjoXDvxEuNW94+VtwHR8kUNIlnPI903PvfKSoK01XzGB4RQR2b34Z2fRJyFKuCn1M/xF0vq308J5NOHZwH0yrZ8xhmLN2YNz0WzF17u1wcqUZwfDIDYF927Zg+5s/QzxZDa3Vqdd/9NAObH71WcTioiSTFS6OaAwdPQqzF/5euLPlYostXTKDgJQCubSLXW+/DMOK9wszWKDfCBooNAd1YNdbq2CYPWQOGRDSwJw7H+1ccxCF4nvrl9+DPufEW82hqLf8+hm0t3SUtFAEFKbka8yc/xlcNWwcgsC5YJTuqhk0bcKBpk04/sFumGa8X5jBAv1K0IWVw91b1iDd1v3mMGzfbMH0mz+NmhmzS96JwnkjuHPja3h/+3rY8YqzryL5haKOkx9i4ytPwrQIuhSx5BdbqgZX4Zb7/hiek75w5O2SGQz/s3PD8+Edqf+IGehngi6Yw5Zj73eDOTxHDGfs5ph75yPh4JVSVuaYQQLwXYUNr3z7oj8EzeGhlu++/mMcO3yopLo6UNhgoDFl7p0YPflmuOcutnSTGTzQ9FuY/cgMFuhfgkaYZlA3mENp2GeZw3BgTDtmL/w9DB09Cr5b2qqkZs6X6X6GY4d3XHyZmMPldN/NYuMr30FnVrNZA5Zt4mOL/wTQZw+oESSgfKfLZjDXz8xggf4n6G4yh1dfMzE8XllQfpOqg6uGjcPM+Z+Bm9MlTW4qLKJ0tHRgwyvfhnkZI8VawY5XYseGF3FgxxbEEqWX8Zycxtips1Fz3dkDarRWsGIVmDhrUWgGi1/n7tdmsEC/EzTQdXNoxSQmzroLgedAQJw1MCacwllar7NmhmkRNr7yJDpaPoJhFLGqRoCQEm+s+ho81y89Up8ao3B6QA0JCc/NYNSkObj6mmtCM1jsrpR+bgYL9EtBd9UcKh+49sZ7EU9dBc0anps9PTCmxF7nwuDCY4cP4d3XfxwOXi/iFIHClebQrjfRtOlXiCVESQPbw6uNOm9ADbPOp1SlDS/v72awQL8UdHeYw6tHjsTYKbfAdzIgAPM/1fmBMSSAja98Jxw9EDabFPk2NEw7gbd++V2k29L5FtNSuvHyA2ruexyVg0fCzbbjqqE1GD/jVnhOacPL+7sZLNA/BY1zzGFQmoErCG76Lf8Fbq4D42cuRM3M0gfGsNaIJQQO7NiCHRtehB2vDLdLFXt/Zph2AkcPbUfj2h/no3Rp3XiBr1E9ZDBuuP33kW47hsk3LkKqKp43g8XvSpEmsOvtl/qtGSzQfwV9yhy+heNHjoRz8Io1h/lRB6Mm34iRE+fg5nsfD7/AUtulBeC5Pt5Y9bVwMn8nNpSELaaDsKXhBzh66DBMm0rsmc4PqFnwAMZNm4+amQtLHl4uhIDnKLzXuAaGFYNG/4zOQD8WNBCaQ8/pwHuNr4Rz8IpVJAFaE6RhYdHv/wMGD58I30Mnep0Fmjb96nQDT2d2czBDSgPptmN465dPw7RF6T3TTBDSwKLf/zIGj5iIoIT3UjjW+PCeRhw/8l5oBnU/Dc/o54IOL5Ux7Hr7ZeTSbt4cFndforCeO2RUTSdG4DKkJKTb0njrl98Nd2Z3IecMfxxVaNq0Cod2NcEucbGlMBH06pHjIE2rpOIEI3z7Yerm9umxxt1BvxZ0aGbiOP7Bbhxo2pS/XJcmrMAvXYiaw9x5S8OPcPTQ9ryguxbVCiW3N1Z9PV8bL/H+lH8vpQ3VhmkKtBw7jv3bfg0rluqXtecz6d+CBvLlJc6Xm9AJIZT4EeQXUU4ePYGtr/8IdryyW85H5Pw5LQd2/gb73t1Y8s4WoPT3EpY/gT2Na063ufbD2vOZ9HtBc74mfaDptzj+wQclDUnvDOGcCoE3X/o22k580L0T7CkU5esvfAW+p0rumS6VsHtPoWnTKhim3W92pVyKfi/ocMnWQC59Ers3v1zakPRSn0pr2LbAod1N2LnxRcQSVd16em1hQ/DRg9ux9fWfwY6L0rrxSn6u0AwePbgDplU+J1l1hf4vaBSaauKdMoclQQAE4Y1VXz+9iNLNhGlAHBte+TY6WtphGKUtthTLmWZQK7/fm8ECA0LQ3WEOL/sUhZ0o727EgZ1vlLyIUvwTMQzDRnvLh2hc+x+lrYKW8Bxnm8H+MaKgGAaGoIEum8PLPnx+EeX1F74SVvl6MKBpDg3i268+hY8OHIRllVibvuzjDzwzWGDACLonzWF4UqzArrd+iaMHt/X8SCw+3VG4+bXvw7BKWz28HAPRDBYYMILuMXOYP2iyvaUdv/3F12FaiV65PBcWW7a/+VPs39aIWFx2y49ooJrBAgNH0DjbHGa7yRwWxsk2rv0PtBw7AKM3JwgRQasAG1d/B7qEnSeXYqCawQIDStBnmsNDu94Oj1fuQjRl1rAsgY8OHMTbrz4VlumK6HXuLlhrxOKV2LdtHba/+UrJPdPnP2DeDDafxP5t6waUGSwwsAQNAMRg6DNGWHUeZoZhETa/9v3T0zd7Od0MX4ONza/9G9ycDyE6X8Yr7Bk8sGM9Mu3NA8oMFhhwgmZmWHYS+7Y2oOXY8U6bw7MHxvy02xdRin4drGFZCXx0YFunBtScCeX7p8Ohl3JAmcECA07QheOV023HsKdxDUy7k+bwvIExfZdrFs5A7+yAGuD0VrEP9zXhyL7GfjG8vDMMPEED+UHdMTRtWgUn65e2gxuF3FVg56aLDIzpbc4dUGOXOKAG4WciBLBj4/MIfKfbD/UsFwbkuwqPUoih+XATjh16D6ZFxQsyPzDGdXxsePlbPXK0cmc4c0DN0YMHSxtQwwwpJTIdORzc+Ua/HVFQDOXxbfUA4bROB8cOboM0uOh8UXMYnTe/+iyOHrrEwJjepjCgxsvh9Rf+saTVSmaGYTBajx1CR8tHkLIbOwTLjAEraAZDSAP7t6+DCqi4FPiMRZQtv34GVpkdw8BawY5VYN+7DXh/5+aie6aZGdIkvL9zPTwvW3IK1p8YsO8srFKksH/7OuzbthGxuAzN3SVQKoAdJzSu/Xe0nzzSvb3O3UX+h/nWmifDrX+kL/kaCydZtTafxDu//o+y+5F2NwNW0EAhSpv41b//T7SfbEE8aUCrcFYzOBw9xMzQWkErhYpqE3saN2HDK08g3kdlussRTjitwL7t6/DbVd9DqsoAEJ6jyHzm+9LQSkGaAtIkrHnmfyHddhSyHH+k3ciAFnShOpBpa0b9Vx/God3vIFEpYcUFhEEQkmAYhFhCIp6U2Pza8/jFv/5pOJeijCn0eWx4+VtY88w/gaRCvELCMAWEDN+XaQskKiWy7cfx3Nf+CO/veD1frSm/H2l3Ut7fXDfArGFYMbQeex/PfX0Zpt30SVx74yJUD5sAIcMpoM2Hd2Drb36K/dvWQ5oWpDS6tbutR2BAGhY2rXkKB5s2YNaC38E1NbMRTw0GM5BuOYz921/HO+vqkW492velx15iwAsaKOSRCTArNP76R9j6+nNIVA6GEAKB7yHbcRJEBCuWAjpxjHHfEL7GeLIKx4/sxurv/0/EUlWwY0kwA7lMKzwnAyuWgJ3ooc0IZcgVIWgA+SYlQjxZBWaGk23Pl8IIdqISAPfLCKa1gmnFYdkJaBUg29EaTjYVBhKpajDrK0bMwBUk6AIFoycKeTKj33/hzDr0eUQQRuF9cVma2p7mihP0KfpFWtEJBur7KpKBXeWIuOKIBB0xoIgEHTGgiAQdMaC4oKCJzj1g48o2GhF9z7lrA+drNOSCgmbWZ1U/hJADbndwRP/i3HaEczVa4CxBNzeHoZghNge+DyISvu9h2IiRqKishAqCSNgRvQprDSkNjBo7DkopEMBSShDRZgCYfk5X+IVTDlALM+ePXgWkYcAwTUSpR0RfIKWEZVko6I+IwJpbAWDI2ksIevv28B5Eer/vOVkhDFJBwBUVFbh66HAEUYSO6EWICFopJFMpDBk2AoEfAIJIBQrSkNuB01lFgbMEvXx5+I9K55qVUiekYRCDWRomBg8ZChUert177yjiikepAJWDqpFMpfIpB4nA94Ig4H0AsHTpJQRNRFzHLB5bMicLYKdh2WBmJiJMvHYqgJ6ZVRwRcSFICPi+j3E1E5FIpqBUwIZpke87rY5hvJe/2cUFDQAL1oZ/E8CbhpAQROz7PsaMq0E8kYBWV17DS0QfEXZcoWbStYW/aNOywYytJzc8m65jFueW784T9KmchMRaz3MZRCLwPQwdPgJDh49AEJQ+5yIiojNopRBPJDC2ZiJ834cgCiscwLoVK1boQvA9k/P+sHRpeIwoG+odz3VaDcMUSgWcSKYwbeYseJ4X5dERPY4QAp7nYmzNBIwYNRq+5yIMrj6kkOuA8w0hcAFBExEzs/jCohktzOpNKxYHSOggCDBj9o2w7Fi/bISP6GcQQSmFmbPnwLJsaK3YNC3hONmjvpV+GzgdfM/kgrnD2jCUM4Bnw3NyCK6Tw4TJUzB+4iS4Ti5KOyJ6DCKC8n1UVA3C7Lm3wHUdCJLKiicA1j9/7M45bfXM8kLL3xdU5YIFUCDAy+GFbLr9Q9O0ZP4XgltuvT0s30VE9BAkBBwnh1k3zsPQ4SPgey5IkPBdRxvSeBIAsPLC971oc1LDa2x8qXZGGsB/xBJJCJIql8ti7sfmY8z4CfBcp2zmvkUMLEIzmMTtixZDhZNflR1PkOfkNh+459q365hFbS1dMKpeVJELFuTzEzK+5+SyrpRS6CDgeCKJ2+++D57rRauGEd2OlBLZTBpzbv44xoyfANdxQCBIaZAQ8psriPS5/RtnclFBE5Gur2f5hcXX7vQc58fxVIWAIJ3LZjD3Y7di0rTpcLIDe05aRO9CRAgCH5WDqnHnfffD9z0QoG07LrLp9l2V49S/MzMtpfPNYIFLqnHp0nChUFry75xczpPSgFaKLTuG+5c+iP4zwyKiPyCEQDadxp33LsHocTXwHAcg0qZtEzP+rnbGDG8lIAgX7oUGLiNoItIrAfHoPVN3+Z7zlVRFlSQSKpfNYOp1s3DHPUuQSXdAyu4/IjjiykLkU40pM0/rCoJUIllhZDra1g/KbXu2vp5lLV04dy5w2SSYmWk5QBNf3pNyWW82TLPGc3NMQgohBL76d3V4r2kH4slUtCwe0SmICCoIEIvH8Rd1/xdDhg+H6zgsDUMbhqm14978yJJpmzlc6r7kIshlE2Ai4ukrQQ/dO7kdSj0mwuRca6UghcTvLfsSKioHIfC8qOoRUTpEABF838NnH16GEaNGw83lQEQqVTFIurns3z2yZNrmfN35sit6RSmwtpZUPbN8dMn0V3OZjq8mKwYZRBS4roNhI0bii3/6l9D58a1R5SOiFKQQ6GhtxdKHHsG8j9+GTEc7IISKJyuMjtaTGzDS/dv6epZLcXEjeCZFq4+ZaeXK8AfQFt/5m1gydVM2067AkMlUBdb96hX88LvfhB2Lg0QJ539EXLFIKdHe1orb774PD37+i3AdBwBr07QAEm3az875/OLr9hWTahQoehRYvseDCeB//UXwYOB7b9l2vNpzcjqT7hAL7roXDOCHT34Tlm3DMMwrcrZaxOUhIhAR2lpbcMeixfjco38A18mBmVkaki07IdvbTix7/FPX78unGkULqaSkl4g0A/T5xdft89z2uwG0WHZcANAd7W34xB1340/+Rx1isRhy2XTZDw6P6H2EkFBBgFw2gwcfeQwPfv5xuE4OWiuWhqHtWFJm2lqXPf6p65+ra2gwLlfVOJdOJbz19Sxra0l98yeb5yYrqlaDUe25Oc2ASFVU4P297+EHT/wL9u/djVRFVX46ZlSvvpIhIgghkc10oKKyCp99+DHM+/gnkEl35COzoe1YQuYy7cuWfXLGdxsa2Fi4kC59KM6FnqezL7DwhKdFzdWu5yholrFEAq7jYOUPn8Kvf7Ualm3BtmPQOhL2lYiUEkEQIJPuwLSZs/DQsj/EiJGjkeloBwmhhZTcHWIGuiBo4HxRS2lU5zLpgMGGlAbsmI2Nv1mPVT/9EQ4feB/xRBKGaYIjYV8RCCGhtUI2k0bVoGrcce8S/Kd7lsAwjbA0J4QyDENasQSy6bYuixnooqABoK6hwVixcGHwrecbZycSFf9q2fHZ6fYWxcwCACVTFWhva0XD6l/g9YZf4kTzMdixGEzTAgBozYjmfQwcSIhTCyVOLot4Iok5N38cdy7+FEaPHY9MugNaayYiFU+mDBX4J71c9vFl919X39DQYCxcuLDTYga6QdDA6Zz6H773esXQ0cP/ybJjj7pOFoHvB6y1IQ0T8WQCJ44dw/rX1uDNdQ1oPvYRAMC2Y5CGAYDyUTvqD+kvFNYcCv/VWsN1HahAoWrQIFx/4zzcvmgxxoyfAN/z4LkOIIQSRCJVWU25bPo3rt/x8OOfvGFPPV9+Wbuo19TVByhQX18va2trFQA8/dKuB0ga/2jF4tdkOlq0ZmZolqYV5tJtba3YuuUtNG56E3v37EJ7ayu01jBMA4Y0IKQMf+lAtH+x3ODw/EcwQykFpRQC3wMAJBJJjBk/ATNnz8Hsebdg6PARUCqA6+RAIA0inUhWGL7nBpr132742dq/ffLJx/zCVb47Xl63qiUsU4OISH/j+bevSdqVfyOkeFgaJpxMR5g5axaGaVIsFoPWjOajH+Lg/r3Yt2c39r23Cyebm5HJpOH7HrRS0JojTZcJ4VCBcDScEBKpVAUqBw3C2JqJmDDpWoytmYgRI0fDsm24rgPf8wCwJhJs2TFpWjYC33s1cHN//fnF0zcAhLo6LVasKG7RpBh6RCqFFAQAvvdS0x2GYfwlkbxTGgacbBpKKwXNBCJhWhYs0wq33eSyyGbSaD52FK7j4KMPDiOT6YAQUTdfOcDMkFJi9NjxMC0LQ4YNRzJVgUQyBQAIfA+e50FrxURCE5GIxZMkDQOek9umdPDPj9479SnglPdS6GYD1WOxr7BUXhD2U6/svRPEX+IguDueqrA914HnOgyG0tBEDCIhSEqDDNOAIAEhBEhQNKypzNBKgcEIfL+QdjAImkBMRMIwLWHH4uE2PeANzfpfD7R7z6yoneEVujdXFLmUXSo9fjGvr6+XS5cu1YUduk+/0jQFZD4A8FKAp9mxBLTW8F0HQeCDtdYMaDCDe+H1RZTOqQZ7ASKQMAyTTMuGNIy8yP3DWvPLRPRvjyya9EbhfmdeuXvutfUSeWFzocmkvp6lW33oBk85H2fGJwh8I7MeaccSUkoDBIJSQWhAIl2XEQwpjVOlOc91oHVwnBnvErBOmNZ6nfQ3PTp/agdw5pUaGpfYadJd9LpS6upYTF8OOrdE88SLbyViscFjyRKjcun0PEkUZ+a5IDLDSh5Hqu5jCMRCStI6eEcaZiuE2OoHwaFq09xde+eEtjNvW1/PEliJQuXrCoCpvr5e1jU0GPX19ZHr6+fU1bFoaGgw6utZ9mXwKZuoVzAL01eChgwJX1dz80revnRpZAnLjbVrxQIsyM+WW4kzPVJERERERERExBXA/wc7RdQsI/qtFwAAAABJRU5ErkJggg=='))
    (target/"favicons/wpo-192x192.png").write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAMAAAADACAYAAABS3GwHAAAyYElEQVR4nO2deXRU15Xuv33OHWqUwEy2mWeBsINtwENjG3CwwaZNu9Mo7vh10nHbid2Z1lvpXqv/eL2E1nuv02+t16/Tkx3bSTtJJ+1YJJ3gYIzxIGzjCTBgQEKAwSAxCoyQVNOdzn5/3CoQZlKVJKpKur+1spIISXVLdb5z9nf2PvsAAQEBAQEBAQGDDir2A/QUZi6bZw0AiIiL/Qw9QSv2A3weZqZVq1aJxhEj/AG/YIHCSoCIVHGfLCAvmKkWoOpVoBEjQCdPghsbV3Jd3UoGSkccpTCrUn19vWgcMYLqFi70AFz0j/NM/ZZKL2KIcDTO6WRXKTx3wEUIO3E2hgt65M7x7Zf6nvp6lgCwYgVUsVeKog2k2loWWLBB1C1c6Hb/+i8bjgxPdHVUE+EmzdDHK0/dyMqVAKqJhGQumckj4BKQEFBK7dM1PaE8r0Wx94muhzebIWO3vGv00RoiL/e9vhhWoaamRuESk1+/PuvVfsH6+nq5YsWKs8qvZ5aJVz+5lZkfAnA3K2+arpuVumECBHiurw/HsQDmYjxyQJ4wGLpugoggpAQRwXUdOFYmRSQOgfEhiH6nMzf82f3TOnM/V1/PsqYG6mqGSFdtNNXX18vGxhVcV+fH8j99ff+N7PGfsfLuF0LONEJhuI4Nx7ahlKuYocAAwze/zEpcrWcN6D1EQgEAgTg7yoQQUmi6Dt0woTwPjp05TEJ7TUq8EDr90Zs1NTUekBMCXZUVod8FUFtbK1auXMm5Gf/f1+1fTMR/rVgtCoej0rYysK0MA/CYWTAzEYGk1CCEgKbrAAhSCJAgBBFQeaA8P8pxXQee58HzPLD/4XJ2Q0NouiHM7MSnlLeDmf/pUKf9i7qaWTbgT5o5UfQX/SqArJI94NzAF0IuFkIgk06CmV34g14IKaHrBnRDBzOQSiaQTCTQdvwomBlHD7cileyCELI/HzmglzAzpJQYO2EShBAYNmIk4hWViMXikFLCcR04tg3P8/wtPyE9sJJmOEKabsDOpHcx+B9zQqivZ9mfZrlfBMDMtHIlqK6O1LMvN03Tpf5DqelLiQiZVEIxgVmxAECmaULXDaRSSbQdP4q9TY04eqQVBz/Zh86OM0gkOsGK4XkulGJQYAFKmpxL0zQdABCJxhCNxTBu4mSMHjsOk6dVYcz4iYjHK6CUQiaTBjPntrnZMENSN0xYVqYRyvn+o0tnvAoAzCz6Yyu8z4dT91n/+bV7vkNS/5+aoVemEp0K/sCXRIRQOAwiwpHWFnz0wbvYvuVDnDxxHKlkAkQETTcgpYSUEgD5Az8Y/WUDKwbID4U8z4Pr2PA8hVA4hKHXDMeMWTfi1vl3Y+KU6dANHelUCkp5IBKKwRwKRSQAeEr9S1vHmb/9m5o5HbUNDdrndw17S5+OqNzgf+Y3TddpUe35cDh6XzrZBc/zPACSmRGORMGs0PjxNrzzxnrsadqJRFcndMOArhvZEIeR2+4Mtj3LHyICEQFEYKXgOg5s24JumJg4ZSpuv3MR5t4xH+FIFOlUEkopEJEiAqLxIcLOpPc6bvrRxx+44d3sSsDoI4PcZwJoaGBt4UJyn/3tzvu0cOh5wwxdl0p0ugAkK0VmKAQhJRo/3oY3Xvk9mnZsh1IeQqEwhKaBlQoG+yAhJwhmhpXJwPNcjJs4GYvuewBz77gTphnyIwEhAMA1zbDGrFzPc//6L+6v+mF9PcvGRpzdUezVs/T+7TDV10PU1JD34983PW5Go886tg3XsT0AEsyIxitwpPUQ1vzmRWx+720A50IgpYIKh8EMCQECwbIycCwL02ZW48EVX8HMG29CJp2C53m51YAqhgynRGf7c39xf9U3AD+Z2lsR9EoAuQI1IuIfr22u1XVjpWPbipUHxezv+Wo6GtavxUurXkCiqwPRWBwAgoEfcB5EBCEE0ukUAGDB4qVYXvMIQuEw0qkUhBAMwIvGKzXbytSnndQTf7nsxvbeiqAXAmBqaIBcuADecy83P1M5dPjjZ9pPemAWSikKRyJIdnXhhZ8+iw/e2YBINAapaWf3hwMCLoYQAgwg0dmBSVOn46vf+DYmTJ6CRGcnhJRgxW7F0GFaMtm5OZVyl556aEY7VgKFiqBgAeRi/mdW71w5dMS1tWdOn7QJbHieQixegf17m/H8U/+IY0cOI5bd8gpi/ICeIqWGdCoJMxTCw197DHfecy+6Ojt9gTDb8cprjETXmdcff2DG4lpmsRLgQnIFBQmgnlnWEHnP/n7X42Yo+qxjZVwFJVkxRWNx7G3ahaf/8e+R7OpEOBKD5/XpzlXAIEEICdf1d4weefQJLLzvgbPb5MzsRmMVWiqZeO7xZTO+kRuT+b5G3gLIbXU+vXrH4nh8yPpMOqmUUqSUolg8jrffWI///MmPIKSAphlQKgh5AgqHsrmfVDKBRUuW4eGvPQ7LypwVwZBhI7X2k8frvrn8hpW5qCSf359XgVltLYsVK6CeW71jlGmY/2HbFiul4A/+CuxtasR//uRHkFJC0/Rg8Af0mlzYHI3FsX7N7/DGut8jXjHE95IE2Xn6lBuKxGqfXr1j8cKF5ObOGvSUvARQvRJERMxS/w8zFBnlOJZiZhGORHFgbzOe/se/h5DCN7vBLk9AH8HsJ0YrKofg17/4Kd58dQ2i8Qqwp4ihhPJcNg3zP556dfvIxkZwbS33eFz3+Bvr6/0Y60e/+/hb8YrKxclEp0sgqek6kl2d+PenfohkV2c27AkGf0DfklsJdMPAC88/g727dyEcjUEpFrZjqVAkNkpa8l/r6khVr+x5aN8jAdTWsqhZAfXc6l1TzHD0B+lklwIgwX7R0ws/fRbHjrRmHygIewL6h1ylKRj4+bP/iq7OM9A0HQSSyc4ONxYfsuLZ1Ttqaoi8noZCPVsBVgIgYkV4SjfMuOs6zEpRNB7HhvVr8cE7GxCLV5w9vRUQ0F8opWCGQjja2oL6n/8Ehmn6qwOxsK0MS834l5+9dnhYY+NK7kknkSsKoL6eZR2Reu6V3Qsi0fjiVLLLA0MaoTCOtB7CS79+AZFoNAh7Aq4anuchFq/AhxvfwqZ330I0FofylHAc24vEK0dmMu3fqaurU6t6ML6v+A2NK/yqO+V4tX45sh+LSSmw5jcvItHZAanpQZIr4KrC8MPvNf9Vj86OM5C6DoBlOtnFUujf/tlrTcNWAOpKq8BlBZCb/X+8ZufCcCS2IJPsUqxYhiJRNH68DZvfezurviDuD7i6cDYUOnzoUzS8+jLC4QhYMTmuraLximGZDH+HiPhKq8Bl//Hs7K/E35IQYAL7CQiFN175fV++n4CAvFFKIRyOYGPD6/jsZBs0wwABIp1MsBTy28+81Dy85gqrwCUFwMyijkg9+0pjtW4Yd2ZSCWbFMhQOo/HjbWjauR2hcCSI/QOKBjNDMwx8dvIE3nlzPUwzBGaQ69oqEosPk1I9BCLesAGX3BG6pAA2bMj+m4evhyJRjZk9wE9Nv/Pmeii/TrvP31RAQD6wUjDNEN5/pwGdZ9ohNQ3w+xCx8vix2tpasWEBLjlLX1IACxfAq63fZYCxzMpkAGZhmCEcaWnBnsadCIXC4GD2DygyzAzdMHDqxHHs+nirPy49Je10GppuzB4978tT6ogUXyI7fNEv1tezBBGPi+g3mWZ4qmNnFDMLXdfx0YfvItHV6R9j7N/3FhDQY4gIm959G67j+K0ZWXnhaNSAx8sBYMOCi4/1i35xxAg/lewpd4VuhgQzK6H59dnbt3wIwzAQdKgKKBVUNgza19yEo4dboJsmGCDHsQHiL9XW8iXDoIsKYMECeLUNDRoEFjqODWRn/xPHjuLkiePZSs8g/AkoHYSUyKTTOLh/H3RNB5QSTiYDKbUbxt++a3QdkbpYkdwFX/C71xGPS48eKiAme7YFxYp03cC+5kakkgkIreSuFQgIABHQtPNjMCsQEXnKU4YZjniuXg0A1dUXFsldIIBVq7Jfc+3puhmKe8pTBCJmxrHDrcHOT0BpwgxNamg7fhSZdBokJQAoTdcAdm8CzoX23blAALlvYiFv0g1DMLOSmoZUMoFPP9kLXdeBIPwJKDEUMzRdR9vxYzhx7Ch0XQczk+cxGJgDACdPXrhvc5lMsJoGAGA/vkomEn7NhQx2fwJKExICViaD9tOnIIWWFYALIprwzDNb9BUrLjTCFwgg55YVMMvzPCgwaZqOtuNHkUgk/NYUwQ5QQAni30zj4UhLC4QUAJg8xwZAk7zRRoyILiiRvugKwMwEPt8xM3OQ+AooefzjkxeOU6mMi5ZDnLedk90BUkN+u21ITDdmOpYFsBJCCBw73IrschKsAAGlCTOEEDh6uAWe50KQIM91lBEKVzpWeiaAt7ObPGfLly+6Api6JIC0XO0/ESGZTGRP3gS7QAGlCxEhmUic6y4OgEiQIHnRvfvLlUOfN80LEVzRFVAeXGysqkuELcGoDhjUBAIIGNQEAggY1AQCCBjUBAIIGNSUXFmnf5maOK9q6VLJjYDSpVw+x9IRABEECbiOBcfOgNkD2E9va5oJzQwBjJL7AwZ8jjL7HEtCAEQCSrlIpTswZPhYjJ5yE665djKIgK4zJ3Dkk204dWQvpKZDM8LgoP9oSVKOn2PRBUBCwLUt6GYE9zz8PVTNXYr4kGtAWXfCDGSSNg7t3oiNL/0bPju2D6FwPGjCW2KU6+dYVAFQdqk0wzE89K2nMa5qJtJJIJ1S6J6IFsJA1dxFGDN1Dn77b9/G0QPbYEYqSmIGCSjvz7F4u0BEUMqFboTx0Ld+hNFTZqKr3QV7fkGTEPLsfwAg1eXCjFTgj7/9bxg1vhqOlQJRsIlVdMr8cyzaKwsSsDIJ3P7AdzBu+gykutyzTY0u+v1Sg2N5iMTjuOdP6yBEcC6hFCj3z7E4AiCC61oYMmwsquYsRTqp/IsProCQEumUh+snTse4GbfDtpKgoEiveBDBdW0MGd7bzzFRtM+xKK9KRHDsNEZPvQXxoRXwPPS4zJpAEAK4cf6f+s7qyncgBPQTggTsTAJVc5ehYlgFPC+/cnkpGROr7wYrD9SbO9t7QXEEAAIr5W+RCQbyOGVMJGBZjLHTb8Hw0dPgOOngjEKRUMqDGY5j+i0PwHWQ1yAmEJQiDB05EUIW736JosYPfouVPAcvAcpTiMRMTL9lKVw7DRGY4asOCQHbSmLM1LkYOW4SHFsVFMYUeyOjaK9OREi0nyiow6IgAdcGpt28FJHYNf5N9MEicFUhEMCMGfOWQ0rkPYMzGCSAZEcblCpep/GiCECxgtRDOPzJFmSStn+CJ5+/HxEcR2H46NEYO/023wwHq8DVgwiOY2HIiHGYOOtO2BkueBVu2fNeUfvMFmfUMEPXQzh1ZA8ONn0AM0z514YwgwBMmX0vgPziz4De4a/AKUyYeSeiFWF4nsrPhzFDNyROHz+J/TsaYISiUEWqDSritMkQUseHrzyFTMoCCcprFSASsC3GpBvuwtCR4+E4VmCGrxLMCpoewox5y6G8/CcfZoamAZte/RFSXZ9BSr1oq0DRBMDMMMwIjrfswqHdm2GE8lwFiOB5CrHKMKbddB8cKxmY4auAb35TuH7SbFw3qQq2laf5ZYamC7S3ncK+ba8VdfYHirwLxGAQAbs//J3/hbw3hAiuA0yfswxmCRRWDQYIBM9zUDVvOTRd5G1+FSvoJrBv+3okO08VdfYHii0AVtCNKA41v49TR45A10VefwwSAo6tMHLcJIyZOjfIDPc32cxv5bAxmHzDAjhW/uZXCAEr7aF58xpougEucqfZ4o4WBqTUkE6cxp6P1kLqyHs5ZGZICcyYtxzMHJjhfkSQgGMlMfnGRagcVgnXzc/8slIwTELr3m1oa2mCbkSK3m6z6NOlgoJmhPDJ9vWwM17eDbj8dDxj4qw7MXTkhMAM9yNnze/cB+EVYn7BEBLYt3UtXM8uibsmii4AKIauh3Hq6Cc4vG87DJPymxXOM8P3Bma4n+gT86sJdJzqwMGmd2GYxTW/OUpipBARPNfC7k2rQfnthvo/X2ZmmIhA3erkhZAln8jrG/NL2L9zA86caoWmlcZFiyXxV1esYIRi+HTXW2hvOzVwzTARhJDwXAeZZAdSidNIdZ1GOnkGrp0BCVGaQugD80tEcB2F5k2rITW96OY3R9HPBAMAmCGljkRHG/ZtX49bl3wFjqMg6Mq15ed+xTkz/Omut/yK03585HwpxwPjOQQJWFYSs+74EiqHVSKV9M6e8OoJrBSMkMCRT5pw9MB2GGbxzW+O0hAAfIOk6SaaN6/B7Lu/3CszPGTEOHSdaYPUirvHnKNcD4znYGZIzURVL8yvlMDuzS/BdTLQjbDfLqUEKJn1lpWCbkRwoqWpV2Y4WhHGhJl3wrVTJWGGux8Y/9J3nsFt9z8CM3IN0imFVMJDKuEhnfRA2QPjD3//eVw/cTYyqU5QHrNsvz2/EHDsNEaOnYFR46bCsbkw8/tZB/bveBN6iZjfHMUfId0gIijP6ZUZVp4fBml6qPjNl8r8wDiQ22DIoGruMoQi+V+Q3t38dnx2uGTMb46SEoBvhqO9MsO2pXDdpCpcP2k2bCtVVDOcOzLYqwPjxXQy5O/8xCpHYurse+FY6J35laVjfnOUlAA+b4Z1s7DMsKYLVM1bDs9zipcZzu6cVFxzParmFnZgfOz022Cni3hgnATsTBITZ92NoSOHw3EKyfwKHDvQXHLmN0dpCQDnm2ErXVhm2LEYk29YgMphY+C6dlEyw7nBM/vu/4aKofkdGCcQQIw5i/8CQtOKFjIw+yXrfplJ/ofuGAypnTO/xQ7nLkbJPVHODLe1NKF177aCzLDrKlQOq8TkGxcVJTNMJGDbKVw7fhZuvucRZNIqr2cgIWClFSbNugnVt/0xMqmOvLYd+wLf/KYwatxMjJk6G7ZVmPk9c7K9JM1vjpITAJCNGz0b+7auhZDIO270s5bAjLkPFsUMExFc28LNi/4cZliHUvnfrun/DsbNi752Lrt9FRcy3/xaqJq7DGZYFmR+DZNwaPf76CihzO/nKUkB+H+8KA42vYuOUx3QtPIxwyQEMulOTJp1F6pvW4JMShU0e/uriMK148fhlnse9VeBPBKDvaKvzK8L7N261m97UmLmN0dJCsBfPg2cOdWK/Ts3QDepfMwwM4TUMO++JyBknof9P0cuuTd7wZ9i6MjxcK9SpWtfmF/dEGhrPYDWvZtK0vzmKE0BIGegdDRvWg3XUXmXzhbDDAshkUl1oPq2P8bEWbORSXu9W3myfqZiaAVuf+C7cK5Scq8vzK+mA3u2rIGV7rrq/iUfSlcASsEwIzh6YDuOHWiGYYrSNsN0rlPazYu+BtfmPql3F0Iik1aYPmcxRo2b1e+FfrnM76hx1QWbXykFEh1p7N22vmTNb46SFQCQKyPIYPfml/zmSwWa4aq5D0JqZr+23xMkkUl34pZ7HsW148fBtlWfbfuxAgxTx/zlf+VboX4Mp3OZ3+lz7i/c/IYIn+56B+1tB6HrZkma3xwlLQA/jR7F/h1vouOzwsywYzNGjZuKkWNnwLHT/TN7ZrtdVwy9DrMX/GmvGkVd9NcLASujMOnGeRg/4w5k0v1UJ0SA57kIx67BxOq74NqFmV/PQ7achUrW/OYoaQHkzHDHZ4cLNsNKKYQiOqrmLvOTMf1ghgX5YcOtS55EfGgFXDf/bc8rwgAU445l34VhRvulXJqyZ37HV92OEWPGFm5+Ww7g8L7N2ecs3fAHKHUBIFdK21szDEydfS9ilSPheU6fDs5ck9iRY2bihvkPwUoriH4w2yQELEth7PQqVM1d1j/JMfabFc+49Y+y/z/PHy8j85uj9AXQB2bYcRSGjhyOibPuhp3pezPMSuHWJU9CNyVYod92m/wZWmHO4q9nxez23WsRwXHSGD56GsZXzYVjcX4epszMb46SFwDwOTOsFWKGfeswY97yPu1FT0Iik+rEhJnzMWPeIljpwlqE9/j1iOBYjFFjx+CmhV9FJnWmz2ZZv99nGtNvWYpwzMz2++z5z5eb+c1RFgLobobPnGwvMDPMGDN1NkaNmwnH7pvMMCsPhhnF7cu+65c7XIXPWwiBTEph9oIvY9TY3JmBXq4C3czvtJuXFm5+XVU25jdHWQjgrBk+1YpDu9+HUaAZNsMya4atXpvhXNKrau4yjJ1eQJuQQiGC5zFilTHMWfx4nxya6W5+h48enbf5hVLQdYFTR4/i8L4tZWF+c5SHAJBrqqRj79a1cF0U1wx3q5WZs/jrcKwC9/yZCwrHfPEpVM39IsZOvw1Wb5NjvTS/CgzNAD7Zvg52pjzMb47yEUDWDLfu3YS21gPQjeKZYUF+7H/Twq9i1NgxWcOYp5gYIEGQGhUUKueSY3cs+x6gVOHhV6/NLyClQDphYc9Hr0DqobIwvznKRgCAP/NZ6S7s2bIGml4kM0x+pvSaURNww/w/8bc98519mSF1RteZNhw/uBtGCHmXbPtVpwrjZ9yESTcuhJXpKmgV6K355eyZ30PNm3HqyF7oergszG+OshJAzgzv3bYeiY40pOyNGa4uKDPsJ71SuP2B72YbxOaf9FLM0AzC5lefw2u//B/wXLewaIz9tz9/+fcLi7uz5jfSC/ObE4vf4p4BKp/BD5SZAPyrlUy0tx3Ep7vegREq3AxPn3N/3pnhXH/MUeNmYfqcxQXV+ufOyba1tGLP5jU40dKI5k2vIxQRefcB8p/Hw6hx4/zkWLozr+fxb9lJYuz02wozv8y++T1yBIea34duRovfiSNPyksAyF2qQdi9abXfpKkAM+zawMTquxDO94ZJBpg9zP+jv4Jh6ij0syYBbFr3I1hWEma4ApvXP4NERwJSUt7hg78iMW574ElUDL0ur7LvnPinzL7X/18F9PvUDGDv1leQTpyG9JM0ZUX5CUD5p8UO79uMtpbCzfCIMWMxvup2OD28YdIvSOvCpBsWYtKsebAy+W97slIwwwIHm7aiadNLMEMxaLqBE61N2NbwK38VyFdV2bYjQ0cMw00Lvtpzc5+96XHoyPGYdMNdftlzL8yvZoTLyvzmKDsBAL03w7lv97f9KLsNeIUfyQpv/vLv++a5kJkue8n3lvXP+SvX2TMEFdi58Vc4feIzaHn2QgL8VSCTUrj5nq/g2vGzYNtXzg3kLruYdtN9iFXmf9NjuZvfHGUpgF6b4expsfFVczF89DQ4TvqyH77IljxUzV2GUePGFZT0UspDKCLQ+ME6HNj1FsxQ3F+5zla8HsUHa5+GbuTva/wOdAwzrOPmRX8O17auGBrmDu9Mn7MMrpN/v89yN785ylIAvTbDBHieQjhmYvotS+Ha6UuHDWdbg1+P2+5/Eo5dQK0/M4QgWGkHW9/8KTTj/MM5vjgq0Lx5DU60tORf8IdzybHq25Zg0qy7L7stmqtgHTN1LkaOmwTHzv+yi3I3vznKUwD4nBl2CyuTdm1g2s1LL2uG/XCrEzfMfxjXjBoGN9+dEvgrVigisPWN/8TxQ7tgGJELBkxuUG5c/Q9nw6O8YUBIgTn3Pn7ZMI1AYGbMmLfcP2lXgPmVOrDno7Vla35zlK8AzprhLTh19KjfR7QAMzx89OhLmmG/+jKFUWOrcdPCh/1tzwJmf00XaD/5GbZt+Pkl78VlpWCG4jiwswEHdm2CGcp/Fcg11Jow82bMnPcgrIudHDtrfidg4qw7Czq9JoSAnfHwyfb10IwQFMpz9gfKWACAPzvbmS58sn0dNMOvScmLK5hh3yukMGfx44hVxvJqb5hDsYJuED54+Wl0th+7fIMoAogkNv7u/8K2HBRa48YKmLfkCehmxD851u2Rz5nfewszv9mbHg/v245TRz/xza8q0+kfZS4AfykOYc9HryCdsLJmuOc/fzkznAtJxk6/DVVzv9iLpJfEiZYWNG9eg1C44rLJrly904mWXdiz5bVeJMcURo4Zixvnf9k/mdWtoVZvzS/D/xP5oeeVzXapU9YC8M1YGKeO7MWh5s3QTcrPjF3ODDOgPA93LPte4Ukv8gfLxtX/0ON2Jv6KEcH7L/9zthFAIckxgmMz5i35BuJDr4Xr+g21+sr8tredwqe73oIRipXl3n93ylsAQHb7jbPbccjbPHY3w5GsGRbSN74zb30Q42fehEyqsKRXKCxwaPc2HNjRcG7b84o/yND0EE6fOIidG38NMyzybk3i71wx4kPjuHXJk3Cywvb/VL0zv7oJ7Nu+HomONkhZGldQ9YayFwBncwKHmt/HqSNH8r5Uo7sZHjv9NjhWEswM3Yxg3pInelXuYFsO3lvzT4AQeR4v9LdFtzX8HCdaD2dXtvxXASutcMP8hzByzEw4Vgqe52DIiHG9Mr9W2kPz5jXQdLNsTn1djrIXgJ+S15BOnMbera/4ZjjfUcsMQrYmRkhY6QRunP9ljBwztldJr+bNr6N1zwcw863U7HZRyJbXnoduivz32YnACtBNiVuXPAkG4NgZTJh5J6IVvTO/J1qaoBul2+8zH8pfAMgVZYV7ZYZtizH5xrsQH3otwrGhuHXpN7JJr3wPujCkJCQ6Etjy2nP+TkwBy4gvoko0b16D1j0FdMPAuW3RGbcuwoQZfwDPsTDztoegCrrp8Zz5VZ5T9uY3x4AQQO/NsH/DZGxIGBOr78as27+EimFxuG4BSS/lJ722b3gRJ1obswIoLFQgIWFbSby/5p8hROHJMYBx491fwbiq23HtxOkF9fs83/yWR8uTnlAy9wT3mm5meNrN8/MeLEQCVhqYe+/jMEJRZFL5x8i+dyCcaD2MbQ0/RygypFd3/XK2ROJg00bs3vQmZty6CFaehpyEgJ0Bxk+/HUNHjIfyCPmmbRUrhEx51vxGYteUzB3GvWVgrADovRkmIigXiA8dASMUASvKe/b3n0Fgy2vPZ3dJ+uZ+LxICH657Go7l+cmxAo9yDhk5GqwKOEMxAM1vjgEjgO5meM9HayH1AswwAZ5XWKcGVgqmKdC6p9lPekUq+2SWzJV8tB1uws6Nv/W3RQsUlecW9r4Mk9C6dxvaBpD5zTFwBABAQUEzQvhk+3rYmfxvmARys2MBwTYBEIT31vxzNunVd61B/ORYGB+uexpd7Z0FJceA/Gd+INeOBti3dS1czx4w5jfHgBIAVNYMH/0Eh/dtz/+GyQLxC9kEDuzYhEO730MoXNG33ZuZoWkmOtuPYfuGFwo6C1346wp0nOrAwaZ3YZRJv898GFgCQK5Fn5Vt0Xd1qnRzSa+Nq/8vCl1AroRiD6FwBT56499x/FALDKOA3EDer+mf+tq/cwPOlPBNj71hwAnAb9Iaw6e73kJ726n8M8P5vp7yEAoL7NnyGk607Oq/toB87ijo1jd/Bs3IPzucL5Q9b9y8aTWkVro3PfaGASeA7lnUfdvXQzcLMMN5vJamCXS2d+L9l/8ZuhHp1xAhlxxr/OC/8Omu7QiFZb+FeLn2LccONOPoge0lfdNjbxh4AkDuogYTzZvXwEoXZoZ7Qq4l+PYNL6C97RC0q9ESnAjKc7Hp1R9B5dnFLR/8i0mA3Ztf8vsnXYXbKYvBgHxX/lU9EZxoaeo3M8ysYBgCxw+14KM3/t3f9uT+Tw75VaYVOLDrbTR+sK6gMwNXfpGs+f2sA/t3vFk2l10UwoAUAJBNbHlOv5lhzrY33Prmz85dB3SVQmT/tU1sffOnsNKOXybRhytPd/Pb8dnhAWl+cwxYAfjhSbRfzPDZbc9d29D4wX/1WdKrx6/PCoYRwfFDu7D1jV8iFC6godZlOM/8yoFpfnMMWAH0qxkmf5Bsee3HUH15T1ce5AS+7a1foLO9K+9bcy7FYDG/OQauANA/ZjjX3nD3pjdxsPEdmOEenvTqa7INtbpOH8Omdc9mG2r1gQDAkNrAN785BvS7y5nhtpYmtO7d1nszzAwSgGN5+HDd01fnSqTLoNg/4L5j44toO9xa0JmB88ia3zMn2we8+c0xoAUAZONZz8a+rWvh+9TCZ0nFDDMssHPjb9F2uKn4d2Gxf2bAsVLYtO5HBbdRyaHYL3w7tPt9dAzQzO/nGfAC8D/UKA42vYuOUx2Fx8rM0DRCV3sXPlz3NPQS6YbM2ea6TR++hENN2xCKFL4K+JMFsHfrWv8GnQFsfnMMeAHkYuUzp1qxf+cG6AXcMAn4s79uEDatexZd7cehaSV0Dy4BQkq8t+afCm6o5YeLAm0tB9C6d9OAN785Br4AkDN2Opo3vQTXyb+P6NlbXQ63YsfGF2GG41cl6dVTcmcGWvd8gObNhd02428YAHu2rDmX1xgEDA4BKL+e/kRrEz47lj0tlk87v+zhsE3rnoFtpfxa/xKZ/HP4p9Ei2PL6c9nbZvIL9fwLuF0c2v1u2ff7zIdBIQAgW0mZ6sSxA1v902I9/IBZKeg64UTLp9i7dV22wVXpzP45mPls+cferW/kdWaAlYKmAaePt6L9xEE/vCvjfp/5MGgE4J9s0tD4wW+RT+5KsYIeIuze9Ds4dqrfCuv6As6eiGsq+D2uRmYQhT/AYBKA8jOnR/Z/hK1v/grRuPSzuJcJEzzXRTSm4VBTI3a88yLMcEVJxf6fJ9dct/D3+CuEIqX9HvuaQSMA4JxZ3PDrH+CjN1YjNkQDCYLyPLDywEqBlYJSHpgZsSEaDu/fjdXPfAvKc33zXOKRwWB4j33JwOkL1FOIoBkhvP5CLRKdbbhl4SOIVESQva4LRH4rT9tS2PXeerz54g9gpTqhGaHy2RYcDO+xjxh8AmD/OlBND+Hd1f+Epg9WY8oXFmL05FtghGPwXBdtLbuwf0cDjh3cCU03y29gDIb32EcMPgEAZ2PiULQSifZj2PTqTyDkzyCIwAx4ngNNN2GGYgC4PAfGYHiPfcDgFEAWVh6kZiCih/y0fzb2JfIPnJfrzYfdGQzvsTcMagEAyA4C73NfK9LD9BOD4T0WyqDaBQoI+DyBAAIGNYEAAgY1gQACBjWBAAIGNT0WQH/3oQwI6CvyGasXFUBaE/T5f5Ny8FQIBpQ3Up6/u09EuNR9V+Jz38i1zOJms7qTgT2abgAklOd5GDthEjRNH7QZw4AygAie52HcRH+sKlYspUa2le4SwtkLACtWnH8Q5KKqWLiQXLBKd2/7IcTAuhkkYODS/cgrEZHylOpIu10X+94LBFC9yu83zIxDQggIELuei2EjRiESi0J53oC7JidgYMDMkELi2uvHQCkFArGQGkA4ppy0BeYLBu4FAhgxwhcACTTlTj8pz0O8ohLRWHzAXI8ZMPBgpaDpOq4ZNhxKKTARa7oOZvXp92vuSNf6C8J5DvkCAZw86ZdLEbSPXccBCEK5LqKxOMZPmAzHGTi3hAcMHPyrsRwMGzkS114/Go5jQ4BYSgGAPgaABRsuHO8XfKGx0ReAUm6TbaVTUkjhmwmJ68eOg1L5354eENDfEBFc18XIUdchGo9DuS4gQJ6nIITYApyb3LtzgQDq6kiBmYZmcNz13MNSNyBIsOu6mDytCqYZAntBGBRQYhBBKYWpVdUQQoKZISCEbWVsCOwCgBUreiAAAKgHRE3NLFuA3tNNEyBSjmNjzPiJGDpsOFzXDcKggJKCPQ+6bmDK9Bnw/I0apZsmuY79aWuX9ymYiYgu2MO/eCZ4lf9fRPRr5boAWHiui1i8AjNu+AJs2yp6Z+SAgBxCCNi2jTHjJ2DM+AmwbQsgUroZAoF/X1czy27YgItmci86is8mC4bQ25l06piumwLMrJTCvD+4C7phBgmxgNKBCI7jYO7tdyISjUH5EYpwMmnFSvwGuHj8D1xCAETE9czysfkzupi9181wBCSEZ2XSmDRlOiZOmQorky7pJlEBgwMiguc4qBwyBLPn3gbLyoAEKd0IiYyVOXDEUlvBTDU1dFHjeukRvOrsd/zUsS0mQPg9Ng3cfucieIERDigBSAhkMml84ZZ5GHntdXBsGwApwzQhgF/W1cyyay8R/gCXEUBNDXnMTEciJ9+2MulmIxQhEqTS6RTm3jEf4yZOhm1lAi8QUFSU5yEciWLRkmXwPBcEsCAhM+mUpRz1HwCADZduBHvZ0bsKEHULF7oE+j+6bhBArFzXf8H7HoBt2cFuUEDRkFIilUxgzm1/gHETJ8PKZMAEFYlXkGNbL37zj2/YX1/Psq7uwt2fHJcVwAqCqq2tFSmp/SqZ6NhjhsKCBKl0Kom5d9yJqTOrkUmVdsPYgIGJn/hyUDFkKBY/sByOY4MAlkKSlUlbUpd/B4AutvffncuOXAJx9cqV9L37p1lg9QNdN4kBVkrBCIWwfMVXAAoOywRcfYQQSCWT+OL9D2LshEmwMxmAyIvEKoSdybz42NIZe+rrWVxs7/+833OlF1pBULXMIiWNXyW7zuwNhaKSiFQ6mcTMG2/CgsVLkejqDA7MBFw1hJRIJZOYWlWNLy59EMlEF0gIFlKSlU470pB/x8xXnP2BHgiAQFy9CvS9+6dZivAt8i+JZiJCJp3G8ppHMGnqdKRTKYhABAH9jF/05iIcCeMrj34Tun72kJYXjVVK20r/3WNLZ+xZtQpXnP2BHp4Jrqkhr55ZfnNZ9euZZPKpaHyIBOB6notQOIKvfuPbMEMhuEGlaEA/Q0RIp5JY8d8excQp05BJpwBBXigc1RKd7dsw2vrf9fX18vMnvy5Fj93rCkCtqK+XguXfpJKdB0wzrBH5hnjC5Cl4+GuPwbGtsw8ZENDXSCmR6OzAoiXLMH/RvUh0dfqhj5DwlOeR4L/45pw5DuBHKT35nT3uDUpEzMxMRF1Prf74EalpG6WQDIC6Ojtp/j33wbZt/OLHTyEaiwMIzHFA36FpGjrOtOOue+7DVx59AulU0t99ZHajsUq9o/3Uf39i+Q3b6utZXirrezHy2r8kIlXbwNpfLv/CB1Y6/Vexyms0AF5OmQvvewCLlixD55l2gChYCQL6BCklOs60Y9qMWfhyt0iDlXLjQ4fpiY7Tv3li+Q0/bGhgLZ/BDwAFjdDahgatbuFC97k1u5+NxCoeT3aecUmQxswwzRDeWPd7/PoXP4VuGJBS+odoAgLyhLKTaFdnB+665z58+WuPQUoNnueCwV4kEpO2Y2+23Mx9Jx64oWMlwD0NfXIUlMFauWCBV1/P8vFlM76RSnT8pmLoMI2ZbSKClUlj6fI/wSOPPQnPc2FbVrBFGpA3QggopZDo6sQ9S/8Qf/7EdyGlhOe5AOCGwzHp2Panlpu57y+X3diOlT2P+7tTcIxSW8sCK4FRL++sDGuhV0OR+NyujtMuEWme5yEWr8De3bvw82f+FUcPtyAWr8j2qQ98QcClIaKzSa5wOIw/+bNHceeie5FOJQEADPbC4ZhUymvPpJL3PvFHN27JN+4/7/V687C1tSzq6kg9tWbH0LAWeUE3zftSiU6XCFJ5isLRKLo6O1H/8x/jw41vQdN0mKGQf2I/EELA55BSwnVdpJIJTK2qxlce/SYmTpmGRFcnhBBgpdxwNKYppfYlOs888q0v3by5N4Mf6KUAgHMiAICfrG1+Nl55zeMd7ac8gEkpFpqmwTBD2PTu21jzX7/C4UMHEY5EoWUTGIEQAoSQUMpDKplA5ZChuOf+P8QX718OXdORSacghGBm9iqGDtfSyc7NpztPLfl+zR2nezv4gT4QAHAuHKojUj9e21yr68ZK5XlwHNsFoDEzorE4OjvOoOHVl7Gx4TV8drINZigEXTcAIDDKgwwiAgkBz3WRSacQjkQx57Y/wOJlf4Sx4ycimejyM7yCPAKJaHwIWZlU/emOtif7avADfSQAH6ZaBtURqWd/v/M+TQ89HwpFrkskznhgCGYmKTWEoxF81taGd95cjw/ebsDJtuMgIpih8Nmq0sArDDyo27Y4M8O2LDjZk1xfuGUeFi1ZhnETJ8OxbVhWBkIIBuCFwlFNeZ7L7P3115dM+yFwftTR6+fqi1/SnYYG1hYuJPdffvfR9dFQxT8YZuhh28rAdWwXYMmKSTcMmGYIHR3t2LV9Kza9+zY+2dOEdCoNkJ/00HUjKwjynzIQRHmRywFlJzPHceA6DpgVdN3AmPETMPf2OzF77q0Yee318DwXViYNAjFIeETQovEhsK30h5ad+d43l1V/yMwCBWx1XvYx++oXdaf78vT8q3seBuQ/hMKR61PJLniu64JZMkBSSoTCEbiOg6OHW3Bw/z407dyOtuPH0Hb8GKxMBp7n+T0fpfSv9gT3z0MH9BpGdq6Cf1IL8Cs3dU3HsJGjMHLUtZhaNRNTqmZizLgJiMZiyKQzZ2v5QaSISEZiFbCtjK2U94OWD47+r7q6hW5fhTyfp9/GEvuNSImI1FO/2T4yHIv/JVg9YYYjozKpJBzX8QhMrJhICDIME9k+jsik0zhx7CjaT3+GIy0HoZTCscOtSCYTweGbEic3WY2bMAkkBK69fgyuGT4c1143GtF4HFJIuNn8kOd5EIIUg1iQkJFYHFYmbRPjl57r/L/H/nDmLgCor6+XNTU1/XIIvd8n0+7KfW71jlFaKPwkGE+Yocgo17VhZdJgZpcBYqUEEZEQ4mwWWQgJIsBfOIIwqBwgAFLTQQR4noJSHhzb9hspMDP8cnoFQBpmiHQjBCuTsojxn+cPfJY1NaSAK9f19+ZZ+x1mppUbNsi6hQtdwBeCEY49qNj9c+XxvHA0prmOA9vKQClPAVDZFQTMSgAAkfA9VKCB0ib7GSlmBjgb05MftxOIQFI3TBhmCFYmDQBNAK0CO7/6+pKqZsAf+I2N4L4yuld63KsGM9MqQNTQuVjuJ2v3zpSC7vdYPQTm2YYZikhNh1IKynPhODYAQHmuYj4XYwaUNlJKASJIqUHTdAipQXkuMpmURxB7QXiZiH4b65zyYS5CuJoDP0dR/GROCCsA1d3Rv7Du8FiLUjNsy5lHQtwspBjDSk1hpYQRClfSxa95CigpGEQCmXQiJaRmsVLHWalWqembha5/ZGpolndP2Nt9Eqxnlo0rr+7Az1H0DZXaWhZYsEHULVjg4SLbW79taB/S1rVfkyI8E5oh4bpFeMqAnuNCC8WQ7Ep8cv2EWV3OPnRdbPemtqFBqz55kmtqavo1xr8SRRdAd2pra0V19UoaMWIDnSyBP05A31BfXy9HjBhBJ08u4MYV4DoCA323l98bSkoAFyNnhletWiWAFcV+nIAe0ti4kleuXMl+Pqw0BntAQEBAQEBAQAAA4P8DTf/jbOxGVRwAAAAASUVORK5CYII='))
    (target/"favicons/wpo-512x512.png").write_bytes(base64.b64decode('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'))
    write(target/"manifest.webmanifest",json.dumps({"name":"WPO","short_name":"WPO","start_url":"/","scope":"/","display":"standalone","background_color":"#0f172a","theme_color":"#1677ff","icons":[{"src":f"/favicons/wpo-{size}x{size}.png?v=18","sizes":f"{size}x{size}","type":"image/png"} for size in (192,512)]}))
    with (target/"wpo-panel.css").open("a") as f: f.write('\n.sidebar-command-trigger,.sidebar-docs,.sidebar-donate,.sider-version,.sider-footer,.drawer-footer,.ov-update-tag,.ov-panel-version{display:none!important}.brand-block{gap:8px}.wpo-brand-icon{width:28px;height:28px;flex:none}.ant-layout-sider-collapsed .brand-text{display:none}.brand-actions .sidebar-pin,.brand-actions .sidebar-theme-cycle,.drawer-header-actions .sidebar-theme-cycle{width:32px;height:32px;border-radius:8px}.sidebar-pin .anticon,.sidebar-theme-cycle .anticon{font-size:19px}.sider-nav .ant-menu-item .anticon,.drawer-menu .ant-menu-item .anticon{font-size:18px}.ov-wpo-version{color:#48c879!important;font-weight:600;white-space:nowrap}')
    with (target/"wpo-panel.js").open("a") as f: f.write("\n(()=>{const icon='/wpo-icon.png?v=18';const fix=()=>{for(const b of document.querySelectorAll('.brand-block')){if(!b.querySelector('.wpo-brand-icon')){const img=document.createElement('img');img.className='wpo-brand-icon';img.src=icon;img.alt='';b.prepend(img)}const img=b.querySelector('.wpo-brand-icon');if(img&&img.getAttribute('src')!==icon)img.src=icon}const old=document.querySelector('.ov-update-tag,.ov-panel-version');if(old&&!document.querySelector('.ov-wpo-version')){const label=document.createElement('span');label.className='ov-state ov-wpo-version';label.textContent='Версия '+String(window.X_UI_CUR_VER||'—').replace(/^v/,'');old.after(label)}for(const [sel,cls] of [['.ov-wpo-version','wpo-version-icon'],['.login-app .brand-name','wpo-login-icon']]){for(const elem of document.querySelectorAll(sel)){let img=elem.querySelector('.'+cls);if(!img){img=document.createElement('img');img.className=cls;img.alt='';img.setAttribute('aria-hidden','true');img.src=icon;elem.prepend(img)}else if(img.getAttribute('src')!==icon)img.src=icon}}for(const tag of document.querySelectorAll('.nodes-page td .ant-tag')){if(/^(Доступно обновление|Update available)$/i.test(tag.textContent.trim()))tag.style.display='none'}for(const btn of document.querySelectorAll('.nodes-page button[aria-label]')){if(/^(Обновить панель|Update panel)$/i.test(btn.getAttribute('aria-label')))btn.style.display='none'}};let pending=false;const schedule=()=>{if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;fix()})}};new MutationObserver(schedule).observe(document.body,{childList:true,subtree:true});fix()})();")
    with (target/"wpo-panel.css").open("a") as f: f.write('\n.ov-wpo-version{display:inline-flex;align-items:center;gap:7px}.wpo-version-icon{width:18px;height:18px;flex:none;object-fit:contain}.login-app .brand-name{display:inline-flex;align-items:center;justify-content:center;gap:10px;line-height:1.15}.wpo-login-icon{width:29px;height:29px;flex:none;object-fit:contain}.brand-block .wpo-brand-icon{width:28px;height:28px;object-fit:contain}')
    with (target/"wpo-panel.css").open("a") as f: f.write('\n.login-app .brand-accent,.login-app.is-dark .brand-accent{width:74px;height:20px;border-radius:0;clip-path:none;background:transparent url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2074%2020%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22g%22%3E%3Cstop%20stop-color%3D%22%2360a5fa%22%20stop-opacity%3D%22.18%22%2F%3E%3Cstop%20offset%3D%22.24%22%20stop-color%3D%22%2360a5fa%22%2F%3E%3Cstop%20offset%3D%22.5%22%20stop-color%3D%22%235694ff%22%2F%3E%3Cstop%20offset%3D%22.78%22%20stop-color%3D%22%233569ed%22%2F%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%232452ed%22%20stop-opacity%3D%22.18%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Cpath%20d%3D%22M1%2010%20H23%20Q25%2010%2026.5%207%20L31%202.5%20Q32%201.5%2033%204%20L39%2017%20Q40%2019%2041.5%2016%20L46%2011.5%20Q47%2010%2049%2010%20H73%22%20stroke%3D%22url%28%23g%29%22%20stroke-width%3D%222.1%22%20fill%3D%22none%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E") center/contain no-repeat}')
    write(target/"wpo-sub.css", "/* Classic styling is isolated in the original HTML. */")
    write(target/"wpo-sub-classic.js", '/* MIT License\n\nCopyright (c) 2026 POLESNIESOVETI12\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n */\nconst CLASSIC_HTML="<!doctype html>\\n<html lang=\\"ru\\"><head><meta charset=\\"utf-8\\"><meta name=\\"viewport\\" content=\\"width=device-width,initial-scale=1\\">\\n<title>WPO VPN · подписка</title><meta name=\\"robots\\" content=\\"noindex,nofollow\\">\\n<style>\\n:root{color-scheme:dark;--bg:#090d13;--panel:#151b24;--panel2:#111720;--line:#293445;--text:#f2f5fb;--muted:#8f9bb0;--blue:#3b82f6;--green:#35d399}[hidden]{display:none!important}\\n*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(circle at 12% -10%,#17325a 0,transparent 33%),radial-gradient(circle at 100% 15%,#201d4a 0,transparent 30%),var(--bg);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,\\"Segoe UI\\",sans-serif;color:var(--text)}\\n.wrap{width:min(980px,calc(100% - 32px));margin:0 auto;padding:42px 0 54px}.top{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:22px}.brand{display:flex;align-items:center;gap:12px;color:#c9d4e7;font-weight:700;letter-spacing:.02em}.mark{display:grid;place-items:center;width:42px;height:42px;border:1px solid #315c9b;border-radius:12px;background:#122442;color:#66a3ff;font-size:16px;overflow:hidden}.mark img{display:block;width:100%;height:100%;object-fit:cover}.status{display:flex;align-items:center;gap:8px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:#121821;color:#b7c2d3;font-size:12px}.dot{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px #35d39918}.status.off .dot{background:#ff6375;box-shadow:0 0 0 4px #ff637518}\\n.hero,.block{border:1px solid var(--line);background:linear-gradient(145deg,#18212eeb,#121821f5);box-shadow:0 22px 70px #0005}.hero{border-radius:24px;padding:30px}.eyebrow{margin-bottom:7px;color:#6ea8ff;font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.1em}h1{margin:0;font-size:clamp(26px,5vw,40px);line-height:1.15;letter-spacing:-.035em}.subline{margin:10px 0 24px;color:var(--muted)}.actions{display:flex;flex-wrap:wrap;gap:10px}.button{appearance:none;border:1px solid #4b8df8;border-radius:12px;background:var(--blue);color:white;padding:11px 16px;font:inherit;font-weight:750;cursor:pointer}.button.secondary{border-color:var(--line);background:#151c26;color:#d9e2ef}.button.done{border-color:#249f77;background:#16765b}\\n.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:18px}.stat{min-width:0;border:1px solid #293647;border-radius:15px;background:#10161f;padding:16px}.stat span{display:block;color:var(--muted);font-size:12px}.stat strong{display:block;margin-top:7px;font-size:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.tabs{display:flex;gap:5px;margin:20px 0 0;padding:5px;border:1px solid var(--line);border-radius:14px;background:#0e141d;overflow:auto}.tab{flex:1;min-width:max-content;border:0;border-radius:10px;background:transparent;color:#8f9bb0;padding:10px 14px;font:inherit;font-weight:700;cursor:pointer}.tab.active{background:#172b49;color:#72aaff}.panel{display:none}.panel.active{display:block}.layout{display:grid;grid-template-columns:1.45fr .8fr;gap:18px;margin-top:18px}.block{border-radius:20px;padding:22px}.block h2{margin:0 0 16px;font-size:17px}.connections{display:grid;gap:10px}.connection{position:relative;display:grid;gap:3px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:15px 16px}.connection>strong{padding-right:100px}.connection>span{color:var(--muted);font-size:12px}.protocol{position:absolute;top:13px;right:13px;padding:4px 8px;border-radius:8px;background:#14294a;color:#65a4ff;font-size:10px;font-weight:800}.connection-traffic{display:flex;align-items:end;justify-content:space-between;gap:14px;margin-top:12px;padding-top:11px;border-top:1px solid #25303f}.connection-traffic b{font-size:15px}.connection-traffic small{color:#8090a8;text-align:right}.details{display:grid;gap:0}.row{display:flex;justify-content:space-between;gap:18px;padding:13px 0;border-bottom:1px solid #273141}.row:last-child{border-bottom:0}.row span{color:var(--muted)}.row strong{text-align:right}.subscription-row{display:flex;align-items:center;gap:12px;border:1px solid #2c3849;border-radius:14px;background:#10161f;padding:14px}.sub-icon{display:grid;place-items:center;width:42px;height:42px;border-radius:11px;background:#153c22;color:#54d576;font-weight:800}.sub-value{min-width:0;flex:1}.sub-value strong{display:block}.sub-value code{display:block;color:#8f9bb0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.qr-box{display:flex;align-items:center;gap:22px;margin-top:15px;border:1px dashed #31517f;border-radius:16px;background:#101720;padding:17px}.qr-box img,.qr-empty{width:132px;height:132px;border-radius:10px;background:white;padding:8px;object-fit:contain}.qr-empty{display:grid;place-items:center;color:#111;font-size:25px;font-weight:900}.qr-copy h3{margin:0 0 7px}.qr-copy p{margin:0;color:var(--muted)}.apps{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}.app-card{border:1px solid #293647;border-radius:14px;background:#10161f;padding:16px}.app-card strong{display:block}.app-card span{display:block;margin-top:4px;color:var(--muted);font-size:12px}.config-list{display:grid;gap:9px}.config-row{display:flex;align-items:center;gap:14px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:12px}.config-main{min-width:0;flex:1}.config-main>div{display:flex;gap:6px}.config-main>div b{padding:3px 7px;border-radius:6px;background:#14294a;color:#72aaff;font-size:10px;text-transform:uppercase}.config-main>strong{display:block;margin-top:6px}.config-main>span{display:block;color:var(--muted);font-size:11px}.config-actions{display:flex;gap:7px}.mini{border:1px solid #35445a;border-radius:9px;background:#151d28;color:#dce5f2;padding:8px 10px;font:inherit;font-size:12px;font-weight:700;cursor:pointer}.mini.done{border-color:#249f77;color:#55d4aa}.config-note{max-width:150px;color:#7f8ca1;font-size:11px;text-align:right}.qr-modal{position:fixed;inset:0;z-index:50;display:grid;place-items:center;padding:20px;background:#03060acc;backdrop-filter:blur(8px)}.qr-dialog{position:relative;width:min(390px,100%);border:1px solid #34445b;border-radius:20px;background:#151c26;padding:28px;text-align:center;box-shadow:0 30px 100px #000}.qr-dialog img{display:block;width:230px;height:230px;margin:16px auto 10px;border-radius:14px;background:white;padding:10px}.qr-dialog h3{margin:0;font-size:19px}.qr-dialog p{margin:0;color:var(--muted)}.modal-close{position:absolute;top:12px;right:12px;width:36px;height:36px;border:1px solid #364257;border-radius:10px;background:#111720;color:white;font-size:20px;cursor:pointer}.notice{margin-top:18px;padding:16px 18px;border:1px solid #28436b;border-radius:15px;background:#11223b;color:#c7dbfa}.notice strong{display:block;margin-bottom:4px;color:#f2f7ff}.notice p{margin:0;color:#9fb1ca}.foot{text-align:center;color:#68758a;font-size:12px;margin-top:20px}.empty{color:var(--muted);padding:14px}\\n@media(max-width:760px){.wrap{width:min(100% - 20px,980px);padding-top:20px}.hero{padding:21px}.stats{grid-template-columns:repeat(2,1fr)}.layout{grid-template-columns:1fr}.top{margin-bottom:14px}.connection>strong{padding-right:0;padding-top:28px}.protocol{left:13px;right:auto}.row{align-items:flex-start}.row strong{max-width:58%}.qr-box{align-items:flex-start}.apps{grid-template-columns:1fr}}@media(max-width:480px){.qr-box{flex-direction:column}.qr-box img,.qr-empty{width:116px;height:116px}.subscription-row{align-items:flex-start;flex-wrap:wrap}.sub-value{width:calc(100% - 58px);flex:none}}\\n.subscription-row{border-color:#303b4b;border-radius:12px;background:#171d26;padding:13px}.sub-icon{width:40px;height:40px;border:1px solid #3266ad;border-radius:10px;background:#132c52;color:#67a6ff;font-size:11px;letter-spacing:.04em}.sub-value strong{font-size:13px}.sub-value code{margin-top:2px;color:#8795aa;font-size:11px}.qr-box{border-color:#315887;border-radius:12px;background:#171d26}.qr-box img,.qr-empty{border-radius:8px}.config-main>div b{border:1px solid #294e82;border-radius:5px;background:#132845;color:#67a6ff}.mini{border-radius:8px;background:#171d26}\\n.app-recommend{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-top:15px;padding:16px;border:1px solid #315887;border-radius:12px;background:linear-gradient(135deg,#132845,#171d26)}.app-recommend strong,.app-recommend span{display:block}.app-recommend span{margin-top:3px;color:var(--muted);font-size:12px}.app-actions{display:flex;gap:8px;flex-wrap:wrap}.button-link{text-decoration:none;text-align:center}.failover-note{display:flex;align-items:center;gap:9px;margin-top:14px;color:#a9bdd8;font-size:12px}.failover-note i{width:8px;height:8px;border-radius:50%;background:#35d399;box-shadow:0 0 0 4px #35d39918}.devices{display:grid;gap:9px}.device-card{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:13px;border:1px solid #303b4b;border-radius:12px;background:#171d26}.device-card.revoked{opacity:.7}.device-copy{min-width:0}.device-copy strong,.device-copy small{display:block}.device-copy small{margin-top:3px;color:var(--muted);font-size:11px}.device-state{display:inline-block;margin-bottom:5px;color:#51d7aa;font-size:10px;font-weight:800;text-transform:uppercase}.revoked .device-state{color:#ff7485}.device-actions,.device-actions form{display:flex;align-items:center;gap:7px}.device-actions input{width:170px;border:1px solid #35445a;border-radius:8px;background:#10161f;color:var(--text);padding:8px 9px;font:inherit;font-size:12px}.mini.danger{border-color:#663541;color:#ff7d8c}@media(max-width:650px){.app-recommend,.device-card{align-items:stretch;flex-direction:column}.device-actions,.device-actions form{width:100%}.device-actions form{flex:1}.device-actions input{width:100%;min-width:0}.app-actions .button{flex:1}}\\n@media(max-width:600px){\\n .wrap{width:calc(100% - 20px);padding:12px 0 28px}\\n .hero,.block{padding:14px}\\n .button,.tab,.mini{min-height:44px}\\n .actions,.app-actions{gap:7px}\\n .stats{gap:8px}.stat{padding:10px}.stat strong{white-space:normal;overflow-wrap:anywhere}\\n .tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}\\n .tab{padding:7px 4px;text-align:center;justify-content:center}\\n .subscription-row,.config-row,.device-card{min-width:0}\\n .device-actions input{font-size:16px}\\n .qr-box,.app-recommend{gap:12px}\\n}\\n</style></head><body><main class=\\"wrap\\">\\n<div class=\\"top\\"><div class=\\"brand\\"><div class=\\"mark\\">WPO</div><span>WEB PANEL ONLINE</span></div><div class=\\"status ok\\"><i class=\\"dot\\"></i>Доступна</div></div>\\n<section class=\\"hero\\"><div class=\\"eyebrow\\">Ваша подписка</div><h1>WPO VPN</h1><p class=\\"subline\\">Все подключения и состояние доступа в одном месте.</p>\\n<div class=\\"actions\\"><button class=\\"button\\" data-copy-sub>Скопировать ссылку</button><button class=\\"button secondary\\" data-open-tab=\\"subscription\\">Показать QR</button><button class=\\"button secondary\\" onclick=\\"location.reload()\\">Обновить данные</button></div>\\n<div class=\\"stats\\"><div class=\\"stat\\"><span>Использовано</span><strong>0 Б</strong></div><div class=\\"stat\\"><span>Получено</span><strong>↓ 0 Б</strong></div><div class=\\"stat\\"><span>Отправлено</span><strong>↑ 0 Б</strong></div><div class=\\"stat\\"><span>Устройства</span><strong>Общий профиль</strong></div><div class=\\"stat\\"><span>Срок действия</span><strong>Без срока</strong></div><div class=\\"stat\\"><span>Лимит трафика</span><strong>Без лимита</strong></div></div></section>\\n<nav class=\\"tabs\\" role=\\"tablist\\"><button class=\\"tab active\\" data-tab=\\"overview\\">Обзор</button><button class=\\"tab\\" data-tab=\\"subscription\\">Подписка</button><button class=\\"tab\\" data-tab=\\"configs\\">Конфиги</button></nav>\\n<section class=\\"panel active\\" data-panel=\\"overview\\"><div class=\\"layout\\"><section class=\\"block\\"><h2>Доступные подключения</h2><div class=\\"connections\\"><div class=\\"empty\\">В подписке пока нет доступных подключений.</div></div></section>\\n<aside class=\\"block\\"><h2>Информация</h2><div class=\\"details\\"><div class=\\"row\\"><span>Создана</span><strong>Нет данных</strong></div><div class=\\"row\\"><span>Последняя активность</span><strong>Ещё не использовалась</strong></div><div class=\\"row\\"><span>Режим устройств</span><strong>Без привязки к устройству</strong></div><div class=\\"row\\"><span>Сервер</span><strong>example.com</strong></div></div></aside></div></section>\\n<section class=\\"panel\\" data-panel=\\"subscription\\"><div class=\\"block\\" style=\\"margin-top:18px\\"><h2>Ссылка подписки</h2><div class=\\"subscription-row\\"><div class=\\"sub-icon\\">SUB</div><div class=\\"sub-value\\"><strong>Подписка</strong><code>https://example.com/sub/demo</code></div><button class=\\"button secondary\\" data-copy-sub>Копировать</button></div><div class=\\"qr-box\\"><div class=\\"qr-empty\\">QR</div><div class=\\"qr-copy\\"><h3>Сканируйте телефоном</h3><p>Откройте сканер QR-кода в VPN-приложении, чтобы добавить подписку без ручного копирования.</p></div></div><div class=\\"app-recommend\\"><div><strong id=\\"app-title\\">Добавить в Happ</strong><span id=\\"app-hint\\">Подходящая версия будет определена по вашему устройству.</span></div><div class=\\"app-actions\\"><a class=\\"button button-link\\" href=\\"happ://add/https://example.com/sub/demo\\">Открыть в Happ</a><a class=\\"button secondary button-link\\" href=\\"https://happ.info/\\" target=\\"_blank\\" rel=\\"noopener\\">Скачать приложение</a></div></div></div></section>\\n<section class=\\"panel\\" data-panel=\\"configs\\"><div class=\\"block\\" style=\\"margin-top:18px\\"><h2>Конфиги в подписке</h2><div class=\\"config-list\\"><div class=\\"empty\\">В подписке пока нет доступных конфигов.</div></div></div></section>\\n\\n<div class=\\"notice\\"><strong>Как подключиться</strong><p>Скопируйте ссылку и добавьте её в приложение как подписку. </p></div>\\n<div class=\\"foot\\">WEB PANEL ONLINE</div>\\n<div class=\\"qr-modal\\" id=\\"config-qr-modal\\" hidden><div class=\\"qr-dialog\\"><button class=\\"modal-close\\" type=\\"button\\" aria-label=\\"Закрыть\\">×</button><h3 id=\\"config-qr-title\\">QR конфигурации</h3><img id=\\"config-qr-image\\" alt=\\"QR-код конфигурации\\"><p>Отсканируйте код в VPN-приложении.</p></div></div>\\n</main></body></html>";\n/* \n                                 Apache License\n                           Version 2.0, January 2004\n                        http://www.apache.org/licenses/\n\n   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\n\n   1. Definitions.\n\n      "License" shall mean the terms and conditions for use, reproduction,\n      and distribution as defined by Sections 1 through 9 of this document.\n\n      "Licensor" shall mean the copyright owner or entity authorized by\n      the copyright owner that is granting the License.\n\n      "Legal Entity" shall mean the union of the acting entity and all\n      other entities that control, are controlled by, or are under common\n      control with that entity. For the purposes of this definition,\n      "control" means (i) the power, direct or indirect, to cause the\n      direction or management of such entity, whether by contract or\n      otherwise, or (ii) ownership of fifty percent (50%) or more of the\n      outstanding shares, or (iii) beneficial ownership of such entity.\n\n      "You" (or "Your") shall mean an individual or Legal Entity\n      exercising permissions granted by this License.\n\n      "Source" form shall mean the preferred form for making modifications,\n      including but not limited to software source code, documentation\n      source, and configuration files.\n\n      "Object" form shall mean any form resulting from mechanical\n      transformation or translation of a Source form, including but\n      not limited to compiled object code, generated documentation,\n      and conversions to other media types.\n\n      "Work" shall mean the work of authorship, whether in Source or\n      Object form, made available under the License, as indicated by a\n      copyright notice that is included in or attached to the work\n      (an example is provided in the Appendix below).\n\n      "Derivative Works" shall mean any work, whether in Source or Object\n      form, that is based on (or derived from) the Work and for which the\n      editorial revisions, annotations, elaborations, or other modifications\n      represent, as a whole, an original work of authorship. For the purposes\n      of this License, Derivative Works shall not include works that remain\n      separable from, or merely link (or bind by name) to the interfaces of,\n      the Work and Derivative Works thereof.\n\n      "Contribution" shall mean any work of authorship, including\n      the original version of the Work and any modifications or additions\n      to that Work or Derivative Works thereof, that is intentionally\n      submitted to Licensor for inclusion in the Work by the copyright owner\n      or by an individual or Legal Entity authorized to submit on behalf of\n      the copyright owner. For the purposes of this definition, "submitted"\n      means any form of electronic, verbal, or written communication sent\n      to the Licensor or its representatives, including but not limited to\n      communication on electronic mailing lists, source code control systems,\n      and issue tracking systems that are managed by, or on behalf of, the\n      Licensor for the purpose of discussing and improving the Work, but\n      excluding communication that is conspicuously marked or otherwise\n      designated in writing by the copyright owner as "Not a Contribution."\n\n      "Contributor" shall mean Licensor and any individual or Legal Entity\n      on behalf of whom a Contribution has been received by Licensor and\n      subsequently incorporated within the Work.\n\n   2. Grant of Copyright License. Subject to the terms and conditions of\n      this License, each Contributor hereby grants to You a perpetual,\n      worldwide, non-exclusive, no-charge, royalty-free, irrevocable\n      copyright license to reproduce, prepare Derivative Works of,\n      publicly display, publicly perform, sublicense, and distribute the\n      Work and such Derivative Works in Source or Object form.\n\n   3. Grant of Patent License. Subject to the terms and conditions of\n      this License, each Contributor hereby grants to You a perpetual,\n      worldwide, non-exclusive, no-charge, royalty-free, irrevocable\n      (except as stated in this section) patent license to make, have made,\n      use, offer to sell, sell, import, and otherwise transfer the Work,\n      where such license applies only to those patent claims licensable\n      by such Contributor that are necessarily infringed by their\n      Contribution(s) alone or by combination of their Contribution(s)\n      with the Work to which such Contribution(s) was submitted. If You\n      institute patent litigation against any entity (including a\n      cross-claim or counterclaim in a lawsuit) alleging that the Work\n      or a Contribution incorporated within the Work constitutes direct\n      or contributory patent infringement, then any patent licenses\n      granted to You under this License for that Work shall terminate\n      as of the date such litigation is filed.\n\n   4. Redistribution. You may reproduce and distribute copies of the\n      Work or Derivative Works thereof in any medium, with or without\n      modifications, and in Source or Object form, provided that You\n      meet the following conditions:\n\n      (a) You must give any other recipients of the Work or\n          Derivative Works a copy of this License; and\n\n      (b) You must cause any modified files to carry prominent notices\n          stating that You changed the files; and\n\n      (c) You must retain, in the Source form of any Derivative Works\n          that You distribute, all copyright, patent, trademark, and\n          attribution notices from the Source form of the Work,\n          excluding those notices that do not pertain to any part of\n          the Derivative Works; and\n\n      (d) If the Work includes a "NOTICE" text file as part of its\n          distribution, then any Derivative Works that You distribute must\n          include a readable copy of the attribution notices contained\n          within such NOTICE file, excluding those notices that do not\n          pertain to any part of the Derivative Works, in at least one\n          of the following places: within a NOTICE text file distributed\n          as part of the Derivative Works; within the Source form or\n          documentation, if provided along with the Derivative Works; or,\n          within a display generated by the Derivative Works, if and\n          wherever such third-party notices normally appear. The contents\n          of the NOTICE file are for informational purposes only and\n          do not modify the License. You may add Your own attribution\n          notices within Derivative Works that You distribute, alongside\n          or as an addendum to the NOTICE text from the Work, provided\n          that such additional attribution notices cannot be construed\n          as modifying the License.\n\n      You may add Your own copyright statement to Your modifications and\n      may provide additional or different license terms and conditions\n      for use, reproduction, or distribution of Your modifications, or\n      for any such Derivative Works as a whole, provided Your use,\n      reproduction, and distribution of the Work otherwise complies with\n      the conditions stated in this License.\n\n   5. Submission of Contributions. Unless You explicitly state otherwise,\n      any Contribution intentionally submitted for inclusion in the Work\n      by You to the Licensor shall be under the terms and conditions of\n      this License, without any additional terms or conditions.\n      Notwithstanding the above, nothing herein shall supersede or modify\n      the terms of any separate license agreement you may have executed\n      with Licensor regarding such Contributions.\n\n   6. Trademarks. This License does not grant permission to use the trade\n      names, trademarks, service marks, or product names of the Licensor,\n      except as required for reasonable and customary use in describing the\n      origin of the Work and reproducing the content of the NOTICE file.\n\n   7. Disclaimer of Warranty. Unless required by applicable law or\n      agreed to in writing, Licensor provides the Work (and each\n      Contributor provides its Contributions) on an "AS IS" BASIS,\n      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or\n      implied, including, without limitation, any warranties or conditions\n      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A\n      PARTICULAR PURPOSE. You are solely responsible for determining the\n      appropriateness of using or redistributing the Work and assume any\n      risks associated with Your exercise of permissions under this License.\n\n   8. Limitation of Liability. In no event and under no legal theory,\n      whether in tort (including negligence), contract, or otherwise,\n      unless required by applicable law (such as deliberate and grossly\n      negligent acts) or agreed to in writing, shall any Contributor be\n      liable to You for damages, including any direct, indirect, special,\n      incidental, or consequential damages of any character arising as a\n      result of this License or out of the use or inability to use the\n      Work (including but not limited to damages for loss of goodwill,\n      work stoppage, computer failure or malfunction, or any and all\n      other commercial damages or losses), even if such Contributor\n      has been advised of the possibility of such damages.\n\n   9. Accepting Warranty or Additional Liability. While redistributing\n      the Work or Derivative Works thereof, You may choose to offer,\n      and charge a fee for, acceptance of support, warranty, indemnity,\n      or other liability obligations and/or rights consistent with this\n      License. However, in accepting such obligations, You may act only\n      on Your own behalf and on Your sole responsibility, not on behalf\n      of any other Contributor, and only if You agree to indemnify,\n      defend, and hold each Contributor harmless for any liability\n      incurred by, or claims asserted against, such Contributor by reason\n      of your accepting any such warranty or additional liability.\n\n   END OF TERMS AND CONDITIONS\n\n   APPENDIX: How to apply the Apache License to your work.\n\n      To apply the Apache License to your work, attach the following\n      boilerplate notice, with the fields enclosed by brackets "[]"\n      replaced with your own identifying information. (Don\'t include\n      the brackets!)  The text should be enclosed in the appropriate\n      comment syntax for the file format. We also recommend that a\n      file or class name and description of purpose be included on the\n      same "printed page" as the copyright notice for easier\n      identification within third-party archives.\n\n   Copyright [yyyy] [name of copyright owner]\n\n   Licensed under the Apache License, Version 2.0 (the "License");\n   you may not use this file except in compliance with the License.\n   You may obtain a copy of the License at\n\n       http://www.apache.org/licenses/LICENSE-2.0\n\n   Unless required by applicable law or agreed to in writing, software\n   distributed under the License is distributed on an "AS IS" BASIS,\n   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.\n   See the License for the specific language governing permissions and\n   limitations under the License.\n\n==============================================================\nThis product also include the following software:\n==============================================================\n\n QRCode for JavaScript\n\n Copyright (c) 2009 Kazuhiko Arase\n\n URL: http://www.d-project.com/\n\n Licensed under the MIT license:\n   http://www.opensource.org/licenses/mit-license.php\n\n The word "QR Code" is registered trademark of \n DENSO WAVE INCORPORATED\n   http://www.denso-wave.com/qrcode/faqpatent-e.html\n\nLocated in ./vendor/QRCode\n- project has been modified to work in Node and some refactoring was done for code cleanup\n */\nconst QRModules={"QR8bitByte":function(module,exports,require){\nvar QRMode = require(\'./QRMode\');\n\nfunction QR8bitByte(data) {\n\tthis.mode = QRMode.MODE_8BIT_BYTE;\n\tthis.data = data;\n}\n\nQR8bitByte.prototype = {\n\n\tgetLength : function() {\n\t\treturn this.data.length;\n\t},\n\t\n\twrite : function(buffer) {\n\t\tfor (var i = 0; i < this.data.length; i++) {\n\t\t\t// not JIS ...\n\t\t\tbuffer.put(this.data.charCodeAt(i), 8);\n\t\t}\n\t}\n};\n\nmodule.exports = QR8bitByte;\n\n},"QRBitBuffer":function(module,exports,require){\nfunction QRBitBuffer() {\n\tthis.buffer = [];\n\tthis.length = 0;\n}\n\nQRBitBuffer.prototype = {\n\n\tget : function(index) {\n\t\tvar bufIndex = Math.floor(index / 8);\n\t\treturn ( (this.buffer[bufIndex] >>> (7 - index % 8) ) & 1) == 1;\n\t},\n\t\n\tput : function(num, length) {\n\t\tfor (var i = 0; i < length; i++) {\n\t\t\tthis.putBit( ( (num >>> (length - i - 1) ) & 1) == 1);\n\t\t}\n\t},\n\t\n\tgetLengthInBits : function() {\n\t\treturn this.length;\n\t},\n\t\n\tputBit : function(bit) {\n\t\n\t\tvar bufIndex = Math.floor(this.length / 8);\n\t\tif (this.buffer.length <= bufIndex) {\n\t\t\tthis.buffer.push(0);\n\t\t}\n\t\n\t\tif (bit) {\n\t\t\tthis.buffer[bufIndex] |= (0x80 >>> (this.length % 8) );\n\t\t}\n\t\n\t\tthis.length++;\n\t}\n};\n\nmodule.exports = QRBitBuffer;\n\n},"QRErrorCorrectLevel":function(module,exports,require){\nmodule.exports = {\n\tL : 1,\n\tM : 0,\n\tQ : 3,\n\tH : 2\n};\n\n\n},"QRMaskPattern":function(module,exports,require){\nmodule.exports = {\n\tPATTERN000 : 0,\n\tPATTERN001 : 1,\n\tPATTERN010 : 2,\n\tPATTERN011 : 3,\n\tPATTERN100 : 4,\n\tPATTERN101 : 5,\n\tPATTERN110 : 6,\n\tPATTERN111 : 7\n};\n\n},"QRMath":function(module,exports,require){\nvar QRMath = {\n\n\tglog : function(n) {\n\t\n\t\tif (n < 1) {\n\t\t\tthrow new Error("glog(" + n + ")");\n\t\t}\n\t\t\n\t\treturn QRMath.LOG_TABLE[n];\n\t},\n\t\n\tgexp : function(n) {\n\t\n\t\twhile (n < 0) {\n\t\t\tn += 255;\n\t\t}\n\t\n\t\twhile (n >= 256) {\n\t\t\tn -= 255;\n\t\t}\n\t\n\t\treturn QRMath.EXP_TABLE[n];\n\t},\n\t\n\tEXP_TABLE : new Array(256),\n\t\n\tLOG_TABLE : new Array(256)\n\n};\n\t\nfor (var i = 0; i < 8; i++) {\n\tQRMath.EXP_TABLE[i] = 1 << i;\n}\nfor (var i = 8; i < 256; i++) {\n\tQRMath.EXP_TABLE[i] = QRMath.EXP_TABLE[i - 4]\n\t\t^ QRMath.EXP_TABLE[i - 5]\n\t\t^ QRMath.EXP_TABLE[i - 6]\n\t\t^ QRMath.EXP_TABLE[i - 8];\n}\nfor (var i = 0; i < 255; i++) {\n\tQRMath.LOG_TABLE[QRMath.EXP_TABLE[i] ] = i;\n}\n\nmodule.exports = QRMath;\n\n},"QRMode":function(module,exports,require){\nmodule.exports = {\n    MODE_NUMBER :       1 << 0,\n    MODE_ALPHA_NUM :    1 << 1,\n    MODE_8BIT_BYTE :    1 << 2,\n    MODE_KANJI :        1 << 3\n};\n\n},"QRPolynomial":function(module,exports,require){\nvar QRMath = require(\'./QRMath\');\n\nfunction QRPolynomial(num, shift) {\n\tif (num.length === undefined) {\n\t\tthrow new Error(num.length + "/" + shift);\n\t}\n\n\tvar offset = 0;\n\n\twhile (offset < num.length && num[offset] === 0) {\n\t\toffset++;\n\t}\n\n\tthis.num = new Array(num.length - offset + shift);\n\tfor (var i = 0; i < num.length - offset; i++) {\n\t\tthis.num[i] = num[i + offset];\n\t}\n}\n\nQRPolynomial.prototype = {\n\n\tget : function(index) {\n\t\treturn this.num[index];\n\t},\n\t\n\tgetLength : function() {\n\t\treturn this.num.length;\n\t},\n\t\n\tmultiply : function(e) {\n\t\n\t\tvar num = new Array(this.getLength() + e.getLength() - 1);\n\t\n\t\tfor (var i = 0; i < this.getLength(); i++) {\n\t\t\tfor (var j = 0; j < e.getLength(); j++) {\n\t\t\t\tnum[i + j] ^= QRMath.gexp(QRMath.glog(this.get(i) ) + QRMath.glog(e.get(j) ) );\n\t\t\t}\n\t\t}\n\t\n\t\treturn new QRPolynomial(num, 0);\n\t},\n\t\n\tmod : function(e) {\n\t\n\t\tif (this.getLength() - e.getLength() < 0) {\n\t\t\treturn this;\n\t\t}\n\t\n\t\tvar ratio = QRMath.glog(this.get(0) ) - QRMath.glog(e.get(0) );\n\t\n\t\tvar num = new Array(this.getLength() );\n\t\t\n\t\tfor (var i = 0; i < this.getLength(); i++) {\n\t\t\tnum[i] = this.get(i);\n\t\t}\n\t\t\n\t\tfor (var x = 0; x < e.getLength(); x++) {\n\t\t\tnum[x] ^= QRMath.gexp(QRMath.glog(e.get(x) ) + ratio);\n\t\t}\n\t\n\t\t// recursive call\n\t\treturn new QRPolynomial(num, 0).mod(e);\n\t}\n};\n\nmodule.exports = QRPolynomial;\n\n},"QRRSBlock":function(module,exports,require){\nvar QRErrorCorrectLevel = require(\'./QRErrorCorrectLevel\');\n\nfunction QRRSBlock(totalCount, dataCount) {\n\tthis.totalCount = totalCount;\n\tthis.dataCount  = dataCount;\n}\n\nQRRSBlock.RS_BLOCK_TABLE = [\n\n\t// L\n\t// M\n\t// Q\n\t// H\n\n\t// 1\n\t[1, 26, 19],\n\t[1, 26, 16],\n\t[1, 26, 13],\n\t[1, 26, 9],\n\t\n\t// 2\n\t[1, 44, 34],\n\t[1, 44, 28],\n\t[1, 44, 22],\n\t[1, 44, 16],\n\n\t// 3\n\t[1, 70, 55],\n\t[1, 70, 44],\n\t[2, 35, 17],\n\t[2, 35, 13],\n\n\t// 4\t\t\n\t[1, 100, 80],\n\t[2, 50, 32],\n\t[2, 50, 24],\n\t[4, 25, 9],\n\t\n\t// 5\n\t[1, 134, 108],\n\t[2, 67, 43],\n\t[2, 33, 15, 2, 34, 16],\n\t[2, 33, 11, 2, 34, 12],\n\t\n\t// 6\n\t[2, 86, 68],\n\t[4, 43, 27],\n\t[4, 43, 19],\n\t[4, 43, 15],\n\t\n\t// 7\t\t\n\t[2, 98, 78],\n\t[4, 49, 31],\n\t[2, 32, 14, 4, 33, 15],\n\t[4, 39, 13, 1, 40, 14],\n\t\n\t// 8\n\t[2, 121, 97],\n\t[2, 60, 38, 2, 61, 39],\n\t[4, 40, 18, 2, 41, 19],\n\t[4, 40, 14, 2, 41, 15],\n\t\n\t// 9\n\t[2, 146, 116],\n\t[3, 58, 36, 2, 59, 37],\n\t[4, 36, 16, 4, 37, 17],\n\t[4, 36, 12, 4, 37, 13],\n\t\n\t// 10\t\t\n\t[2, 86, 68, 2, 87, 69],\n\t[4, 69, 43, 1, 70, 44],\n\t[6, 43, 19, 2, 44, 20],\n\t[6, 43, 15, 2, 44, 16],\n\n\t// 11\n\t[4, 101, 81],\n\t[1, 80, 50, 4, 81, 51],\n\t[4, 50, 22, 4, 51, 23],\n\t[3, 36, 12, 8, 37, 13],\n\n\t// 12\n\t[2, 116, 92, 2, 117, 93],\n\t[6, 58, 36, 2, 59, 37],\n\t[4, 46, 20, 6, 47, 21],\n\t[7, 42, 14, 4, 43, 15],\n\n\t// 13\n\t[4, 133, 107],\n\t[8, 59, 37, 1, 60, 38],\n\t[8, 44, 20, 4, 45, 21],\n\t[12, 33, 11, 4, 34, 12],\n\n\t// 14\n\t[3, 145, 115, 1, 146, 116],\n\t[4, 64, 40, 5, 65, 41],\n\t[11, 36, 16, 5, 37, 17],\n\t[11, 36, 12, 5, 37, 13],\n\n\t// 15\n\t[5, 109, 87, 1, 110, 88],\n\t[5, 65, 41, 5, 66, 42],\n\t[5, 54, 24, 7, 55, 25],\n\t[11, 36, 12],\n\n\t// 16\n\t[5, 122, 98, 1, 123, 99],\n\t[7, 73, 45, 3, 74, 46],\n\t[15, 43, 19, 2, 44, 20],\n\t[3, 45, 15, 13, 46, 16],\n\n\t// 17\n\t[1, 135, 107, 5, 136, 108],\n\t[10, 74, 46, 1, 75, 47],\n\t[1, 50, 22, 15, 51, 23],\n\t[2, 42, 14, 17, 43, 15],\n\n\t// 18\n\t[5, 150, 120, 1, 151, 121],\n\t[9, 69, 43, 4, 70, 44],\n\t[17, 50, 22, 1, 51, 23],\n\t[2, 42, 14, 19, 43, 15],\n\n\t// 19\n\t[3, 141, 113, 4, 142, 114],\n\t[3, 70, 44, 11, 71, 45],\n\t[17, 47, 21, 4, 48, 22],\n\t[9, 39, 13, 16, 40, 14],\n\n\t// 20\n\t[3, 135, 107, 5, 136, 108],\n\t[3, 67, 41, 13, 68, 42],\n\t[15, 54, 24, 5, 55, 25],\n\t[15, 43, 15, 10, 44, 16],\n\n\t// 21\n\t[4, 144, 116, 4, 145, 117],\n\t[17, 68, 42],\n\t[17, 50, 22, 6, 51, 23],\n\t[19, 46, 16, 6, 47, 17],\n\n\t// 22\n\t[2, 139, 111, 7, 140, 112],\n\t[17, 74, 46],\n\t[7, 54, 24, 16, 55, 25],\n\t[34, 37, 13],\n\n\t// 23\n\t[4, 151, 121, 5, 152, 122],\n\t[4, 75, 47, 14, 76, 48],\n\t[11, 54, 24, 14, 55, 25],\n\t[16, 45, 15, 14, 46, 16],\n\n\t// 24\n\t[6, 147, 117, 4, 148, 118],\n\t[6, 73, 45, 14, 74, 46],\n\t[11, 54, 24, 16, 55, 25],\n\t[30, 46, 16, 2, 47, 17],\n\n\t// 25\n\t[8, 132, 106, 4, 133, 107],\n\t[8, 75, 47, 13, 76, 48],\n\t[7, 54, 24, 22, 55, 25],\n\t[22, 45, 15, 13, 46, 16],\n\n\t// 26\n\t[10, 142, 114, 2, 143, 115],\n\t[19, 74, 46, 4, 75, 47],\n\t[28, 50, 22, 6, 51, 23],\n\t[33, 46, 16, 4, 47, 17],\n\n\t// 27\n\t[8, 152, 122, 4, 153, 123],\n\t[22, 73, 45, 3, 74, 46],\n\t[8, 53, 23, 26, 54, 24],\n\t[12, 45, 15, 28, 46, 16],\n\n\t// 28\n\t[3, 147, 117, 10, 148, 118],\n\t[3, 73, 45, 23, 74, 46],\n\t[4, 54, 24, 31, 55, 25],\n\t[11, 45, 15, 31, 46, 16],\n\n\t// 29\n\t[7, 146, 116, 7, 147, 117],\n\t[21, 73, 45, 7, 74, 46],\n\t[1, 53, 23, 37, 54, 24],\n\t[19, 45, 15, 26, 46, 16],\n\n\t// 30\n\t[5, 145, 115, 10, 146, 116],\n\t[19, 75, 47, 10, 76, 48],\n\t[15, 54, 24, 25, 55, 25],\n\t[23, 45, 15, 25, 46, 16],\n\n\t// 31\n\t[13, 145, 115, 3, 146, 116],\n\t[2, 74, 46, 29, 75, 47],\n\t[42, 54, 24, 1, 55, 25],\n\t[23, 45, 15, 28, 46, 16],\n\n\t// 32\n\t[17, 145, 115],\n\t[10, 74, 46, 23, 75, 47],\n\t[10, 54, 24, 35, 55, 25],\n\t[19, 45, 15, 35, 46, 16],\n\n\t// 33\n\t[17, 145, 115, 1, 146, 116],\n\t[14, 74, 46, 21, 75, 47],\n\t[29, 54, 24, 19, 55, 25],\n\t[11, 45, 15, 46, 46, 16],\n\n\t// 34\n\t[13, 145, 115, 6, 146, 116],\n\t[14, 74, 46, 23, 75, 47],\n\t[44, 54, 24, 7, 55, 25],\n\t[59, 46, 16, 1, 47, 17],\n\n\t// 35\n\t[12, 151, 121, 7, 152, 122],\n\t[12, 75, 47, 26, 76, 48],\n\t[39, 54, 24, 14, 55, 25],\n\t[22, 45, 15, 41, 46, 16],\n\n\t// 36\n\t[6, 151, 121, 14, 152, 122],\n\t[6, 75, 47, 34, 76, 48],\n\t[46, 54, 24, 10, 55, 25],\n\t[2, 45, 15, 64, 46, 16],\n\n\t// 37\n\t[17, 152, 122, 4, 153, 123],\n\t[29, 74, 46, 14, 75, 47],\n\t[49, 54, 24, 10, 55, 25],\n\t[24, 45, 15, 46, 46, 16],\n\n\t// 38\n\t[4, 152, 122, 18, 153, 123],\n\t[13, 74, 46, 32, 75, 47],\n\t[48, 54, 24, 14, 55, 25],\n\t[42, 45, 15, 32, 46, 16],\n\n\t// 39\n\t[20, 147, 117, 4, 148, 118],\n\t[40, 75, 47, 7, 76, 48],\n\t[43, 54, 24, 22, 55, 25],\n\t[10, 45, 15, 67, 46, 16],\n\n\t// 40\n\t[19, 148, 118, 6, 149, 119],\n\t[18, 75, 47, 31, 76, 48],\n\t[34, 54, 24, 34, 55, 25],\n\t[20, 45, 15, 61, 46, 16]\n];\n\nQRRSBlock.getRSBlocks = function(typeNumber, errorCorrectLevel) {\n\t\n\tvar rsBlock = QRRSBlock.getRsBlockTable(typeNumber, errorCorrectLevel);\n\t\n\tif (rsBlock === undefined) {\n\t\tthrow new Error("bad rs block @ typeNumber:" + typeNumber + "/errorCorrectLevel:" + errorCorrectLevel);\n\t}\n\n\tvar length = rsBlock.length / 3;\n\t\n\tvar list = [];\n\t\n\tfor (var i = 0; i < length; i++) {\n\n\t\tvar count = rsBlock[i * 3 + 0];\n\t\tvar totalCount = rsBlock[i * 3 + 1];\n\t\tvar dataCount  = rsBlock[i * 3 + 2];\n\n\t\tfor (var j = 0; j < count; j++) {\n\t\t\tlist.push(new QRRSBlock(totalCount, dataCount) );\t\n\t\t}\n\t}\n\t\n\treturn list;\n};\n\nQRRSBlock.getRsBlockTable = function(typeNumber, errorCorrectLevel) {\n\n\tswitch(errorCorrectLevel) {\n\tcase QRErrorCorrectLevel.L :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 0];\n\tcase QRErrorCorrectLevel.M :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 1];\n\tcase QRErrorCorrectLevel.Q :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 2];\n\tcase QRErrorCorrectLevel.H :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 3];\n\tdefault :\n\t\treturn undefined;\n\t}\n};\n\nmodule.exports = QRRSBlock;\n\n},"QRUtil":function(module,exports,require){\nvar QRMode = require(\'./QRMode\');\nvar QRPolynomial = require(\'./QRPolynomial\');\nvar QRMath = require(\'./QRMath\');\nvar QRMaskPattern = require(\'./QRMaskPattern\');\n\nvar QRUtil = {\n\n    PATTERN_POSITION_TABLE : [\n        [],\n        [6, 18],\n        [6, 22],\n        [6, 26],\n        [6, 30],\n        [6, 34],\n        [6, 22, 38],\n        [6, 24, 42],\n        [6, 26, 46],\n        [6, 28, 50],\n        [6, 30, 54],        \n        [6, 32, 58],\n        [6, 34, 62],\n        [6, 26, 46, 66],\n        [6, 26, 48, 70],\n        [6, 26, 50, 74],\n        [6, 30, 54, 78],\n        [6, 30, 56, 82],\n        [6, 30, 58, 86],\n        [6, 34, 62, 90],\n        [6, 28, 50, 72, 94],\n        [6, 26, 50, 74, 98],\n        [6, 30, 54, 78, 102],\n        [6, 28, 54, 80, 106],\n        [6, 32, 58, 84, 110],\n        [6, 30, 58, 86, 114],\n        [6, 34, 62, 90, 118],\n        [6, 26, 50, 74, 98, 122],\n        [6, 30, 54, 78, 102, 126],\n        [6, 26, 52, 78, 104, 130],\n        [6, 30, 56, 82, 108, 134],\n        [6, 34, 60, 86, 112, 138],\n        [6, 30, 58, 86, 114, 142],\n        [6, 34, 62, 90, 118, 146],\n        [6, 30, 54, 78, 102, 126, 150],\n        [6, 24, 50, 76, 102, 128, 154],\n        [6, 28, 54, 80, 106, 132, 158],\n        [6, 32, 58, 84, 110, 136, 162],\n        [6, 26, 54, 82, 110, 138, 166],\n        [6, 30, 58, 86, 114, 142, 170]\n    ],\n\n    G15 : (1 << 10) | (1 << 8) | (1 << 5) | (1 << 4) | (1 << 2) | (1 << 1) | (1 << 0),\n    G18 : (1 << 12) | (1 << 11) | (1 << 10) | (1 << 9) | (1 << 8) | (1 << 5) | (1 << 2) | (1 << 0),\n    G15_MASK : (1 << 14) | (1 << 12) | (1 << 10)    | (1 << 4) | (1 << 1),\n\n    getBCHTypeInfo : function(data) {\n        var d = data << 10;\n        while (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G15) >= 0) {\n            d ^= (QRUtil.G15 << (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G15) ) );    \n        }\n        return ( (data << 10) | d) ^ QRUtil.G15_MASK;\n    },\n\n    getBCHTypeNumber : function(data) {\n        var d = data << 12;\n        while (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G18) >= 0) {\n            d ^= (QRUtil.G18 << (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G18) ) );    \n        }\n        return (data << 12) | d;\n    },\n\n    getBCHDigit : function(data) {\n\n        var digit = 0;\n\n        while (data !== 0) {\n            digit++;\n            data >>>= 1;\n        }\n\n        return digit;\n    },\n\n    getPatternPosition : function(typeNumber) {\n        return QRUtil.PATTERN_POSITION_TABLE[typeNumber - 1];\n    },\n\n    getMask : function(maskPattern, i, j) {\n        \n        switch (maskPattern) {\n            \n        case QRMaskPattern.PATTERN000 : return (i + j) % 2 === 0;\n        case QRMaskPattern.PATTERN001 : return i % 2 === 0;\n        case QRMaskPattern.PATTERN010 : return j % 3 === 0;\n        case QRMaskPattern.PATTERN011 : return (i + j) % 3 === 0;\n        case QRMaskPattern.PATTERN100 : return (Math.floor(i / 2) + Math.floor(j / 3) ) % 2 === 0;\n        case QRMaskPattern.PATTERN101 : return (i * j) % 2 + (i * j) % 3 === 0;\n        case QRMaskPattern.PATTERN110 : return ( (i * j) % 2 + (i * j) % 3) % 2 === 0;\n        case QRMaskPattern.PATTERN111 : return ( (i * j) % 3 + (i + j) % 2) % 2 === 0;\n\n        default :\n            throw new Error("bad maskPattern:" + maskPattern);\n        }\n    },\n\n    getErrorCorrectPolynomial : function(errorCorrectLength) {\n\n        var a = new QRPolynomial([1], 0);\n\n        for (var i = 0; i < errorCorrectLength; i++) {\n            a = a.multiply(new QRPolynomial([1, QRMath.gexp(i)], 0) );\n        }\n\n        return a;\n    },\n\n    getLengthInBits : function(mode, type) {\n\n        if (1 <= type && type < 10) {\n\n            // 1 - 9\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 10;\n            case QRMode.MODE_ALPHA_NUM  : return 9;\n            case QRMode.MODE_8BIT_BYTE  : return 8;\n            case QRMode.MODE_KANJI      : return 8;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else if (type < 27) {\n\n            // 10 - 26\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 12;\n            case QRMode.MODE_ALPHA_NUM  : return 11;\n            case QRMode.MODE_8BIT_BYTE  : return 16;\n            case QRMode.MODE_KANJI      : return 10;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else if (type < 41) {\n\n            // 27 - 40\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 14;\n            case QRMode.MODE_ALPHA_NUM  : return 13;\n            case QRMode.MODE_8BIT_BYTE  : return 16;\n            case QRMode.MODE_KANJI      : return 12;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else {\n            throw new Error("type:" + type);\n        }\n    },\n\n    getLostPoint : function(qrCode) {\n        \n        var moduleCount = qrCode.getModuleCount();\n        var lostPoint = 0;\n        var row = 0; \n        var col = 0;\n\n        \n        // LEVEL1\n        \n        for (row = 0; row < moduleCount; row++) {\n\n            for (col = 0; col < moduleCount; col++) {\n\n                var sameCount = 0;\n                var dark = qrCode.isDark(row, col);\n\n                for (var r = -1; r <= 1; r++) {\n\n                    if (row + r < 0 || moduleCount <= row + r) {\n                        continue;\n                    }\n\n                    for (var c = -1; c <= 1; c++) {\n\n                        if (col + c < 0 || moduleCount <= col + c) {\n                            continue;\n                        }\n\n                        if (r === 0 && c === 0) {\n                            continue;\n                        }\n\n                        if (dark === qrCode.isDark(row + r, col + c) ) {\n                            sameCount++;\n                        }\n                    }\n                }\n\n                if (sameCount > 5) {\n                    lostPoint += (3 + sameCount - 5);\n                }\n            }\n        }\n\n        // LEVEL2\n\n        for (row = 0; row < moduleCount - 1; row++) {\n            for (col = 0; col < moduleCount - 1; col++) {\n                var count = 0;\n                if (qrCode.isDark(row,     col    ) ) count++;\n                if (qrCode.isDark(row + 1, col    ) ) count++;\n                if (qrCode.isDark(row,     col + 1) ) count++;\n                if (qrCode.isDark(row + 1, col + 1) ) count++;\n                if (count === 0 || count === 4) {\n                    lostPoint += 3;\n                }\n            }\n        }\n\n        // LEVEL3\n\n        for (row = 0; row < moduleCount; row++) {\n            for (col = 0; col < moduleCount - 6; col++) {\n                if (qrCode.isDark(row, col) && \n                        !qrCode.isDark(row, col + 1) && \n                         qrCode.isDark(row, col + 2) && \n                         qrCode.isDark(row, col + 3) && \n                         qrCode.isDark(row, col + 4) && \n                        !qrCode.isDark(row, col + 5) && \n                         qrCode.isDark(row, col + 6) ) {\n                    lostPoint += 40;\n                }\n            }\n        }\n\n        for (col = 0; col < moduleCount; col++) {\n            for (row = 0; row < moduleCount - 6; row++) {\n                if (qrCode.isDark(row, col) &&\n                        !qrCode.isDark(row + 1, col) &&\n                         qrCode.isDark(row + 2, col) &&\n                         qrCode.isDark(row + 3, col) &&\n                         qrCode.isDark(row + 4, col) &&\n                        !qrCode.isDark(row + 5, col) &&\n                         qrCode.isDark(row + 6, col) ) {\n                    lostPoint += 40;\n                }\n            }\n        }\n\n        // LEVEL4\n        \n        var darkCount = 0;\n\n        for (col = 0; col < moduleCount; col++) {\n            for (row = 0; row < moduleCount; row++) {\n                if (qrCode.isDark(row, col) ) {\n                    darkCount++;\n                }\n            }\n        }\n        \n        var ratio = Math.abs(100 * darkCount / moduleCount / moduleCount - 50) / 5;\n        lostPoint += ratio * 10;\n\n        return lostPoint;       \n    }\n\n};\n\nmodule.exports = QRUtil;\n\n},"index":function(module,exports,require){\n//---------------------------------------------------------------------\n// QRCode for JavaScript\n//\n// Copyright (c) 2009 Kazuhiko Arase\n//\n// URL: http://www.d-project.com/\n//\n// Licensed under the MIT license:\n//   http://www.opensource.org/licenses/mit-license.php\n//\n// The word "QR Code" is registered trademark of \n// DENSO WAVE INCORPORATED\n//   http://www.denso-wave.com/qrcode/faqpatent-e.html\n//\n//---------------------------------------------------------------------\n// Modified to work in node for this project (and some refactoring)\n//---------------------------------------------------------------------\n\nvar QR8bitByte = require(\'./QR8bitByte\');\nvar QRUtil = require(\'./QRUtil\');\nvar QRPolynomial = require(\'./QRPolynomial\');\nvar QRRSBlock = require(\'./QRRSBlock\');\nvar QRBitBuffer = require(\'./QRBitBuffer\');\n\nfunction QRCode(typeNumber, errorCorrectLevel) {\n\tthis.typeNumber = typeNumber;\n\tthis.errorCorrectLevel = errorCorrectLevel;\n\tthis.modules = null;\n\tthis.moduleCount = 0;\n\tthis.dataCache = null;\n\tthis.dataList = [];\n}\n\nQRCode.prototype = {\n\t\n\taddData : function(data) {\n\t\tvar newData = new QR8bitByte(data);\n\t\tthis.dataList.push(newData);\n\t\tthis.dataCache = null;\n\t},\n\t\n\tisDark : function(row, col) {\n\t\tif (row < 0 || this.moduleCount <= row || col < 0 || this.moduleCount <= col) {\n\t\t\tthrow new Error(row + "," + col);\n\t\t}\n\t\treturn this.modules[row][col];\n\t},\n\n\tgetModuleCount : function() {\n\t\treturn this.moduleCount;\n\t},\n\t\n\tmake : function() {\n\t\t// Calculate automatically typeNumber if provided is < 1\n\t\tif (this.typeNumber < 1 ){\n\t\t\tvar typeNumber = 1;\n\t\t\tfor (typeNumber = 1; typeNumber < 40; typeNumber++) {\n\t\t\t\tvar rsBlocks = QRRSBlock.getRSBlocks(typeNumber, this.errorCorrectLevel);\n\n\t\t\t\tvar buffer = new QRBitBuffer();\n\t\t\t\tvar totalDataCount = 0;\n\t\t\t\tfor (var i = 0; i < rsBlocks.length; i++) {\n\t\t\t\t\ttotalDataCount += rsBlocks[i].dataCount;\n\t\t\t\t}\n\n\t\t\t\tfor (var x = 0; x < this.dataList.length; x++) {\n\t\t\t\t\tvar data = this.dataList[x];\n\t\t\t\t\tbuffer.put(data.mode, 4);\n\t\t\t\t\tbuffer.put(data.getLength(), QRUtil.getLengthInBits(data.mode, typeNumber) );\n\t\t\t\t\tdata.write(buffer);\n\t\t\t\t}\n\t\t\t\tif (buffer.getLengthInBits() <= totalDataCount * 8)\n\t\t\t\t\tbreak;\n\t\t\t}\n\t\t\tthis.typeNumber = typeNumber;\n\t\t}\n\t\tthis.makeImpl(false, this.getBestMaskPattern() );\n\t},\n\t\n\tmakeImpl : function(test, maskPattern) {\n\t\t\n\t\tthis.moduleCount = this.typeNumber * 4 + 17;\n\t\tthis.modules = new Array(this.moduleCount);\n\t\t\n\t\tfor (var row = 0; row < this.moduleCount; row++) {\n\t\t\t\n\t\t\tthis.modules[row] = new Array(this.moduleCount);\n\t\t\t\n\t\t\tfor (var col = 0; col < this.moduleCount; col++) {\n\t\t\t\tthis.modules[row][col] = null;//(col + row) % 3;\n\t\t\t}\n\t\t}\n\t\n\t\tthis.setupPositionProbePattern(0, 0);\n\t\tthis.setupPositionProbePattern(this.moduleCount - 7, 0);\n\t\tthis.setupPositionProbePattern(0, this.moduleCount - 7);\n\t\tthis.setupPositionAdjustPattern();\n\t\tthis.setupTimingPattern();\n\t\tthis.setupTypeInfo(test, maskPattern);\n\t\t\n\t\tif (this.typeNumber >= 7) {\n\t\t\tthis.setupTypeNumber(test);\n\t\t}\n\t\n\t\tif (this.dataCache === null) {\n\t\t\tthis.dataCache = QRCode.createData(this.typeNumber, this.errorCorrectLevel, this.dataList);\n\t\t}\n\t\n\t\tthis.mapData(this.dataCache, maskPattern);\n\t},\n\n\tsetupPositionProbePattern : function(row, col)  {\n\t\t\n\t\tfor (var r = -1; r <= 7; r++) {\n\t\t\t\n\t\t\tif (row + r <= -1 || this.moduleCount <= row + r) continue;\n\t\t\t\n\t\t\tfor (var c = -1; c <= 7; c++) {\n\t\t\t\t\n\t\t\t\tif (col + c <= -1 || this.moduleCount <= col + c) continue;\n\t\t\t\t\n\t\t\t\tif ( (0 <= r && r <= 6 && (c === 0 || c === 6) ) || \n                     (0 <= c && c <= 6 && (r === 0 || r === 6) ) || \n                     (2 <= r && r <= 4 && 2 <= c && c <= 4) ) {\n\t\t\t\t\tthis.modules[row + r][col + c] = true;\n\t\t\t\t} else {\n\t\t\t\t\tthis.modules[row + r][col + c] = false;\n\t\t\t\t}\n\t\t\t}\t\t\n\t\t}\t\t\n\t},\n\t\n\tgetBestMaskPattern : function() {\n\t\n\t\tvar minLostPoint = 0;\n\t\tvar pattern = 0;\n\t\n\t\tfor (var i = 0; i < 8; i++) {\n\t\t\t\n\t\t\tthis.makeImpl(true, i);\n\t\n\t\t\tvar lostPoint = QRUtil.getLostPoint(this);\n\t\n\t\t\tif (i === 0 || minLostPoint >  lostPoint) {\n\t\t\t\tminLostPoint = lostPoint;\n\t\t\t\tpattern = i;\n\t\t\t}\n\t\t}\n\t\n\t\treturn pattern;\n\t},\n\t\n\tcreateMovieClip : function(target_mc, instance_name, depth) {\n\t\n\t\tvar qr_mc = target_mc.createEmptyMovieClip(instance_name, depth);\n\t\tvar cs = 1;\n\t\n\t\tthis.make();\n\n\t\tfor (var row = 0; row < this.modules.length; row++) {\n\t\t\t\n\t\t\tvar y = row * cs;\n\t\t\t\n\t\t\tfor (var col = 0; col < this.modules[row].length; col++) {\n\t\n\t\t\t\tvar x = col * cs;\n\t\t\t\tvar dark = this.modules[row][col];\n\t\t\t\n\t\t\t\tif (dark) {\n\t\t\t\t\tqr_mc.beginFill(0, 100);\n\t\t\t\t\tqr_mc.moveTo(x, y);\n\t\t\t\t\tqr_mc.lineTo(x + cs, y);\n\t\t\t\t\tqr_mc.lineTo(x + cs, y + cs);\n\t\t\t\t\tqr_mc.lineTo(x, y + cs);\n\t\t\t\t\tqr_mc.endFill();\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\t\n\t\treturn qr_mc;\n\t},\n\n\tsetupTimingPattern : function() {\n\t\t\n\t\tfor (var r = 8; r < this.moduleCount - 8; r++) {\n\t\t\tif (this.modules[r][6] !== null) {\n\t\t\t\tcontinue;\n\t\t\t}\n\t\t\tthis.modules[r][6] = (r % 2 === 0);\n\t\t}\n\t\n\t\tfor (var c = 8; c < this.moduleCount - 8; c++) {\n\t\t\tif (this.modules[6][c] !== null) {\n\t\t\t\tcontinue;\n\t\t\t}\n\t\t\tthis.modules[6][c] = (c % 2 === 0);\n\t\t}\n\t},\n\t\n\tsetupPositionAdjustPattern : function() {\n\t\n\t\tvar pos = QRUtil.getPatternPosition(this.typeNumber);\n\t\t\n\t\tfor (var i = 0; i < pos.length; i++) {\n\t\t\n\t\t\tfor (var j = 0; j < pos.length; j++) {\n\t\t\t\n\t\t\t\tvar row = pos[i];\n\t\t\t\tvar col = pos[j];\n\t\t\t\t\n\t\t\t\tif (this.modules[row][col] !== null) {\n\t\t\t\t\tcontinue;\n\t\t\t\t}\n\t\t\t\t\n\t\t\t\tfor (var r = -2; r <= 2; r++) {\n\t\t\t\t\n\t\t\t\t\tfor (var c = -2; c <= 2; c++) {\n\t\t\t\t\t\n\t\t\t\t\t\tif (Math.abs(r) === 2 || \n                            Math.abs(c) === 2 ||\n                            (r === 0 && c === 0) ) {\n\t\t\t\t\t\t\tthis.modules[row + r][col + c] = true;\n\t\t\t\t\t\t} else {\n\t\t\t\t\t\t\tthis.modules[row + r][col + c] = false;\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t},\n\t\n\tsetupTypeNumber : function(test) {\n\t\n\t\tvar bits = QRUtil.getBCHTypeNumber(this.typeNumber);\n        var mod;\n\t\n\t\tfor (var i = 0; i < 18; i++) {\n\t\t\tmod = (!test && ( (bits >> i) & 1) === 1);\n\t\t\tthis.modules[Math.floor(i / 3)][i % 3 + this.moduleCount - 8 - 3] = mod;\n\t\t}\n\t\n\t\tfor (var x = 0; x < 18; x++) {\n\t\t\tmod = (!test && ( (bits >> x) & 1) === 1);\n\t\t\tthis.modules[x % 3 + this.moduleCount - 8 - 3][Math.floor(x / 3)] = mod;\n\t\t}\n\t},\n\t\n\tsetupTypeInfo : function(test, maskPattern) {\n\t\n\t\tvar data = (this.errorCorrectLevel << 3) | maskPattern;\n\t\tvar bits = QRUtil.getBCHTypeInfo(data);\n        var mod;\n\t\n\t\t// vertical\t\t\n\t\tfor (var v = 0; v < 15; v++) {\n\t\n\t\t\tmod = (!test && ( (bits >> v) & 1) === 1);\n\t\n\t\t\tif (v < 6) {\n\t\t\t\tthis.modules[v][8] = mod;\n\t\t\t} else if (v < 8) {\n\t\t\t\tthis.modules[v + 1][8] = mod;\n\t\t\t} else {\n\t\t\t\tthis.modules[this.moduleCount - 15 + v][8] = mod;\n\t\t\t}\n\t\t}\n\t\n\t\t// horizontal\n\t\tfor (var h = 0; h < 15; h++) {\n\t\n\t\t\tmod = (!test && ( (bits >> h) & 1) === 1);\n\t\t\t\n\t\t\tif (h < 8) {\n\t\t\t\tthis.modules[8][this.moduleCount - h - 1] = mod;\n\t\t\t} else if (h < 9) {\n\t\t\t\tthis.modules[8][15 - h - 1 + 1] = mod;\n\t\t\t} else {\n\t\t\t\tthis.modules[8][15 - h - 1] = mod;\n\t\t\t}\n\t\t}\n\t\n\t\t// fixed module\n\t\tthis.modules[this.moduleCount - 8][8] = (!test);\n\t\n\t},\n\t\n\tmapData : function(data, maskPattern) {\n\t\t\n\t\tvar inc = -1;\n\t\tvar row = this.moduleCount - 1;\n\t\tvar bitIndex = 7;\n\t\tvar byteIndex = 0;\n\t\t\n\t\tfor (var col = this.moduleCount - 1; col > 0; col -= 2) {\n\t\n\t\t\tif (col === 6) col--;\n\t\n\t\t\twhile (true) {\n\t\n\t\t\t\tfor (var c = 0; c < 2; c++) {\n\t\t\t\t\t\n\t\t\t\t\tif (this.modules[row][col - c] === null) {\n\t\t\t\t\t\t\n\t\t\t\t\t\tvar dark = false;\n\t\n\t\t\t\t\t\tif (byteIndex < data.length) {\n\t\t\t\t\t\t\tdark = ( ( (data[byteIndex] >>> bitIndex) & 1) === 1);\n\t\t\t\t\t\t}\n\t\n\t\t\t\t\t\tvar mask = QRUtil.getMask(maskPattern, row, col - c);\n\t\n\t\t\t\t\t\tif (mask) {\n\t\t\t\t\t\t\tdark = !dark;\n\t\t\t\t\t\t}\n\t\t\t\t\t\t\n\t\t\t\t\t\tthis.modules[row][col - c] = dark;\n\t\t\t\t\t\tbitIndex--;\n\t\n\t\t\t\t\t\tif (bitIndex === -1) {\n\t\t\t\t\t\t\tbyteIndex++;\n\t\t\t\t\t\t\tbitIndex = 7;\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\t\t\t\t\t\n\t\t\t\trow += inc;\n\t\n\t\t\t\tif (row < 0 || this.moduleCount <= row) {\n\t\t\t\t\trow -= inc;\n\t\t\t\t\tinc = -inc;\n\t\t\t\t\tbreak;\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\t\n\t}\n\n};\n\nQRCode.PAD0 = 0xEC;\nQRCode.PAD1 = 0x11;\n\nQRCode.createData = function(typeNumber, errorCorrectLevel, dataList) {\n\t\n\tvar rsBlocks = QRRSBlock.getRSBlocks(typeNumber, errorCorrectLevel);\n\t\n\tvar buffer = new QRBitBuffer();\n\t\n\tfor (var i = 0; i < dataList.length; i++) {\n\t\tvar data = dataList[i];\n\t\tbuffer.put(data.mode, 4);\n\t\tbuffer.put(data.getLength(), QRUtil.getLengthInBits(data.mode, typeNumber) );\n\t\tdata.write(buffer);\n\t}\n\n\t// calc num max data.\n\tvar totalDataCount = 0;\n\tfor (var x = 0; x < rsBlocks.length; x++) {\n\t\ttotalDataCount += rsBlocks[x].dataCount;\n\t}\n\n\tif (buffer.getLengthInBits() > totalDataCount * 8) {\n\t\tthrow new Error("code length overflow. (" + \n            buffer.getLengthInBits() + \n            ">" +  \n            totalDataCount * 8 + \n            ")");\n\t}\n\n\t// end code\n\tif (buffer.getLengthInBits() + 4 <= totalDataCount * 8) {\n\t\tbuffer.put(0, 4);\n\t}\n\n\t// padding\n\twhile (buffer.getLengthInBits() % 8 !== 0) {\n\t\tbuffer.putBit(false);\n\t}\n\n\t// padding\n\twhile (true) {\n\t\t\n\t\tif (buffer.getLengthInBits() >= totalDataCount * 8) {\n\t\t\tbreak;\n\t\t}\n\t\tbuffer.put(QRCode.PAD0, 8);\n\t\t\n\t\tif (buffer.getLengthInBits() >= totalDataCount * 8) {\n\t\t\tbreak;\n\t\t}\n\t\tbuffer.put(QRCode.PAD1, 8);\n\t}\n\n\treturn QRCode.createBytes(buffer, rsBlocks);\n};\n\nQRCode.createBytes = function(buffer, rsBlocks) {\n\n\tvar offset = 0;\n\t\n\tvar maxDcCount = 0;\n\tvar maxEcCount = 0;\n\t\n\tvar dcdata = new Array(rsBlocks.length);\n\tvar ecdata = new Array(rsBlocks.length);\n\t\n\tfor (var r = 0; r < rsBlocks.length; r++) {\n\n\t\tvar dcCount = rsBlocks[r].dataCount;\n\t\tvar ecCount = rsBlocks[r].totalCount - dcCount;\n\n\t\tmaxDcCount = Math.max(maxDcCount, dcCount);\n\t\tmaxEcCount = Math.max(maxEcCount, ecCount);\n\t\t\n\t\tdcdata[r] = new Array(dcCount);\n\t\t\n\t\tfor (var i = 0; i < dcdata[r].length; i++) {\n\t\t\tdcdata[r][i] = 0xff & buffer.buffer[i + offset];\n\t\t}\n\t\toffset += dcCount;\n\t\t\n\t\tvar rsPoly = QRUtil.getErrorCorrectPolynomial(ecCount);\n\t\tvar rawPoly = new QRPolynomial(dcdata[r], rsPoly.getLength() - 1);\n\n\t\tvar modPoly = rawPoly.mod(rsPoly);\n\t\tecdata[r] = new Array(rsPoly.getLength() - 1);\n\t\tfor (var x = 0; x < ecdata[r].length; x++) {\n            var modIndex = x + modPoly.getLength() - ecdata[r].length;\n\t\t\tecdata[r][x] = (modIndex >= 0)? modPoly.get(modIndex) : 0;\n\t\t}\n\n\t}\n\t\n\tvar totalCodeCount = 0;\n\tfor (var y = 0; y < rsBlocks.length; y++) {\n\t\ttotalCodeCount += rsBlocks[y].totalCount;\n\t}\n\n\tvar data = new Array(totalCodeCount);\n\tvar index = 0;\n\n\tfor (var z = 0; z < maxDcCount; z++) {\n\t\tfor (var s = 0; s < rsBlocks.length; s++) {\n\t\t\tif (z < dcdata[s].length) {\n\t\t\t\tdata[index++] = dcdata[s][z];\n\t\t\t}\n\t\t}\n\t}\n\n\tfor (var xx = 0; xx < maxEcCount; xx++) {\n\t\tfor (var t = 0; t < rsBlocks.length; t++) {\n\t\t\tif (xx < ecdata[t].length) {\n\t\t\t\tdata[index++] = ecdata[t][xx];\n\t\t\t}\n\t\t}\n\t}\n\n\treturn data;\n\n};\n\nmodule.exports = QRCode;\n\n}};const QRCache={};function qrRequire(n){n=n.replace(/^\\.\\//,"").replace(/\\.js$/,"");if(!QRCache[n]){const m={exports:{}};QRCache[n]=m;QRModules[n](m,m.exports,qrRequire);}return QRCache[n].exports;}\n(() => {\n const data=window.__SUB_PAGE_DATA__;\n if(!data||!data.subUrl)return;\n let url;try{url=new URL(data.subUrl);if(![\'https:\',\'http:\'].includes(url.protocol))return;}catch{return;}\n const bytes=v=>{let n=Math.max(0,Number(v)||0),i=0;const u=[\'Б\',\'КБ\',\'МБ\',\'ГБ\',\'ТБ\'];while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(i?1:0)+\' \'+u[i];};\n const date=v=>Number(v)>0?new Date(Number(v)).toLocaleString(\'ru-RU\'):\'Нет данных\';\n const used=Number(data.usedByte)||((Number(data.downloadByte)||0)+(Number(data.uploadByte)||0)),limit=Number(data.totalByte)||0,expiry=(Number(data.expire)||0)*1000;\n const status=!data.enabled?\'Отключена\':expiry&&expiry<=Date.now()?\'Истекла\':limit&&used>=limit?\'Лимит исчерпан\':\'Доступна\';\n const configs=(Array.isArray(data.links)?data.links:[]).filter(x=>typeof x===\'string\').map((link,i)=>{let name=\'Подключение \'+(i+1),protocol=\'VPN\',detail=\'\';try{const u=new URL(link);if(u.protocol===\'vless:\'){protocol=\'VLESS\';detail=u.searchParams.get(\'security\')===\'reality\'?\'Reality\':\'TCP\';}else if(/^(hysteria2|hy2):$/.test(u.protocol)){protocol=\'Hysteria2\';detail=\'UDP\';}else protocol=u.protocol.slice(0,-1).toUpperCase();if(u.hash)name=decodeURIComponent(u.hash.slice(1));}catch{}return {link,name,protocol,detail};});\n const qrImage=value=>{\n  const QR=qrRequire(\'index\'),level=qrRequire(\'QRErrorCorrectLevel\');const qr=new QR(-1,level.M);\n  qr.addData(Array.from(new TextEncoder().encode(value),x=>String.fromCharCode(x)).join(\'\'));qr.make();\n  const n=qr.getModuleCount(),p=[];for(let r=0;r<n;r++)for(let c=0;c<n;c++)if(qr.isDark(r,c))p.push(\'M\'+(c+4)+\' \'+(r+4)+\'h1v1h-1z\');\n  return \'data:image/svg+xml;charset=utf-8,\'+encodeURIComponent(\'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 \'+(n+8)+\' \'+(n+8)+\'" shape-rendering="crispEdges"><rect width="100%" height="100%" fill="white"/><path d="\'+p.join(\'\')+\'" fill="black"/></svg>\');\n };\n const frame=document.createElement(\'iframe\');frame.title=\'Персональная подписка WPO\';frame.style.cssText=\'border:0;width:100%;display:block;min-height:100vh\';frame.setAttribute(\'allow\',\'clipboard-write\');\n frame.onload=()=>{\n  try{\n   const d=frame.contentDocument, q=s=>d.querySelector(s), all=s=>Array.from(d.querySelectorAll(s));\n   const set=(s,v)=>{const x=q(s);if(x)x.textContent=v;};\n   const make=(tag,cls,txt)=>{const el=d.createElement(tag);if(cls)el.className=cls;if(txt!==undefined)el.textContent=txt;return el;};\n   const add=(parent,...children)=>{parent.append(...children);return parent;};\n   const copy=async(btn,value)=>{const old=btn.textContent;try{await navigator.clipboard.writeText(value);btn.textContent=\'Скопировано\';setTimeout(()=>btn.textContent=old,1800);}catch{prompt(\'Скопируйте ссылку\',value);}};\n   d.title=(data.subTitle||\'WPO VPN\')+\' · подписка\';set(\'h1\',data.subTitle||\'WPO VPN\');\n   const statusEl=q(\'.status\');statusEl.className=\'status \'+(status===\'Доступна\'?\'ok\':\'off\');statusEl.replaceChildren(make(\'i\',\'dot\'),d.createTextNode(status));\n   const vals=[bytes(used),\'↓ \'+bytes(data.downloadByte),\'↑ \'+bytes(data.uploadByte),data.maxDevices?String(data.maxDevices):\'Нет данных\',expiry?date(expiry):\'Без срока\',limit?bytes(used)+\' / \'+bytes(limit):\'Без лимита\'];\n   all(\'.stat strong\').forEach((x,i)=>x.textContent=vals[i]);\n   const rows=all(\'.details .row strong\');[data.createdAt?date(Number(data.createdAt)*1000):\'Нет данных\',date(data.lastOnline),data.maxDevices?\'Лимит \'+data.maxDevices:\'Нет данных\',url.hostname].forEach((v,i)=>{if(rows[i])rows[i].textContent=v;});\n   set(\'.sub-value code\',url.href);q(\'.app-actions a\').href=\'happ://add/\'+url.href;q(\'.app-actions a:last-child\').href=\'https://happ.su/\';\n   const qr=make(\'img\');qr.alt=\'QR-код подписки\';qr.src=qrImage(url.href);q(\'.qr-empty\').replaceWith(qr);\n   const connections=q(\'.connections\'),cards=q(\'.config-list\');connections.replaceChildren();cards.replaceChildren();\n   for(const c of configs){\n    const card=make(\'div\',\'connection\');add(card,make(\'div\',\'protocol\',c.protocol+(c.detail?\' \'+c.detail:\'\')),make(\'strong\',\'\',c.name),make(\'span\',\'\',c.detail?\'Прямое подключение · \'+c.detail:\'Подключение\'));\n    connections.append(card);\n    const row=make(\'div\',\'config-row\'),main=make(\'div\',\'config-main\'),tags=make(\'div\'),actions=make(\'div\',\'config-actions\');\n    tags.append(make(\'b\',\'\',c.protocol));if(c.detail)tags.append(make(\'b\',\'\',c.detail));\n    add(main,tags,make(\'strong\',\'\',c.name));const cp=make(\'button\',\'mini\',\'Копировать\'),qrBtn=make(\'button\',\'mini\',\'QR\');\n    cp.onclick=()=>copy(cp,c.link);qrBtn.onclick=()=>{try{q(\'#config-qr-image\').src=qrImage(c.link);set(\'#config-qr-title\',c.name);q(\'#config-qr-modal\').hidden=false;}catch{alert(\'Не удалось создать QR-код. Скопируйте конфигурацию.\');}};\n    add(actions,cp,qrBtn);add(row,main,actions);cards.append(row);\n   }\n   if(!configs.length){connections.append(make(\'div\',\'empty\',\'В подписке пока нет доступных подключений.\'));cards.append(make(\'div\',\'empty\',\'В подписке пока нет доступных конфигов.\'));}\n   all(\'[data-copy-sub]\').forEach(x=>x.onclick=()=>copy(x,url.href));\n   const activate=name=>{all(\'[data-tab]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.tab===name));all(\'[data-panel]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.panel===name));};\n   all(\'[data-tab]\').forEach(x=>x.onclick=()=>activate(x.dataset.tab));all(\'[data-open-tab]\').forEach(x=>x.onclick=()=>activate(x.dataset.openTab));\n   q(\'[onclick="location.reload()"]\').onclick=()=>location.reload();\n   const modal=q(\'#config-qr-modal\');q(\'.modal-close\').onclick=()=>{modal.hidden=true;};modal.onclick=e=>{if(e.target===modal)modal.hidden=true;};d.addEventListener(\'keydown\',e=>{if(e.key===\'Escape\')modal.hidden=true;});\n   const ua=navigator.userAgent.toLowerCase();if(/iphone|ipad|ipod/.test(ua))set(\'#app-title\',\'Happ для iPhone и iPad\');else if(/android/.test(ua))set(\'#app-title\',\'Happ для Android\');else if(/windows/.test(ua))set(\'#app-title\',\'Happ Desktop для Windows\');else if(/macintosh|mac os/.test(ua))set(\'#app-title\',\'Happ для macOS\');\n   for(const [label,value] of [[\'JSON\',data.subJsonUrl],[\'Clash / Mihomo\',data.subClashUrl]]){if(!value)continue;try{const u=new URL(value);if(![\'https:\',\'http:\'].includes(u.protocol))continue;const btn=make(\'button\',\'mini\',\'Копировать \'+label);btn.onclick=()=>copy(btn,u.href);q(\'.app-recommend\').after(btn);}catch{}}\n   try{const u=new URL(data.subSupportUrl);if([\'https:\',\'http:\',\'tg:\'].includes(u.protocol)){const a=make(\'a\',\'button secondary button-link\',\'Техническая поддержка\');a.href=u.href;a.target=\'_blank\';a.rel=\'noopener noreferrer\';q(\'.notice\').append(a);}}catch{}\n   if(data.announce){const note=make(\'div\',\'notice\',data.announce);q(\'.hero\').after(note);}\n   const app=document.getElementById(\'app\');if(app)app.hidden=true;document.body.style.margin=\'0\';document.body.style.background=\'#090d13\';\n   frame.style.visibility=\'visible\';\n   const resize=()=>{const h=Math.max(window.innerHeight,Math.ceil(q(\'.wrap\').getBoundingClientRect().height));if(frame.style.height!==h+\'px\')frame.style.height=h+\'px\';};new ResizeObserver(resize).observe(q(\'.wrap\'));resize();\n  }catch(error){frame.remove();console.error(\'WPO subscription fallback\',error);}\n };\n frame.style.visibility=\'hidden\';frame.srcdoc=CLASSIC_HTML;document.body.append(frame);\n})();\n')
    classic=(target/"wpo-sub-classic.js").read_text()
    prefix=classic.split("(() => {\n const data=window.__SUB_PAGE_DATA__",1)[0]
    write(target/"wpo-sub-crystal.js",prefix+"(() => {\n const data=window.__SUB_PAGE_DATA__;\n if(!data||!data.subUrl)return;\n let url;try{url=new URL(data.subUrl);if(!['https:','http:'].includes(url.protocol))return;}catch{return;}\n const num=v=>Math.max(0,Number(v)||0);\n const bytes=v=>{let n=num(v),i=0;const units=['Б','КБ','МБ','ГБ','ТБ'];while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(i?1:0)+' '+units[i];};\n const date=v=>Number(v)>0?new Date(Number(v)).toLocaleString('ru-RU'):'Нет данных';\n const down=num(data.downloadByte),up=num(data.uploadByte),used=num(data.usedByte)||down+up,limit=num(data.totalByte),expiry=num(data.expire)*1000;\n const status=!data.enabled?'Отключена':expiry&&expiry<=Date.now()?'Истекла':limit&&used>=limit?'Лимит исчерпан':'Подписка активна';\n const qrImage=value=>{const QR=qrRequire('index'),level=qrRequire('QRErrorCorrectLevel'),qr=new QR(-1,level.M);qr.addData(Array.from(new TextEncoder().encode(value),x=>String.fromCharCode(x)).join(''));qr.make();const n=qr.getModuleCount(),p=[];for(let r=0;r<n;r++)for(let c=0;c<n;c++)if(qr.isDark(r,c))p.push('M'+(c+4)+' '+(r+4)+'h1v1h-1z');return 'data:image/svg+xml;charset=utf-8,'+encodeURIComponent('<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 '+(n+8)+' '+(n+8)+'\" shape-rendering=\"crispEdges\"><rect width=\"100%\" height=\"100%\" fill=\"white\"/><path d=\"'+p.join('')+'\" fill=\"black\"/></svg>');};\n const frame=document.createElement('iframe');frame.title='Персональная подписка WPO';frame.style.cssText='border:0;width:100%;display:block;min-height:100vh;visibility:hidden';frame.setAttribute('allow','clipboard-write');\n frame.onload=()=>{try{\n const d=frame.contentDocument,q=id=>d.getElementById(id),set=(id,v)=>{q(id).textContent=v;};\n set('title',data.subTitle||'WPO VPN');\n set('used',bytes(used));set('expiry',expiry?date(expiry):'Без срока');set('limit',limit?bytes(limit):'Без лимита');set('devices','Нет данных');set('activity',date(data.lastOnline));\n const summary=data.deviceSummary;\n if(summary&&Array.isArray(summary.devices)){\n   const count=num(summary.registered),cap=num(summary.limit);\n   set('devices',cap?count+' / '+cap:count+' · Без лимита');\n   set('device-count',cap?count+' / '+cap:String(count));\n   q('device-section').hidden=false;\n   q('device-progress').hidden=!cap;\n   q('device-fill').style.width=(cap?Math.min(100,count/cap*100):0)+'%';\n   for(const item of summary.devices){\n     const row=d.createElement('div');row.className='device-row';\n     const os=String(item.os||'').trim(),model=String(item.model||'').trim();\n     const glyph=d.createElement('span');glyph.className='device-icon';glyph.setAttribute('aria-hidden','true');\n     const mobile=/android|ios|iphone|ipad/i.test(os+' '+model);\n     glyph.innerHTML=mobile?'<svg viewBox=\"0 0 24 24\"><rect x=\"7\" y=\"2\" width=\"10\" height=\"20\" rx=\"2\"/><path d=\"M10 18h4\"/></svg>':'<svg viewBox=\"0 0 24 24\"><rect x=\"3\" y=\"4\" width=\"18\" height=\"13\" rx=\"2\"/><path d=\"M8 21h8m-4-4v4\"/></svg>';\n     const label=d.createElement('div');label.className='device-label';\n     const name=d.createElement('b');name.textContent=model||os||'Неизвестное устройство';label.append(name);\n     if(os&&os!==model){const detail=d.createElement('div');detail.className='muted';detail.textContent=os;label.append(detail);}\n     row.append(glyph,label);q('device-list').append(row);\n   }\n   set('device-note',count===0?'Устройства появятся после обновления подписки в приложении.':cap?(count>=cap?'Лимит устройств достигнут':'Доступно ещё: '+(cap-count)):'Количество устройств не ограничено');\n   if(count>summary.devices.length)set('device-note',q('device-note').textContent+' · Показано '+summary.devices.length+' из '+count);\n }\n const ratio=down+up?100*down/(down+up):0,other=down+up?100-ratio:0;\n q('down-arc').setAttribute('stroke-dasharray',ratio+' 100');q('up-arc').setAttribute('stroke-dasharray',other+' 100');q('up-arc').setAttribute('stroke-dashoffset',-ratio);\n for(let i=0;i<31;i++){const a=Math.PI+i*Math.PI/30,r=i%5===0?78:82,el=d.createElementNS('http://www.w3.org/2000/svg','line');for(const [k,v] of Object.entries({x1:125+r*Math.cos(a),y1:124+r*Math.sin(a),x2:125+88*Math.cos(a),y2:124+88*Math.sin(a),stroke:i%5===0?'#b4cbe9':'#526b90','stroke-width':i%5===0?1.5:1}))el.setAttribute(k,v);q('ticks').append(el);}\n const icons={copy:'<rect x=\"8\" y=\"8\" width=\"12\" height=\"12\" rx=\"2\"/><path d=\"M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3\"/>',qr:'<rect x=\"3\" y=\"3\" width=\"6\" height=\"6\" rx=\"1\"/><rect x=\"15\" y=\"3\" width=\"6\" height=\"6\" rx=\"1\"/><rect x=\"3\" y=\"15\" width=\"6\" height=\"6\" rx=\"1\"/><path d=\"M15 15h3v3h3v3h-6zM12 3v3m0 6h3m-3 6v3\"/>',open:'<path d=\"M13 3h8v8m0-8L10 14M10 3H4v17h17v-6\"/>',download:'<path d=\"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5\"/>'};\n for(const [id,path] of Object.entries(icons)){const el=d.createElement('span');el.setAttribute('aria-hidden','true');el.innerHTML='<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\">'+path+'</svg>';el.style.display='flex';q(id).prepend(el);}\n const copyButton=q('copy'),originalCopy=copyButton.innerHTML;\n let copyTimer;\n copyButton.onclick=async()=>{try{\n   await navigator.clipboard.writeText(url.href);\n   clearTimeout(copyTimer);copyButton.classList.add('copied');\n   copyButton.innerHTML='<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m5 12 4 4L19 6\"/></svg><span>Ссылка скопирована</span>';\n   copyTimer=setTimeout(()=>{copyButton.innerHTML=originalCopy;copyButton.classList.remove('copied');},2400);\n }catch{prompt('Скопируйте ссылку',url.href);}};\n q('open').href='happ://add/'+url.href;\n q('qr').onclick=()=>{const show=q('qrbox').hidden;try{if(show&&!q('qrimg').getAttribute('src'))q('qrimg').src=qrImage(url.href);q('qrbox').hidden=!show;q('qr').setAttribute('aria-expanded',String(show));}catch{q('qr').title='Не удалось создать QR-код. Скопируйте ссылку.';q('qr').textContent='Ошибка QR-кода';}};\n if(data.announce){set('announce',data.announce);q('announce').hidden=false;}\n document.title=(data.subTitle||'WPO VPN')+' · подписка';d.title=document.title;\n const resize=()=>{frame.style.height=Math.max(window.innerHeight,Math.ceil(d.querySelector('.wrap').getBoundingClientRect().height))+'px';};\n if(typeof ResizeObserver==='function')new ResizeObserver(resize).observe(d.querySelector('.wrap'));resize();\n const app=document.getElementById('app');if(app)app.hidden=true;document.body.style.margin='0';document.body.style.background='#090e19';frame.style.visibility='visible';\n }catch(error){frame.remove();console.error('WPO subscription fallback',error);}};\n frame.srcdoc=\"<!doctype html><html lang=\\\"ru\\\"><head><meta charset=\\\"utf-8\\\"><meta name=\\\"viewport\\\" content=\\\"width=device-width, initial-scale=1\\\"><meta name=\\\"referrer\\\" content=\\\"no-referrer\\\"><style>\\n*{box-sizing:border-box}body{margin:0;color:#f1f5ff;background:radial-gradient(ellipse at 12% 0%,#1b3456,transparent 58%),#090e19;font:14px/1.5 system-ui,sans-serif;min-height:100vh}.wrap{max-width:980px;margin:auto;padding:36px 24px}header,.footer{display:flex;align-items:center;justify-content:space-between;gap:12px}.brand{display:flex;align-items:center;gap:10px;font-size:19px;font-weight:800;letter-spacing:1.3px}.logo{width:42px;height:42px;border:1px solid #6c96ce;border-radius:10px;display:grid;place-items:center;color:#9ac8ff;background:#17283f;font-size:27px}.micro{font-size:9px;letter-spacing:2px;color:#92a6c1}.status{color:#71dcb0;font-size:12px;display:flex;align-items:center;gap:7px}.status:before{content:'';width:8px;height:8px;background:currentColor;border-radius:50%;box-shadow:0 0 9px currentColor}.status.off{color:#ff9999}.eyebrow{font-size:11px;letter-spacing:1.5px;font-weight:700;color:#a6bfdf}h1{font-size:36px;letter-spacing:-1px;margin:6px 0 22px;overflow-wrap:anywhere}h2{font-size:17px;margin:0 0 15px}.intro{margin-top:0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}.frame{background:linear-gradient(150deg,#17263b,#101a2a);border:1px solid #405676;border-radius:15px;padding:22px;min-width:0;box-shadow:inset 0 1px 0 #a9cbff17,0 6px 20px #00000014}.traffic{display:flex;flex-direction:column;justify-content:space-between}.gauge{width:100%;max-width:320px;margin:16px auto 0}.gauge svg{width:100%;display:block}.kv{display:flex;justify-content:space-between;align-items:center;gap:12px;border-bottom:1px solid #293a50;padding:13px 0;font-size:13px}.kv:last-child{border:0}.kv strong{text-align:right;overflow-wrap:anywhere}.muted{color:#92a6c1;font-size:12px}.section{margin-top:14px}.happ{display:flex;align-items:center;gap:12px}.hicon{width:46px;height:46px;flex-shrink:0;border:1px solid #7295c6;background:linear-gradient(140deg,#385e98,#1a2e4e);border-radius:12px;display:grid;place-items:center;color:#e0edff;font-size:25px;font-weight:800}.happ b{font-size:17px}.buttons{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:18px}.btn{display:flex;align-items:center;justify-content:center;gap:8px;min-height:46px;padding:12px 9px;border-radius:11px;border:1px solid;font:700 14px/1.3 system-ui,sans-serif;cursor:pointer;text-decoration:none;text-align:center;transition:filter .15s,transform .15s}.btn:hover{filter:brightness(1.15);transform:translateY(-1px)}.btn:focus-visible,a:focus-visible{outline:2px solid #b9d9ff;outline-offset:3px}.btn svg{width:18px;height:18px;flex-shrink:0}.copy{background:linear-gradient(125deg,#2c517c,#20354f);border-color:#527fac;color:#d5e9ff}.qrbtn{background:linear-gradient(125deg,#44375f,#2d2949);border-color:#79649e;color:#e3d8ff}.open{background:linear-gradient(125deg,#438cf1,#3d62d8);border-color:#75a7ff;color:#fff}.download{background:linear-gradient(125deg,#245a57,#193b3c);border-color:#4c9086;color:#c5f8e9}.qrbox{border:1px dashed #46618a;background:#132238;border-radius:11px;text-align:center;padding:18px;margin-top:14px}.qrbox img{display:block;width:min(240px,100%);height:auto;margin:12px auto;border-radius:5px}.footer{border-top:1px solid #2c3c53;padding-top:16px;margin-top:22px;font-size:11px;color:#91a5bf;flex-wrap:wrap}.footer a,.footer button{color:#9bbdf0;background:none;border:0;font:inherit;cursor:pointer;text-decoration:none}.notice{white-space:pre-wrap;overflow-wrap:anywhere}.feedback{color:#b4d7ff;font-size:12px;margin-top:10px}.feedback:empty{display:none}[hidden]{display:none!important}@media(max-width:600px){.wrap{padding:20px 14px}.grid{grid-template-columns:1fr}.frame{padding:17px}h1{font-size:30px}.btn{font-size:12px}.status{font-size:11px}.gauge{max-width:260px}}@media(prefers-reduced-motion:reduce){.btn{transition:none}.btn:hover{transform:none}}\\n.copy.copied{background:linear-gradient(125deg,#245a48,#1c4037);border-color:#4b9b77;color:#b9f4d5}.device-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}.device-head h2{margin:0}.device-head strong{color:#a7cbff}.device-progress{height:5px;border-radius:8px;overflow:hidden;background:#293d58;margin-bottom:14px}.device-progress div{height:100%;background:#629af4;border-radius:8px}.device-list{display:grid;grid-template-columns:minmax(0,1fr);gap:9px}.device-row{display:flex;align-items:center;gap:10px;background:#18263d;border:1px solid #293d58;border-radius:9px;padding:10px;min-width:0}.device-icon{display:grid;place-items:center;width:34px;height:34px;flex-shrink:0;border-radius:7px;background:#233955;color:#91bdfb}.device-icon svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}.device-label{min-width:0;overflow-wrap:anywhere}.device-note{margin-top:12px;text-align:center}@media(max-width:600px){.device-list{grid-template-columns:1fr}}</style></head><body><main class=\\\"wrap\\\"><div class=\\\"intro\\\"><h1 id=\\\"title\\\"></h1></div><div class=\\\"grid\\\"><section class=\\\"frame traffic\\\"><div class=\\\"eyebrow\\\">СТАТИСТИКА ТРАФИКА</div><div class=\\\"gauge\\\"><svg viewBox=\\\"0 0 250 155\\\" role=\\\"img\\\" aria-labelledby=\\\"traffic-title\\\"><title id=\\\"traffic-title\\\">Общий трафик</title><defs><linearGradient id=\\\"crystal\\\"><stop stop-color=\\\"#4b7edf\\\"/><stop offset=\\\"1\\\" stop-color=\\\"#c0d8ff\\\"/></linearGradient></defs><path d=\\\"M20 124 A105 105 0 0 1 230 124\\\" stroke=\\\"#293d58\\\" stroke-width=\\\"14\\\" fill=\\\"none\\\"/><path id=\\\"down-arc\\\" d=\\\"M20 124 A105 105 0 0 1 230 124\\\" pathLength=\\\"100\\\" stroke=\\\"url(#crystal)\\\" stroke-width=\\\"14\\\" fill=\\\"none\\\"/><path id=\\\"up-arc\\\" d=\\\"M20 124 A105 105 0 0 1 230 124\\\" pathLength=\\\"100\\\" stroke=\\\"#8bdcdd\\\" stroke-width=\\\"14\\\" fill=\\\"none\\\"/><g id=\\\"ticks\\\"></g><text id=\\\"used\\\" x=\\\"125\\\" y=\\\"101\\\" text-anchor=\\\"middle\\\" fill=\\\"#ffffff\\\" font-size=\\\"32\\\" font-weight=\\\"700\\\"></text><text x=\\\"125\\\" y=\\\"123\\\" text-anchor=\\\"middle\\\" fill=\\\"#99adc8\\\" font-size=\\\"10\\\">ОБЩИЙ ТРАФИК</text></svg></div></section><section class=\\\"frame\\\"><h2>Информация о подписке</h2><div class=\\\"kv\\\"><span class=\\\"muted\\\">Срок действия</span><strong id=\\\"expiry\\\"></strong></div><div class=\\\"kv\\\"><span class=\\\"muted\\\">Лимит трафика</span><strong id=\\\"limit\\\"></strong></div><div class=\\\"kv\\\"><span class=\\\"muted\\\">Устройства</span><strong id=\\\"devices\\\"></strong></div><div class=\\\"kv\\\"><span class=\\\"muted\\\">Последняя активность</span><strong id=\\\"activity\\\"></strong></div></section></div><section class=\\\"frame section\\\" id=\\\"device-section\\\" hidden><div class=\\\"device-head\\\"><h2>Мои устройства</h2><strong id=\\\"device-count\\\"></strong></div><div class=\\\"device-progress\\\" id=\\\"device-progress\\\" hidden><div id=\\\"device-fill\\\"></div></div><div id=\\\"device-list\\\" class=\\\"device-list\\\"></div><div id=\\\"device-note\\\" class=\\\"muted device-note\\\"></div></section><section class=\\\"frame section\\\"><h2>Подключение</h2><div class=\\\"happ\\\"><div class=\\\"hicon\\\">H</div><div><b>Happ</b><div class=\\\"muted\\\">Подключение по персональной подписке</div></div></div><div class=\\\"buttons\\\"><button type=\\\"button\\\" class=\\\"btn copy\\\" id=\\\"copy\\\">Копировать ссылку</button><button type=\\\"button\\\" class=\\\"btn qrbtn\\\" id=\\\"qr\\\" aria-expanded=\\\"false\\\">QR-код</button><a class=\\\"btn open\\\" id=\\\"open\\\">Открыть в Happ</a><a class=\\\"btn download\\\" href=\\\"https://happ.su/\\\" target=\\\"_blank\\\" rel=\\\"noopener noreferrer\\\" id=\\\"download\\\">Скачать приложение</a></div><div class=\\\"qrbox\\\" id=\\\"qrbox\\\" hidden><b>QR-код подписки</b><img id=\\\"qrimg\\\" alt=\\\"QR-код персональной подписки\\\"><div class=\\\"muted\\\">Отсканируйте камерой телефона</div></div></section><section class=\\\"frame section notice\\\" id=\\\"announce\\\" hidden></section></main></body></html>\";document.body.append(frame);\n})();\n")
    # Retain the attributed legacy templates on disk, but never activate them.
    # A cached pre-Sapphire HTML page may still request this URL.
    write(target/"wpo-sub.js", "/* Sapphire is rendered by the embedded application. */\n")
    write_public_subscription_page(domain)

# Original static templates: no external assets, scripts, forms or network calls.
# This origin also serves private subscription links.
PUBLIC_SUBSCRIPTION_TEMPLATES = (
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="Small ideas for getting outside, noticing the details and enjoying the changing seasons."><title>Fieldnotes — Everyday outdoors</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f4f2e8;color:#254536;font:16px/1.65 system-ui,sans-serif}.wrap{max-width:1080px;margin:auto;padding:0 24px}header{border-bottom:1px solid #25453630}nav{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;padding:24px 0}nav a{color:inherit;text-decoration:none}.brand{font:700 29px Georgia,serif}.hero{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;padding-top:58px;padding-bottom:58px}.hero svg{display:block;width:100%;border-radius:48% 48% 6px 6px}.eyebrow{font-size:12px;letter-spacing:.17em;text-transform:uppercase;font-weight:700}h1,h2,h3{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(38px,6vw,67px);margin:14px 0 20px;font-weight:400}h2{font-size:30px;margin:0 0 24px}.notes{padding-top:32px;padding-bottom:60px;border-top:1px solid #25453630}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}article{padding:24px;background:#e1e9d8;border-radius:8px}article h3{margin:0 0 12px;font-size:23px}article p{margin:0}footer{border-top:1px solid #25453630;padding:25px 0;font-size:14px}@media(max-width:720px){.hero,.grid{grid-template-columns:1fr}.hero{padding-top:35px;padding-bottom:35px}}</style></head>
<body><header><nav class="wrap"><a class="brand" href="#home">Fieldnotes</a><a href="#notes">Read the notes</a></nav></header><main id="home"><section class="wrap hero"><div><div class="eyebrow">Everyday outdoors</div><h1>A little closer to nature.</h1><p>Small ideas for getting outside, noticing the details and enjoying the changing seasons.</p></div><svg viewBox="0 0 480 240" role="img" aria-label="Illustrated hills and sun"><rect width="480" height="240" fill="#e1e9d8"/><circle cx="340" cy="73" r="36" fill="#e1ae68"/><path d="M0 158Q110 58 245 151T480 120V240H0Z" fill="#91aa86"/><path d="M0 193Q123 110 250 190T480 163V240H0Z" fill="#426752"/></svg></section><section id="notes" class="wrap notes"><h2>Recent notes</h2><div class="grid"><article><h3>Take the scenic route</h3><p>Explore a familiar neighbourhood by a different public path. Notice a tree, a building detail or the sounds around you.</p></article><article><h3>Keep a nature journal</h3><p>Write the date, weather and one observation. Return to the same spot over time to notice how the seasons change.</p></article><article><h3>Make space for quiet</h3><p>Find a comfortable outdoor spot and give yourself a few unhurried minutes. Leave it as you found it.</p></article></div></section></main><footer><div class="wrap">Fieldnotes · Everyday outdoors</div></footer></body></html>
""",
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="An independent collection of ideas for comfortable, practical and welcoming spaces."><title>Form & Space — Thoughtful everyday design</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f7f4ef;color:#3b342d;font:16px/1.65 system-ui,sans-serif}.wrap{max-width:1080px;margin:auto;padding:0 24px}header{border-bottom:1px solid #3b342d30}nav{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;padding:24px 0}nav a{color:inherit;text-decoration:none}.brand{font:700 29px Georgia,serif}.hero{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;padding-top:58px;padding-bottom:58px}.hero svg{display:block;width:100%;border-radius:10px}.eyebrow{font-size:12px;letter-spacing:.17em;text-transform:uppercase;font-weight:700}h1,h2,h3{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(38px,6vw,67px);margin:14px 0 20px;font-weight:400}h2{font-size:30px;margin:0 0 24px}.notes{padding-top:32px;padding-bottom:60px;border-top:1px solid #3b342d30}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}article{padding:24px;background:#e9d6c1;border-radius:8px}article h3{margin:0 0 12px;font-size:23px}article p{margin:0}footer{border-top:1px solid #3b342d30;padding:25px 0;font-size:14px}@media(max-width:720px){.hero,.grid{grid-template-columns:1fr}.hero{padding-top:35px;padding-bottom:35px}}</style></head>
<body><header><nav class="wrap"><a class="brand" href="#home">Form & Space</a><a href="#notes">Read the notes</a></nav></header><main id="home"><section class="wrap hero"><div><div class="eyebrow">Thoughtful everyday design</div><h1>Room for the things that matter.</h1><p>An independent collection of ideas for comfortable, practical and welcoming spaces.</p></div><svg viewBox="0 0 480 240" role="img" aria-label="Geometric shapes and an arch"><rect width="480" height="240" fill="#e9d6c1"/><path d="M135 240V112a76 76 0 0 1 152 0v128" fill="#ae8366"/><circle cx="345" cy="101" r="53" fill="#d2a580"/><rect x="38" y="170" width="103" height="70" fill="#645343"/></svg></section><section id="notes" class="wrap notes"><h2>Recent notes</h2><div class="grid"><article><h3>Start with light</h3><p>Observe how daylight moves through the room before arranging furniture. Keep frequently used surfaces easy to reach.</p></article><article><h3>Choose useful materials</h3><p>Consider how a material feels, ages and can be maintained. Simple finishes often work well in everyday spaces.</p></article><article><h3>Make a little room</h3><p>Clear one shelf or table. Leave space for a few objects you use or enjoy rather than filling every surface.</p></article></div></section></main><footer><div class="wrap">Form & Space · Thoughtful everyday design</div></footer></body></html>
""",
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="A small collection of approachable kitchen habits and seasonal ideas for home cooking."><title>Slow Kitchen — Notes from the kitchen</title>
<style>*{box-sizing:border-box}body{margin:0;background:#fff8ed;color:#663c2d;font:16px/1.65 system-ui,sans-serif}.wrap{max-width:1080px;margin:auto;padding:0 24px}header{border-bottom:1px solid #663c2d30}nav{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;padding:24px 0}nav a{color:inherit;text-decoration:none}.brand{font:700 29px Georgia,serif}.hero{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;padding-top:58px;padding-bottom:58px}.hero svg{display:block;width:100%;border-radius:50%}.eyebrow{font-size:12px;letter-spacing:.17em;text-transform:uppercase;font-weight:700}h1,h2,h3{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(38px,6vw,67px);margin:14px 0 20px;font-weight:400}h2{font-size:30px;margin:0 0 24px}.notes{padding-top:32px;padding-bottom:60px;border-top:1px solid #663c2d30}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}article{padding:24px;background:#f0d7b1;border-radius:8px}article h3{margin:0 0 12px;font-size:23px}article p{margin:0}footer{border-top:1px solid #663c2d30;padding:25px 0;font-size:14px}@media(max-width:720px){.hero,.grid{grid-template-columns:1fr}.hero{padding-top:35px;padding-bottom:35px}}</style></head>
<body><header><nav class="wrap"><a class="brand" href="#home">Slow Kitchen</a><a href="#notes">Read the notes</a></nav></header><main id="home"><section class="wrap hero"><div><div class="eyebrow">Notes from the kitchen</div><h1>Good food, simple moments.</h1><p>A small collection of approachable kitchen habits and seasonal ideas for home cooking.</p></div><svg viewBox="0 0 480 240" role="img" aria-label="A bowl and leaves"><rect width="480" height="240" fill="#f0d7b1"/><circle cx="240" cy="123" r="86" fill="#fff8ed"/><circle cx="240" cy="123" r="62" fill="#c6a568"/><g fill="#728652"><ellipse cx="215" cy="101" rx="18" ry="36" transform="rotate(-45 215 101)"/><ellipse cx="264" cy="131" rx="18" ry="36" transform="rotate(45 264 131)"/></g></svg></section><section id="notes" class="wrap notes"><h2>Recent notes</h2><div class="grid"><article><h3>Build a pantry</h3><p>Keep a few versatile staples such as rice, beans, oil and dried herbs. Plan meals around what is already available.</p></article><article><h3>Make a seasonal plate</h3><p>Choose vegetables in season, add a grain or protein and finish with a simple dressing. Adjust seasoning to taste.</p></article><article><h3>Waste a little less</h3><p>Plan portions, label leftovers with the date and refrigerate promptly. Use ingredients safely before they spoil.</p></article></div></section></main><footer><div class="wrap">Slow Kitchen · Notes from the kitchen</div></footer></body></html>
""",
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="A quiet corner for readers, notebook keepers and anyone who enjoys putting thoughts into words."><title>Paper Trails — Reading and writing</title>
<style>*{box-sizing:border-box}body{margin:0;background:#eff1f6;color:#283b57;font:16px/1.65 system-ui,sans-serif}.wrap{max-width:1080px;margin:auto;padding:0 24px}header{border-bottom:1px solid #283b5730}nav{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap;padding:24px 0}nav a{color:inherit;text-decoration:none}.brand{font:700 29px Georgia,serif}.hero{display:grid;grid-template-columns:1fr;gap:36px;align-items:center;padding-top:58px;padding-bottom:58px}.hero svg{display:block;width:100%;border-radius:10px}.eyebrow{font-size:12px;letter-spacing:.17em;text-transform:uppercase;font-weight:700}h1,h2,h3{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(38px,6vw,67px);margin:14px 0 20px;font-weight:400}h2{font-size:30px;margin:0 0 24px}.notes{padding-top:32px;padding-bottom:60px;border-top:1px solid #283b5730}.grid{display:grid;grid-template-columns:1fr;max-width:760px;gap:18px}article{padding:24px;background:#d9e0ed;border-radius:8px}article h3{margin:0 0 12px;font-size:23px}article p{margin:0}footer{border-top:1px solid #283b5730;padding:25px 0;font-size:14px}@media(max-width:720px){.hero,.grid{grid-template-columns:1fr}.hero{padding-top:35px;padding-bottom:35px}}</style></head>
<body><header><nav class="wrap"><a class="brand" href="#home">Paper Trails</a><a href="#notes">Read the notes</a></nav></header><main id="home"><section class="wrap hero"><div><div class="eyebrow">Reading and writing</div><h1>A page at a time.</h1><p>A quiet corner for readers, notebook keepers and anyone who enjoys putting thoughts into words.</p></div><svg viewBox="0 0 480 240" role="img" aria-label="An open notebook"><rect width="480" height="240" fill="#d9e0ed"/><path d="M90 45Q170 30 240 65Q310 30 390 45V198Q310 183 240 215Q170 183 90 198Z" fill="#fff"/><path d="M240 65V215" stroke="#99a9bf" stroke-width="3"/><g stroke="#c0cada" stroke-width="3"><path d="M115 80L214 94M115 102L214 116M115 124L214 138M266 94L365 80M266 116L365 102M266 138L365 124"/></g></svg></section><section id="notes" class="wrap notes"><h2>Recent notes</h2><div class="grid"><article><h3>Read for pleasure</h3><p>Pick a book that interests you. A few pages at a time are enough to build a comfortable reading habit.</p></article><article><h3>Keep a commonplace book</h3><p>Record a short observation, a question or an idea in your own words. Revisit your notes when you need inspiration.</p></article><article><h3>Write without rushing</h3><p>Set aside a few minutes to describe a moment from the day. Focus on the details rather than on making it perfect.</p></article></div></section></main><footer><div class="wrap">Paper Trails · Reading and writing</div></footer></body></html>
""",
)

def write_public_subscription_page(domain, *, replace=False):
    """Select an English public site, preserving it on normal updates."""
    target = ROOT/"sites"/sites.domain_name(domain)
    target.mkdir(parents=True, exist_ok=True)
    index = target/"index.html"
    if index.is_symlink():
        raise ValueError("Недопустимая ссылка на публичный сайт")
    previous = index.read_text(encoding="utf-8", errors="replace") if index.is_file() else None
    if previous and not replace:
        return
    choices = [page for page in PUBLIC_SUBSCRIPTION_TEMPLATES if page != previous]
    page = secrets.choice(choices or PUBLIC_SUBSCRIPTION_TEMPLATES)
    fd, temp = tempfile.mkstemp(prefix=".public-site-", dir=target)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            os.fchmod(out.fileno(), 0o644)
            out.write(page)
        os.replace(temp, index)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def refresh_public_subscription_site():
    state_path = ROOT/"state.json"
    if not state_path.is_file():
        raise RuntimeError("WPO не установлена")
    state = json.loads(state_path.read_text())
    if not state.get("panel") or not state.get("sub"):
        raise RuntimeError("Домен подписок настроен только на сервере панели")
    domain = sites.domain_name(state["sub"])
    write_public_subscription_page(domain, replace=True)
    expected = (ROOT/"sites"/domain/"index.html").read_bytes()
    with urllib.request.urlopen("https://"+domain+"/", timeout=15) as response:
        if response.read(len(expected)+1) != expected:
            raise RuntimeError("Файл записан, но HTTPS возвращает другую страницу: "+domain)
    print("Публичная страница подписок обновлена: https://"+domain+"/", flush=True)


def verify_panel_assets(state):
    try:
        time.sleep(1)
        with urllib.request.urlopen("https://"+state["panel"]+"/",timeout=8) as response:
            html=response.read(2_000_000)
        with urllib.request.urlopen("https://"+state["panel"]+"/wpo-panel.js?v=23",timeout=8) as response:
            js=response.read(100_000)
        with urllib.request.urlopen("https://"+state["panel"]+"/wpo-icon.png?v=18",timeout=8) as response:
            icon=response.read(100_000)
        with urllib.request.urlopen("https://"+state["panel"]+"/wpo-favicon-v15.ico",timeout=8) as response:
            favicon=response.read(100_000)
        if favicon!=(ROOT/"sites"/state["sub"]/"favicon.ico").read_bytes() or b'href="/favicons/wpo-32x32.png?v=18"' not in html: raise RuntimeError("Favicon не доставлен браузеру")
        for size in (16,32,180,192,512):
            name=f"favicons/wpo-{size}x{size}.png"
            with urllib.request.urlopen("https://"+state["panel"]+"/"+name,timeout=8) as response:
                if response.read(100_000)!=(ROOT/"sites"/state["sub"]/name).read_bytes(): raise RuntimeError("Favicon не доставлен: "+name)
        if icon!=(ROOT/"sites"/state["sub"]/"wpo-icon.png").read_bytes(): raise RuntimeError("Логотип не доставлен браузеру")
        if b'/wpo-panel.js?v=23' not in html or js != (ROOT/'sites'/state['sub']/'wpo-panel.js').read_bytes() or b'openCalendar' not in js:
            raise RuntimeError("файлы интерфейса не доставлены браузеру")
    except (OSError,RuntimeError) as error:
        raise RuntimeError("Проверка интерфейса: "+str(error)) from error
    for name in ("index.html","wpo-sub.js","wpo-sub.css"):
        url="https://"+state["sub"]+"/"+("" if name=="index.html" else name)
        expected=(ROOT/"sites"/state["sub"]/name).read_bytes()
        with urllib.request.urlopen(url,timeout=12) as response:
            if response.read(len(expected)+1)!=expected:
                raise RuntimeError("Не доставлен файл подписки: "+name)


def verify_node_site(node):
    expected=(ROOT/"sites"/node/"index.html").read_bytes()
    with urllib.request.urlopen("https://"+node+"/",timeout=20) as response:
        if response.read(len(expected)+1)!=expected:
            raise RuntimeError("HTTPS возвращает другой сайт ноды")


def reload_nginx_config(expected):
    """Check the mounted file, not just the host file, before reloading."""
    def mounted():
        return compose("exec","-T","nginx","cat","/etc/nginx/nginx.conf",capture=True)
    if mounted()!=expected:
        # Atomic host edits can leave a bind mount on the previous inode.
        # Test a fresh mount before replacing the running proxy.
        compose("run","--rm","--no-deps","-T","nginx","nginx","-t")
        compose("up","-d","--pull","never","--no-deps","--force-recreate","nginx")
        if mounted()!=expected:
            raise RuntimeError("Nginx не получил актуальную конфигурацию")
    compose("exec","-T","nginx","nginx","-t")
    compose("exec","-T","nginx","nginx","-s","reload")


def repair_installation():
    state=json.loads((ROOT/"state.json").read_text())
    node=sites.domain_name(state["node"])
    sites.ensure_node_site(node,ROOT/"sites",language=state.get("site_language"))
    if state.get("sub"):
        write_subscription_landing(state["sub"])
    conf=ROOT/"nginx.conf"
    previous=conf.read_text()
    # Direct HTTPS is safe only when no active Reality inbound uses the node domain.
    direct=False
    try:
        runtime=json.loads(compose("exec","-T","node","cat","/app/bin/config.json",capture=True))
        reality=[i.get("streamSettings",{}).get("realitySettings",{}) for i in runtime["inbounds"]
                 if i.get("port")==443 and i.get("streamSettings",{}).get("security")=="reality"]
        direct=bool(reality) and all(r.get("serverNames") and all(
            n.lower().rstrip(".")!=node and "*" not in n for n in r["serverNames"]) for r in reality)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        pass
    updated=nginx_config(state.get("panel"),node,state.get("sub"),node_site_direct=direct)
    if previous!=updated or state.get("panel"):
        try:
            if previous!=updated:
                write(conf,updated)
            reload_nginx_config(updated)
        except Exception:
            write(conf,previous)
            reload_nginx_config(previous)
            raise
    if state.get("panel"):
        verify_panel_assets(state)
    try:
        index=ROOT/"sites"/node/"index.html"
        with urllib.request.urlopen("https://"+node+"/",timeout=12) as response:
            if response.read(index.stat().st_size+1)!=index.read_bytes():
                raise RuntimeError("HTTPS возвращает другой сайт")
    except (OSError, RuntimeError) as error:
        print("Сайт ноды не прошёл проверку HTTPS: "+str(error),flush=True)
    if not state.get("panel"):
        return
    base="http://127.0.0.1:12054"
    token=get_token("panel","admin","wpo-maintenance")
    nodes={n["id"]:n["name"] for n in (api(base,token,"nodes/list") or []) if n.get("address")==state["node"]}
    names={"vless":"VLESS Reality","hysteria":"Hysteria 2"}
    for row in api(base,token,"inbounds/list") or []:
        name=names.get(row.get("protocol"))
        if not name or row.get("port")!=443 or row.get("nodeId") not in nodes or row.get("remark")!=nodes[row["nodeId"]]+" · "+name:
            continue
        detail=api(base,token,"inbounds/get/"+str(row["id"]))
        detail["remark"]=name
        api(base,token,"inbounds/update/"+str(row["id"]),detail)

def setup_full_backup():
    if not (ROOT/"panel").is_dir(): return
    (ROOT/"backup-control").mkdir(mode=0o700,exist_ok=True)
    # Copy the trusted release's host agent; never execute files from backups.
    agent=HERE/"full-backup.py"
    if not agent.is_file(): raise RuntimeError("Модуль полного резервного копирования отсутствует")
    target=Path("/usr/local/lib/wpo-full-backup.py")
    write(target,agent.read_text(),0o700)
    write(Path("/etc/systemd/system/wpo-full-backup.service"),
          "[Unit]\nDescription=WPO local backup service\nAfter=docker.service\nRequires=docker.service\n"
          "[Service]\nType=simple\nExecStart=/usr/bin/python3 /usr/local/lib/wpo-full-backup.py\n"
          "Restart=on-failure\nUMask=0077\n[Install]\nWantedBy=multi-user.target\n")
    run("systemctl","daemon-reload")
    run("systemctl","enable","wpo-full-backup.service")
    run("systemctl","restart","wpo-full-backup.service")
    for _ in range(50):
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.settimeout(1)
                conn.connect(str(ROOT/"backup-control"/"agent.sock"))
            break
        except OSError: time.sleep(.2)
    else: raise RuntimeError("Служба резервного копирования не запустилась")
    cfg=json.loads((ROOT/"compose.json").read_text())
    volumes=cfg["services"]["panel"]["volumes"]
    mount=str(ROOT/"backup-control")+":/run/wpo-backup:ro"
    if mount not in volumes:
        volumes.append(mount)
        write(ROOT/"compose.json",json.dumps(cfg,indent=2))
        compose("up","-d","--pull","never","--no-deps","--force-recreate","panel")

def update():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    compose("up","-d","--pull","never")
    repair_installation()
    print("Конфигурация проверена. Проверка опубликованной сборки приложения...",flush=True)
    update_app()
    setup_full_backup()
    print("Обновление завершено.",flush=True)

def update_app():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    print("Загрузка обновления приложения...",flush=True)
    binary=download_app()
    if binary is None:
        print("Проверка и исправления завершены. Новое приложение ещё не опубликовано.",flush=True)
        return
    print("Сборка приложения: "+binary.name,flush=True)
    current=(ROOT/"compose.json").read_text()
    cfg=json.loads(current)
    names=[name for name in ("node","panel") if name in cfg["services"]]
    mount=str(binary)+":/app/x-ui:ro"
    def running_version(name):
        port=12054 if name=="panel" else 12053
        token=get_token(name,"admin","wpo-maintenance")
        status=api(f"http://127.0.0.1:{port}",token,"server/status")
        return str(status.get("panelVersion",""))
    def verify_versions():
        with binary.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
        for name in names:
            mounted_hash=compose("exec","-T",name,"sha256sum","/app/x-ui",capture=True).split()[0]
            if mounted_hash!=digest: raise RuntimeError("Неверный бинарный файл: "+name)
            expected=compose("exec","-T",name,"/app/x-ui","-v",capture=True).strip()
            actual=running_version(name)
            if not expected or actual!=expected:
                raise RuntimeError("Версия действующей службы не совпадает: "+name+" ("+actual+" / "+expected+")")
            print(("Версия панели: " if name=="panel" else "Версия ноды: ")+actual,flush=True)
    ports = cfg["services"]["node"]["ports"]
    next_ports = [p for p in ports if p not in LEGACY_RELAY_PORTS]
    next_ports.extend(p for p in WPO_EXTRA_PORTS if p not in next_ports)
    ports_changed = next_ports != ports
    if all(mount in cfg["services"][name]["volumes"] for name in names) and not ports_changed:
        try:
            verify_versions()
            print("Уже установлена актуальная версия.",flush=True)
            return
        except Exception:
            print("Проверка версии не пройдена. Повторный запуск служб.",flush=True)
    backup()
    cfg["services"]["node"]["ports"] = next_ports
    for name in names:
        volumes=cfg["services"][name]["volumes"]
        cfg["services"][name]["volumes"]=[v for v in volumes if ":/app/x-ui" not in v]+[mount]
    try:
        write(ROOT/"compose.json",json.dumps(cfg,indent=2))
        compose("config","--quiet")
        compose("up","-d","--pull","never","--no-deps","--force-recreate",*names)
        for name in names:
            port=12053 if name=="node" else 12054
            for _ in range(30):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/",timeout=2) as r:
                        if r.status==200: break
                except (OSError,urllib.error.URLError): pass
                time.sleep(1)
            else: raise RuntimeError("Служба не запустилась: "+name)
        compose("exec","-T","nginx","nginx","-t")
        compose("exec","-T","nginx","nginx","-s","reload")
        verify_versions()
    except (Exception, KeyboardInterrupt):
        write(ROOT/"compose.json",current)
        compose("up","-d","--pull","never","--no-deps","--force-recreate",*names)
        compose("exec","-T","nginx","nginx","-s","reload")
        raise
    print("Обновление установлено. Docker-образ не скачивался.",flush=True)

def restore():
    if ROOT.exists(): raise RuntimeError("Восстановление разрешено только на чистый /opt/wpo; действующие данные не перезаписываются")
    path=Path(input("Путь к доверенной резервной копии: ")).expanduser()
    with tarfile.open(path,"r:gz") as t:
        members=t.getmembers()
        if any(not m.name.startswith("wpo/") and m.name!="wpo" or
               ".." in Path(m.name).parts or not (m.isfile() or m.isdir()) for m in members):
            raise RuntimeError("Небезопасный архив")
        if not any(m.name=="wpo/state.json" for m in members): raise RuntimeError("Не архив WPO")
        t.extractall(ROOT.parent,filter="data")
    ROOT.chmod(0o700)
    print("Данные восстановлены. Требуются действующие сертификаты и образ WPO на этом VPS.")
    compose("up","-d")
    compose("exec","-T","nginx","nginx","-t")

def uninstall():
    if os.geteuid()!=0: raise RuntimeError("Запустите от root")
    print("Будут удалены все локальные данные: панель, нода, клиенты, настройки, резервные копии и сертификаты.")
    print("Будут удалены установленные компоненты, не используемые другими проектами. Ubuntu и SSH останутся.")
    if input("Для удаления введите y, если n вернемся в меню обратно: ").strip().lower() != "y":
        return
    print("\nНачалось удаление...",flush=True)
    print("[1/4] Удаление контейнеров, сетей, томов и образов...",flush=True)
    ownership=json.loads(OWNERSHIP.read_text()) if OWNERSHIP.is_file() else {}
    removed = 0
    run("systemctl","disable","--now","wpo-full-backup.service",check=False)
    Path("/etc/systemd/system/wpo-full-backup.service").unlink(missing_ok=True)
    Path("/usr/local/lib/wpo-full-backup.py").unlink(missing_ok=True)
    run("systemctl","daemon-reload",check=False)
    if shutil.which("docker"):
        # Labels also identify resources from interrupted installs without compose.json.
        label="label=com.docker.compose.project=wpo"
        for kind,action in [("container",("rm","-f")),("network",("rm",)),("volume",("rm",))]:
            ids=run("docker",kind,"ls","-q",*(["-a"] if kind=="container" else []),"--filter",label,capture=True).split()
            if ids:
                run("docker",kind,*action,*ids)
                removed += len(ids)
        images=run("docker","image","ls","--format","{{.Repository}}:{{.Tag}}",capture=True).splitlines()
        for image in images:
            if re.fullmatch(r"wpo:[0-9]+(?:\.[0-9]+)+",image):
                run("docker","image","rm",image)
                removed += 1
    print(f"Готово. Удалено ресурсов: {removed}.",flush=True)
    print("[2/4] Удаление сертификатов и автообновления...",flush=True)
    # Delete only lineages demonstrably using the dedicated WPO webroot.
    renewal=Path("/etc/letsencrypt/renewal")
    certs=[]
    if renewal.is_dir():
        for conf in renewal.glob("*.conf"):
            body=conf.read_text()
            if re.search(r"(?m)^\s*(?:webroot_path|[^=\n]+)\s*=\s*/opt/wpo/acme/?\s*,?\s*$",body):
                certs.append(conf.stem)
    if certs and not shutil.which("certbot"):
        raise RuntimeError("Certbot отсутствует; невозможно безопасно удалить сертификаты WPO")
    Path("/etc/letsencrypt/renewal-hooks/deploy/wpo.sh").unlink(missing_ok=True)
    for cert in certs:
        run("certbot","delete","--cert-name",cert,"--non-interactive")
    print(f"Готово. Удалено сертификатов: {len(certs)}.",flush=True)
    print("[3/4] Удаление установленных зависимостей...",flush=True)
    packages=cleanup_dependencies(ownership)
    print("Готово. Удалено пакетов: "+(", ".join(packages) if packages else "нет"),flush=True)
    print("[4/4] Удаление данных, настроек и резервных копий...",flush=True)
    removed_paths=0
    for path in (ROOT,Path("/var/backups/wpo"),OWNERSHIP.parent):
        if path.is_symlink():
            path.unlink()
            removed_paths+=1
        elif path.exists():
            shutil.rmtree(path)
            removed_paths+=1
    print(f"Готово. Удалено каталогов: {removed_paths}.",flush=True)
    if not ownership:
        print("Компоненты без сведений об их установке сохранены, чтобы не удалить сторонние службы.")
    print("\nУдаление завершено успешно. Можно установить панель или ноду заново.",flush=True)
    input("Нажмите Enter для возврата в меню: ")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--update-app",action="store_true",help="Отдельное обновление приложения")
    p.add_argument("--refresh-sub-site",action="store_true",help="Обновить только публичный сайт домена подписок")
    p.add_argument("--update",action="store_true",help="Обновить установленную WPO")
    p.add_argument("--mode",choices=["panel","node"])
    p.add_argument("--warp",action="store_true",help="WARP Full для основной ноды (чистая установка)")
    p.add_argument("--warp-menu",action="store_true",help="Управление WARP основной ноды")
    p.add_argument("--site-language",choices=["ru","en"],help="Язык сайта ноды (по умолчанию автоматически по названию и домену ноды)")
    p.add_argument("--set-site-language",choices=["ru","en"])
    for field in ["panel","node","sub","email","manager","name"]: p.add_argument("--"+field)
    p.add_argument("--archive",type=Path)
    p.add_argument("--expected-ip",action="append",default=[],help="Ожидаемый публичный IP VPS (можно повторить)")
    p.add_argument("--preflight",action="store_true",help="Только проверки, без установки и изменений")
    p.add_argument("--plan",action="store_true",help="Показать конфигурацию без установки")
    p.add_argument("--check",action="store_true",help="Проверить генератор, ничего не устанавливать")
    a=p.parse_args()
    if a.warp_menu:
        with maintenance_lock(), install_logging(): warp_management()
        return
    if a.refresh_sub_site:
        with maintenance_lock(): refresh_public_subscription_site()
        return
    if a.set_site_language:
        with maintenance_lock(): set_site_language(a.set_site_language, a.archive)
        return
    if a.update_app:
        with maintenance_lock(), install_logging(): update_app()
        return
    if a.update:
        with maintenance_lock(), install_logging(): update()
        return
    if a.preflight or a.plan:
        if not a.mode: p.error("--preflight/--plan requires --mode")
        panel,node,sub,domains=collect_domains(a)
        if a.preflight:
            preflight(domains,a.expected_ip)
        else:
            print(json.dumps(compose_config(panel,node,sub),indent=2))
            print(nginx_config(panel,node,sub))
        return
    if a.check:
        print(nginx_config("panel.example.com","node.example.com","sub.example.com"))
        return
    if not a.mode:
        while True:
            print("\n"+"═"*54+"\n  Установка Web Panel Online\n"+"═"*54+"\n  УСТАНОВКА\n  1. Установить панель + ноду\n  2. Установить только ноду\n  10. Установить панель + ноду с Cloudflare WARP\n\n  ОБСЛУЖИВАНИЕ\n  3. Состояние служб\n  4. Сертификаты\n  5. Обновить\n  6. Резервное копирование\n  7. Восстановление\n  8. Диагностика\n  11. Управление Cloudflare WARP\n\n  9. Удалить всё\n  0. Выход\n"+"─"*54)
            choice=input("Выберите пункт: ")
            if choice=="0": return
            if choice=="9":
                try:
                    with maintenance_lock(): uninstall()
                except Exception as e:
                    print(f"Удаление не завершено: {e}",flush=True)
                    input("Нажмите Enter для возврата в меню: ")
                continue
            break
        if choice=="3": compose("ps"); return
        if choice=="4":
            run("certbot","certificates")
            if input("Проверить продление сейчас? [y/N]: ").lower()=="y": run("certbot","renew")
            return
        if choice=="5":
            if Path("/usr/local/bin/wpo").is_file():
                os.execv("/usr/local/bin/wpo",["wpo","--update"])
            with maintenance_lock(), install_logging(): update()
            return
        if choice=="6":
            with maintenance_lock(): backup()
            return
        if choice=="7":
            with maintenance_lock(): restore()
            return
        if choice=="8": compose("config","--quiet"); compose("exec","-T","nginx","nginx","-t"); compose("ps"); return
        if choice=="11":
            with maintenance_lock(), install_logging(): warp_management()
            return
        if choice not in ("1","2","10"): raise RuntimeError("Неверный пункт")
        a.mode="panel" if choice in ("1","10") else "node"
        if choice=="10": a.warp=True
    with maintenance_lock(): install(a)

if __name__=="__main__":
    # The update must survive a disconnected SSH terminal. SIGINT/SIGTERM
    # still unwind Python cleanup and rollback handlers.
    if "--update" in sys.argv or "--update-app" in sys.argv:
        signal.signal(signal.SIGHUP,signal.SIG_IGN)
    def interrupted(signum,frame):
        raise KeyboardInterrupt("Операция прервана")
    signal.signal(signal.SIGTERM,interrupted)
    try: main()
    except (Exception,KeyboardInterrupt) as e:
        print("Установка не завершена:",e,file=sys.stderr)
        sys.exit(1)
