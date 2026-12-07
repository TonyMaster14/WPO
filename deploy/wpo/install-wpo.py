#!/usr/bin/env python3
"""WPO experimental installer for fresh Ubuntu 24.04 / Debian hosts."""
import argparse
import base64
import gzip
import hashlib
import tempfile
import platform
from contextlib import contextmanager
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1]
spec = importlib.util.spec_from_file_location("sites", HERE / "prepare-sites.py")
sites = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sites)
ROOT = Path("/opt/wpo")
IMAGE = "wpo:0.4.29"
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

def build_image():
    release_image=os.environ.get("WPO_RELEASE_IMAGE","").strip()
    if release_image:
        if release_image != "ghcr.io/tonymaster14/wpo:wpo-0.4.29" and not re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}",release_image):
            raise RuntimeError("Укажите готовый образ с SHA-256 digest в WPO_RELEASE_IMAGE")
        print("Загрузка готового образа панели и ноды...",flush=True)
        run("docker","pull",release_image)
        run("docker","tag",release_image,IMAGE)
        print("Готовый образ загружен",flush=True)
        return
    machine=platform.machine().lower()
    arch={"x86_64":"amd64","aarch64":"arm64","armv7l":"arm","armv6l":"arm","i686":"386"}.get(machine)
    if not arch: raise RuntimeError("Неподдерживаемая архитектура: "+machine)
    variant={"armv7l":"v7","armv6l":"v6"}.get(machine,"")
    dockerfile=SOURCE/"Dockerfile.fast" if (SOURCE/"internal/web/dist/index.html").is_file() else SOURCE/"Dockerfile"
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
    return f"""location {path} {{
 proxy_pass http://{port};
 proxy_http_version 1.1;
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
    return subscription_title_proxy("panel:2096","/sub/").rstrip()[:-1] + """
 proxy_set_header Accept-Encoding "";
 sub_filter_once on;
 sub_filter '</head>' '<link rel="stylesheet" href="/wpo-sub.css?v=4"><script defer src="/wpo-sub.js?v=3"></script></head>';
 }"""

def nginx_config(panel, node, sub, tls=True, node_site_direct=False):
    for domain in [x for x in (panel,node,sub) if x]:
        if sites.domain_name(domain) != domain: raise ValueError("Некорректный домен")
    http = """events {}
http {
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
        http += server(panel, 9443, f"location = /favicon.ico {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }} location = /wpo-icon.png {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }} location = /wpo-icon.svg {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }} location = /wpo-panel.css {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }}" + " location = /wpo-panel.js { root /sites/"+sub+"; try_files $uri =404; add_header Cache-Control no-store; }" + proxy("panel:2053").rstrip()[:-1] + """
 proxy_set_header Accept-Encoding "";
 sub_filter_once on;
 proxy_hide_header Cache-Control;
 proxy_hide_header Expires;
 add_header Cache-Control "no-store, no-cache, must-revalidate" always;
 sub_filter '</head>' '<link rel="icon" type="image/x-icon" href="/favicon.ico?v=3"><link rel="icon" type="image/png" sizes="64x64" href="/wpo-icon.png?v=3"><link rel="stylesheet" href="/wpo-panel.css?v=14"><script defer src="/wpo-panel.js?v=14"></script></head>';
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
        services["node"] = runtime("node", ["127.0.0.1:12053:2053","443:443/udp","999:999/tcp"])
        if panel:
            services["panel"] = runtime("panel", ["127.0.0.1:12054:2053"])
    return {"services":services}

def api(base, token, endpoint, data=None):
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
    req=urllib.request.Request(base.rstrip("/")+"/panel/api/"+endpoint,
        data=None if data is None else json.dumps(data).encode(), headers=headers)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=20) as response:
        result=json.load(response)
    if not result.get("success"):
        raise RuntimeError("API отклонил запрос: "+endpoint)
    return result.get("obj")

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

def register(base, token, node, node_token, name=None):
    return api(base,token,"nodes/add",{"name":name or node,"address":node,"scheme":"https","port":2053,
        "basePath":"/","apiToken":node_token,"enable":True,"tlsVerifyMode":"verify","inboundSyncMode":"all"})

def node_label(name, country):
    name=name.strip()
    country=country.strip().upper()
    if country and not re.fullmatch(r"[A-Z]{2}", country): raise ValueError("Код страны: две латинские буквы")
    if not name or len(name)>100 or any(ord(c)<32 for c in name): raise ValueError("Некорректное название ноды")
    return ("".join(chr(127397+ord(c)) for c in country)+" " if country else "")+name

def profiles(base, token, node, label=None):
    keys=api(base,token,"server/getNewX25519Cert")
    reality={"network":"tcp","security":"reality","realitySettings":{"show":False,"target":"nginx:9443",
        "serverNames":[node],"privateKey":keys["privateKey"],"shortIds":[secrets.token_hex(8)],"settings":{"publicKey":keys["publicKey"],"fingerprint":"chrome","serverName":node}}}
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

def collect_domains(args):
    panel=sites.domain_name(args.panel or input("Домен панели: ")) if args.mode=="panel" else None
    sub=sites.domain_name(args.sub or input("Домен подписки: ")) if panel else None
    node=sites.domain_name(args.node or input("Домен ноды: "))
    domains=[x for x in [panel,node,sub] if x]
    if len(set(domains))!=len(domains): raise RuntimeError("Домены должны различаться")
    return panel,node,sub,domains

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
        raise RuntimeError("Тестовый релиз рассчитан на Ubuntu 24.04 LTS")
    if shutil.disk_usage("/opt").free < 10*1024**3:
        raise RuntimeError("Нужно минимум 10 ГиБ свободного места для сборки")
    check_addresses(domains, expected_ips)
    # Check host ports across available IP families before any package changes.
    for port,kind in [(80,socket.SOCK_STREAM),(443,socket.SOCK_STREAM),(443,socket.SOCK_DGRAM),
                      (2053,socket.SOCK_STREAM),(999,socket.SOCK_STREAM),(12053,socket.SOCK_STREAM),(12054,socket.SOCK_STREAM)]:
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
            and (ROOT/"install-stage").read_text().strip()=="Установка панели и ноды"
            and json.loads((ROOT/"compose.json").read_text())==compose_config(panel,node,sub,False)
            and all((ROOT/"sites"/d/"index.html").is_file() for d in domains)
            and {p.name for p in (ROOT/"sites").iterdir() if p.is_dir()}==set(domains))
    except (OSError,ValueError):
        return False

def install(args):
    with install_logging():
        try:
            install_impl(args)
        except Exception:
            print("Журнал установки: "+str(INSTALL_LOG),flush=True)
            raise

def install_impl(args):
    panel,node,sub,domains=collect_domains(args)
    label=node_label(args.name or input("Название ноды ["+node+"]: ").strip() or node,
        "")
    resume=bool(panel and resumable_build(panel,node,sub,domains))
    preflight(domains,args.expected_ip,resume=resume)
    os.umask(0o022)  # Nginx workers must read ACME webroot and public assets.
    email=collect_email(args.email)
    remote=None; remote_token=None
    if not panel:
        remote="https://"+sites.domain_name(args.manager or input("Домен панели: "))
        remote_token=getpass.getpass("Ключ подключения из раздела Ноды → Добавить ноду: ")
        if not remote_token: raise RuntimeError("Токен обязателен")
        api(remote,remote_token,"server/status")
    if resume:
        print("Продолжение установки после ошибки сборки.",flush=True)
        for i,d in enumerate(domains,1):
            verify_certificate(d)
            print(f"[{i}/{len(domains)}] Сертификат установлен: {d}",flush=True)
        print(f"Все сертификаты установлены: {len(domains)}/{len(domains)}.",flush=True)
    else:
        print("Подготовка зависимостей для установки и сертификатов...",flush=True)
        record_ownership()
        required=("docker.io","docker-compose-v2","certbot","ca-certificates","python3","openssl")
        present=installed_packages()
        if not all(package_present(p,present) for p in required):
            run("apt-get","update")
            run("apt-get","install","-y",*required)
        run("systemctl","enable","--now","docker")
        ROOT.mkdir(mode=0o700)
        stage("Установка шаблона сайта")
        (ROOT/"acme").mkdir()
        (ROOT/"node").mkdir()
        if panel: (ROOT/"panel").mkdir()
        sites.ensure_node_site(node,ROOT/"sites",args.archive)
        if sub: write_subscription_landing(sub)
        print("Шаблон сайта установлен",flush=True)
        stage("Выпуск сертификатов ACME")
        # HTTP-only ACME listener. The same webroot is retained for renewals.
        write(ROOT/"nginx.conf",nginx_config(panel,node,sub,False))
        write(ROOT/"compose.json",json.dumps(compose_config(panel,node,sub,False),indent=2))
        compose("up","-d")
        for i,d in enumerate(domains,1):
            issue_certificate(d,email,i,len(domains))
        print(f"Все сертификаты установлены: {len(domains)}/{len(domains)}.",flush=True)
        compose("down")
    stage("Установка панели и ноды" if panel else "Установка ноды")
    print("Загрузка и запуск компонентов..." if os.environ.get("WPO_RELEASE_IMAGE") else "Сборка и запуск компонентов...",flush=True)
    build_image()
    write(ROOT/"nginx.conf",nginx_config(panel,node,sub))
    write(ROOT/"compose.json",json.dumps(compose_config(panel,node,sub),indent=2))
    compose("up","-d","node",*(["panel"] if panel else []))
    stage("Настройка учётных данных")
    # Set credentials before exposing Nginx.
    for port in ([12053,12054] if panel else [12053]):
        for attempt in range(60):
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=2): pass
                break
            except OSError: time.sleep(2)
        else: raise RuntimeError("Служба не запустилась")
    password=secrets.token_urlsafe(24)
    if panel: write(ROOT/"credentials",f"https://{panel}\nadmin\n{password}\n",0o600)
    node_password=secrets.token_urlsafe(32)
    write(ROOT/"node-local-credentials",f"admin\n{node_password}\n",0o600)
    for name in (["panel","node"] if panel else ["node"]):
        pwd=password if name=="panel" else node_password
        compose("exec","-T",name,"/app/x-ui","setting","-username","admin","-password",pwd,
                "-port","2053","-webBasePath","/",capture=True)
        compose("restart",name)
    stage("Создание подключений")
    time.sleep(3)
    node_token=get_token("node","admin")
    nodebase="http://127.0.0.1:12053"
    wait_api(nodebase,node_token)
    node_settings=api(nodebase,node_token,"setting/all",{})
    node_settings["subEnable"]=False
    api(nodebase,node_token,"setting/update",node_settings)
    compose("restart","node")
    wait_api(nodebase,node_token)
    compose("run","--rm","--no-deps","nginx","nginx","-t")
    compose("up","-d","nginx")
    profiles(nodebase,node_token,node,label)
    compose("exec","-T","nginx","nginx","-t")
    if panel:
        remote="http://127.0.0.1:12054"
        remote_token=get_token("panel","admin")
        wait_api(remote,remote_token)
        settings=api(remote,remote_token,"setting/all",{})
        settings.update({"subEnable":True,"subDomain":sub,"subTitle":"WPO VPN","remarkTemplate":"{{HOST}}","subInfoNodeEnable":False,"subHappNoLimit":False,"subPath":"/sub/","subJsonPath":"/json/","subClashPath":"/clash/",
                         "subURI":"https://"+sub+"/sub/","subJsonURI":"https://"+sub+"/json/",
                         "subClashURI":"https://"+sub+"/clash/"})
        api(remote,remote_token,"setting/update",settings)
        compose("restart","panel")
        wait_api(remote,remote_token)
    stage("Регистрация и проверка ноды")
    # Rotate the bootstrap admin token into least-privilege node-sync.
    node_token=get_token("node","node-sync")
    registered=register(remote,remote_token,node,node_token,label)
    # Verify the external node API and both public HTTPS endpoints; do not
    # announce success if TLS or registration is not usable.
    for _ in range(30):
        node_status=wait_api("https://"+node+":2053",node_token)
        if node_status.get("xray",{}).get("state")=="running": break
        time.sleep(2)
    else: raise RuntimeError("Xray не подтверждён как работающий")
    installed=api("https://"+node+":2053",node_token,"inbounds/list")
    if not isinstance(installed,list) or not {"vless","hysteria"}.issubset({i.get("protocol") for i in installed if i.get("enable") and i.get("port")==443}):
        raise RuntimeError("Не подтверждены оба подключения на 443")
    node_id=registered.get("id") if isinstance(registered,dict) else None
    if not node_id: raise RuntimeError("Не подтверждён ID зарегистрированной ноды")
    for _ in range(60):
        synced=api(remote,remote_token,"inbounds/list")
        if isinstance(synced,list) and {"vless","hysteria"}.issubset({i.get("protocol") for i in synced if i.get("nodeId")==node_id and i.get("enable") and i.get("port")==443}): break
        time.sleep(2)
    else: raise RuntimeError("Панель не подтвердила синхронизацию двух подключений")
    with urllib.request.urlopen("https://"+node,timeout=20) as response:
        if response.status!=200: raise RuntimeError("Сайт ноды недоступен")
    if panel:
        with urllib.request.urlopen("https://"+panel,timeout=20) as response:
            if response.status != 200: raise RuntimeError("Панель недоступна")
        with urllib.request.urlopen("https://"+sub+"/",timeout=20) as response:
            if response.status != 200: raise RuntimeError("Домен подписок недоступен")

    # Persist renewal hook and settings only after API registration succeeds.
    write(Path("/etc/letsencrypt/renewal-hooks/deploy/wpo.sh"),
          "#!/bin/sh\nset -eu\n"+ " ".join(COMPOSE)+" exec -T nginx nginx -s reload\n"+
          " ".join(COMPOSE)+" restart node\n",0o755)
    run("systemctl","enable","--now","certbot.timer")
    run("systemctl","is-active","--quiet","certbot.timer")
    print("Автоматическое продление сертификатов включено.",flush=True)
    write(ROOT/"state.json",json.dumps({"panel":panel,"node":node,"sub":sub,"image":IMAGE}),0o600)
    write(ROOT/"install-stage","complete\n",0o600)
    if panel:
        write(ROOT/"credentials",f"https://{panel}\nadmin\n{password}\n",0o600)
        print(f"\nАдрес панели: https://{panel}\nЛогин: admin\nПароль: {password}")
    else: print("Нода установлена и зарегистрирована")

def backup():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    dest=Path("/var/backups/wpo")
    dest.mkdir(parents=True,exist_ok=True,mode=0o700)
    path=dest/("wpo-"+time.strftime("%Y%m%d-%H%M%S")+".tar.gz")
    compose("stop")
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"wb") as f, tarfile.open(fileobj=f,mode="w:gz") as t:
            t.add(ROOT,arcname="wpo",recursive=True)
    finally: compose("up","-d")
    print("Резервная копия данных:",path)

def download_app():
    base = "https://api.github.com/repos/TonyMaster14/WPO/releases/latest"
    try:
        with urllib.request.urlopen(urllib.request.Request(base, headers={"User-Agent":"WPO"}), timeout=30) as response:
            release = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code==404: return None
        raise
    if not re.fullmatch(r"wpo-app-[a-f0-9]{40}", release.get("tag_name", "")):
        raise RuntimeError("Готовое обновление приложения пока не опубликовано")
    assets = {a["name"]:a for a in release["assets"]}
    tag = release["tag_name"]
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
    write(target/"wpo-icon.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect x="2" y="2" width="60" height="60" rx="15" fill="#101d37" stroke="#507bdb" stroke-width="3"/><path d="M14 23 L23 45 L32 29 L41 45 L50 23" fill="none" stroke="#79a8ff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/><circle cx="32" cy="15" r="4" fill="#b29aff"/></svg>')
    (target/"wpo-icon.png").write_bytes(base64.b64decode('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'))
    (target/"favicon.ico").write_bytes(base64.b64decode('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'))
    with (target/"wpo-panel.css").open("a") as f: f.write('\n.sidebar-command-trigger,.sidebar-docs,.sidebar-donate,.sider-version,.sider-footer,.drawer-footer,.ov-update-tag,.ov-panel-version{display:none!important}.brand-block{gap:8px}.wpo-brand-icon{width:28px;height:28px;flex:none}.ant-layout-sider-collapsed .brand-text{display:none}.brand-actions .sidebar-pin,.brand-actions .sidebar-theme-cycle,.drawer-header-actions .sidebar-theme-cycle{width:32px;height:32px;border-radius:8px}.sidebar-pin .anticon,.sidebar-theme-cycle .anticon{font-size:19px}.sider-nav .ant-menu-item .anticon,.drawer-menu .ant-menu-item .anticon{font-size:18px}.ov-wpo-version{color:#48c879!important;font-weight:600;white-space:nowrap}')
    with (target/"wpo-panel.js").open("a") as f: f.write('\n(()=>{const icon=\'/wpo-icon.png?v=3\';let fav=document.querySelector(\'link[rel="icon"]\');if(!fav){fav=document.createElement(\'link\');fav.rel=\'icon\';document.head.appendChild(fav)}fav.type=\'image/png\';fav.href=icon;const fix=()=>{for(const b of document.querySelectorAll(\'.brand-block\')){if(!b.querySelector(\'.wpo-brand-icon\')){const img=document.createElement(\'img\');img.className=\'wpo-brand-icon\';img.src=icon;img.alt=\'\';b.prepend(img)}const img=b.querySelector(\'.wpo-brand-icon\');if(img&&img.getAttribute(\'src\')!==icon)img.src=icon}const old=document.querySelector(\'.ov-update-tag,.ov-panel-version\');if(old&&!document.querySelector(\'.ov-wpo-version\')){const label=document.createElement(\'span\');label.className=\'ov-state ov-wpo-version\';label.textContent=\'Версия \'+String(window.X_UI_CUR_VER||\'—\').replace(/^v/,\'\');old.after(label)}for(const tag of document.querySelectorAll(\'.nodes-page td .ant-tag\')){if(/^(Доступно обновление|Update available)$/i.test(tag.textContent.trim()))tag.style.display=\'none\'}for(const btn of document.querySelectorAll(\'.nodes-page button[aria-label]\')){if(/^(Обновить панель|Update panel)$/i.test(btn.getAttribute(\'aria-label\')))btn.style.display=\'none\'}};let pending=false;const schedule=()=>{if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;fix()})}};new MutationObserver(schedule).observe(document.body,{childList:true,subtree:true});fix()})();')
    write(target/"wpo-sub.css", "/* Classic styling is isolated in the original HTML. */")
    write(target/"wpo-sub.js", '/* MIT License\n\nCopyright (c) 2026 POLESNIESOVETI12\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n */\nconst CLASSIC_HTML="<!doctype html>\\n<html lang=\\"ru\\"><head><meta charset=\\"utf-8\\"><meta name=\\"viewport\\" content=\\"width=device-width,initial-scale=1\\">\\n<title>WPO VPN · подписка</title><meta name=\\"robots\\" content=\\"noindex,nofollow\\">\\n<style>\\n:root{color-scheme:dark;--bg:#090d13;--panel:#151b24;--panel2:#111720;--line:#293445;--text:#f2f5fb;--muted:#8f9bb0;--blue:#3b82f6;--green:#35d399}[hidden]{display:none!important}\\n*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(circle at 12% -10%,#17325a 0,transparent 33%),radial-gradient(circle at 100% 15%,#201d4a 0,transparent 30%),var(--bg);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,\\"Segoe UI\\",sans-serif;color:var(--text)}\\n.wrap{width:min(980px,calc(100% - 32px));margin:0 auto;padding:42px 0 54px}.top{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:22px}.brand{display:flex;align-items:center;gap:12px;color:#c9d4e7;font-weight:700;letter-spacing:.02em}.mark{display:grid;place-items:center;width:42px;height:42px;border:1px solid #315c9b;border-radius:12px;background:#122442;color:#66a3ff;font-size:16px;overflow:hidden}.mark img{display:block;width:100%;height:100%;object-fit:cover}.status{display:flex;align-items:center;gap:8px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:#121821;color:#b7c2d3;font-size:12px}.dot{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px #35d39918}.status.off .dot{background:#ff6375;box-shadow:0 0 0 4px #ff637518}\\n.hero,.block{border:1px solid var(--line);background:linear-gradient(145deg,#18212eeb,#121821f5);box-shadow:0 22px 70px #0005}.hero{border-radius:24px;padding:30px}.eyebrow{margin-bottom:7px;color:#6ea8ff;font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.1em}h1{margin:0;font-size:clamp(26px,5vw,40px);line-height:1.15;letter-spacing:-.035em}.subline{margin:10px 0 24px;color:var(--muted)}.actions{display:flex;flex-wrap:wrap;gap:10px}.button{appearance:none;border:1px solid #4b8df8;border-radius:12px;background:var(--blue);color:white;padding:11px 16px;font:inherit;font-weight:750;cursor:pointer}.button.secondary{border-color:var(--line);background:#151c26;color:#d9e2ef}.button.done{border-color:#249f77;background:#16765b}\\n.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:18px}.stat{min-width:0;border:1px solid #293647;border-radius:15px;background:#10161f;padding:16px}.stat span{display:block;color:var(--muted);font-size:12px}.stat strong{display:block;margin-top:7px;font-size:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.tabs{display:flex;gap:5px;margin:20px 0 0;padding:5px;border:1px solid var(--line);border-radius:14px;background:#0e141d;overflow:auto}.tab{flex:1;min-width:max-content;border:0;border-radius:10px;background:transparent;color:#8f9bb0;padding:10px 14px;font:inherit;font-weight:700;cursor:pointer}.tab.active{background:#172b49;color:#72aaff}.panel{display:none}.panel.active{display:block}.layout{display:grid;grid-template-columns:1.45fr .8fr;gap:18px;margin-top:18px}.block{border-radius:20px;padding:22px}.block h2{margin:0 0 16px;font-size:17px}.connections{display:grid;gap:10px}.connection{position:relative;display:grid;gap:3px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:15px 16px}.connection>strong{padding-right:100px}.connection>span{color:var(--muted);font-size:12px}.protocol{position:absolute;top:13px;right:13px;padding:4px 8px;border-radius:8px;background:#14294a;color:#65a4ff;font-size:10px;font-weight:800}.connection-traffic{display:flex;align-items:end;justify-content:space-between;gap:14px;margin-top:12px;padding-top:11px;border-top:1px solid #25303f}.connection-traffic b{font-size:15px}.connection-traffic small{color:#8090a8;text-align:right}.details{display:grid;gap:0}.row{display:flex;justify-content:space-between;gap:18px;padding:13px 0;border-bottom:1px solid #273141}.row:last-child{border-bottom:0}.row span{color:var(--muted)}.row strong{text-align:right}.subscription-row{display:flex;align-items:center;gap:12px;border:1px solid #2c3849;border-radius:14px;background:#10161f;padding:14px}.sub-icon{display:grid;place-items:center;width:42px;height:42px;border-radius:11px;background:#153c22;color:#54d576;font-weight:800}.sub-value{min-width:0;flex:1}.sub-value strong{display:block}.sub-value code{display:block;color:#8f9bb0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.qr-box{display:flex;align-items:center;gap:22px;margin-top:15px;border:1px dashed #31517f;border-radius:16px;background:#101720;padding:17px}.qr-box img,.qr-empty{width:132px;height:132px;border-radius:10px;background:white;padding:8px;object-fit:contain}.qr-empty{display:grid;place-items:center;color:#111;font-size:25px;font-weight:900}.qr-copy h3{margin:0 0 7px}.qr-copy p{margin:0;color:var(--muted)}.apps{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}.app-card{border:1px solid #293647;border-radius:14px;background:#10161f;padding:16px}.app-card strong{display:block}.app-card span{display:block;margin-top:4px;color:var(--muted);font-size:12px}.config-list{display:grid;gap:9px}.config-row{display:flex;align-items:center;gap:14px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:12px}.config-main{min-width:0;flex:1}.config-main>div{display:flex;gap:6px}.config-main>div b{padding:3px 7px;border-radius:6px;background:#14294a;color:#72aaff;font-size:10px;text-transform:uppercase}.config-main>strong{display:block;margin-top:6px}.config-main>span{display:block;color:var(--muted);font-size:11px}.config-actions{display:flex;gap:7px}.mini{border:1px solid #35445a;border-radius:9px;background:#151d28;color:#dce5f2;padding:8px 10px;font:inherit;font-size:12px;font-weight:700;cursor:pointer}.mini.done{border-color:#249f77;color:#55d4aa}.config-note{max-width:150px;color:#7f8ca1;font-size:11px;text-align:right}.qr-modal{position:fixed;inset:0;z-index:50;display:grid;place-items:center;padding:20px;background:#03060acc;backdrop-filter:blur(8px)}.qr-dialog{position:relative;width:min(390px,100%);border:1px solid #34445b;border-radius:20px;background:#151c26;padding:28px;text-align:center;box-shadow:0 30px 100px #000}.qr-dialog img{display:block;width:230px;height:230px;margin:16px auto 10px;border-radius:14px;background:white;padding:10px}.qr-dialog h3{margin:0;font-size:19px}.qr-dialog p{margin:0;color:var(--muted)}.modal-close{position:absolute;top:12px;right:12px;width:36px;height:36px;border:1px solid #364257;border-radius:10px;background:#111720;color:white;font-size:20px;cursor:pointer}.notice{margin-top:18px;padding:16px 18px;border:1px solid #28436b;border-radius:15px;background:#11223b;color:#c7dbfa}.notice strong{display:block;margin-bottom:4px;color:#f2f7ff}.notice p{margin:0;color:#9fb1ca}.foot{text-align:center;color:#68758a;font-size:12px;margin-top:20px}.empty{color:var(--muted);padding:14px}\\n@media(max-width:760px){.wrap{width:min(100% - 20px,980px);padding-top:20px}.hero{padding:21px}.stats{grid-template-columns:repeat(2,1fr)}.layout{grid-template-columns:1fr}.top{margin-bottom:14px}.connection>strong{padding-right:0;padding-top:28px}.protocol{left:13px;right:auto}.row{align-items:flex-start}.row strong{max-width:58%}.qr-box{align-items:flex-start}.apps{grid-template-columns:1fr}}@media(max-width:480px){.qr-box{flex-direction:column}.qr-box img,.qr-empty{width:116px;height:116px}.subscription-row{align-items:flex-start;flex-wrap:wrap}.sub-value{width:calc(100% - 58px);flex:none}}\\n.subscription-row{border-color:#303b4b;border-radius:12px;background:#171d26;padding:13px}.sub-icon{width:40px;height:40px;border:1px solid #3266ad;border-radius:10px;background:#132c52;color:#67a6ff;font-size:11px;letter-spacing:.04em}.sub-value strong{font-size:13px}.sub-value code{margin-top:2px;color:#8795aa;font-size:11px}.qr-box{border-color:#315887;border-radius:12px;background:#171d26}.qr-box img,.qr-empty{border-radius:8px}.config-main>div b{border:1px solid #294e82;border-radius:5px;background:#132845;color:#67a6ff}.mini{border-radius:8px;background:#171d26}\\n.app-recommend{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-top:15px;padding:16px;border:1px solid #315887;border-radius:12px;background:linear-gradient(135deg,#132845,#171d26)}.app-recommend strong,.app-recommend span{display:block}.app-recommend span{margin-top:3px;color:var(--muted);font-size:12px}.app-actions{display:flex;gap:8px;flex-wrap:wrap}.button-link{text-decoration:none;text-align:center}.failover-note{display:flex;align-items:center;gap:9px;margin-top:14px;color:#a9bdd8;font-size:12px}.failover-note i{width:8px;height:8px;border-radius:50%;background:#35d399;box-shadow:0 0 0 4px #35d39918}.devices{display:grid;gap:9px}.device-card{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:13px;border:1px solid #303b4b;border-radius:12px;background:#171d26}.device-card.revoked{opacity:.7}.device-copy{min-width:0}.device-copy strong,.device-copy small{display:block}.device-copy small{margin-top:3px;color:var(--muted);font-size:11px}.device-state{display:inline-block;margin-bottom:5px;color:#51d7aa;font-size:10px;font-weight:800;text-transform:uppercase}.revoked .device-state{color:#ff7485}.device-actions,.device-actions form{display:flex;align-items:center;gap:7px}.device-actions input{width:170px;border:1px solid #35445a;border-radius:8px;background:#10161f;color:var(--text);padding:8px 9px;font:inherit;font-size:12px}.mini.danger{border-color:#663541;color:#ff7d8c}@media(max-width:650px){.app-recommend,.device-card{align-items:stretch;flex-direction:column}.device-actions,.device-actions form{width:100%}.device-actions form{flex:1}.device-actions input{width:100%;min-width:0}.app-actions .button{flex:1}}\\n@media(max-width:600px){\\n .wrap{width:calc(100% - 20px);padding:12px 0 28px}\\n .hero,.block{padding:14px}\\n .button,.tab,.mini{min-height:44px}\\n .actions,.app-actions{gap:7px}\\n .stats{gap:8px}.stat{padding:10px}.stat strong{white-space:normal;overflow-wrap:anywhere}\\n .tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}\\n .tab{padding:7px 4px;text-align:center;justify-content:center}\\n .subscription-row,.config-row,.device-card{min-width:0}\\n .device-actions input{font-size:16px}\\n .qr-box,.app-recommend{gap:12px}\\n}\\n</style></head><body><main class=\\"wrap\\">\\n<div class=\\"top\\"><div class=\\"brand\\"><div class=\\"mark\\">WPO</div><span>WEB PANEL ONLINE</span></div><div class=\\"status ok\\"><i class=\\"dot\\"></i>Доступна</div></div>\\n<section class=\\"hero\\"><div class=\\"eyebrow\\">Ваша подписка</div><h1>WPO VPN</h1><p class=\\"subline\\">Все подключения и состояние доступа в одном месте.</p>\\n<div class=\\"actions\\"><button class=\\"button\\" data-copy-sub>Скопировать ссылку</button><button class=\\"button secondary\\" data-open-tab=\\"subscription\\">Показать QR</button><button class=\\"button secondary\\" onclick=\\"location.reload()\\">Обновить данные</button></div>\\n<div class=\\"stats\\"><div class=\\"stat\\"><span>Использовано</span><strong>0 Б</strong></div><div class=\\"stat\\"><span>Получено</span><strong>↓ 0 Б</strong></div><div class=\\"stat\\"><span>Отправлено</span><strong>↑ 0 Б</strong></div><div class=\\"stat\\"><span>Устройства</span><strong>Общий профиль</strong></div><div class=\\"stat\\"><span>Срок действия</span><strong>Без срока</strong></div><div class=\\"stat\\"><span>Лимит трафика</span><strong>Без лимита</strong></div></div></section>\\n<nav class=\\"tabs\\" role=\\"tablist\\"><button class=\\"tab active\\" data-tab=\\"overview\\">Обзор</button><button class=\\"tab\\" data-tab=\\"subscription\\">Подписка</button><button class=\\"tab\\" data-tab=\\"configs\\">Конфиги</button></nav>\\n<section class=\\"panel active\\" data-panel=\\"overview\\"><div class=\\"layout\\"><section class=\\"block\\"><h2>Доступные подключения</h2><div class=\\"connections\\"><div class=\\"empty\\">В подписке пока нет доступных подключений.</div></div></section>\\n<aside class=\\"block\\"><h2>Информация</h2><div class=\\"details\\"><div class=\\"row\\"><span>Создана</span><strong>Нет данных</strong></div><div class=\\"row\\"><span>Последняя активность</span><strong>Ещё не использовалась</strong></div><div class=\\"row\\"><span>Режим устройств</span><strong>Без привязки к устройству</strong></div><div class=\\"row\\"><span>Сервер</span><strong>example.com</strong></div></div></aside></div></section>\\n<section class=\\"panel\\" data-panel=\\"subscription\\"><div class=\\"block\\" style=\\"margin-top:18px\\"><h2>Ссылка подписки</h2><div class=\\"subscription-row\\"><div class=\\"sub-icon\\">SUB</div><div class=\\"sub-value\\"><strong>Подписка</strong><code>https://example.com/sub/demo</code></div><button class=\\"button secondary\\" data-copy-sub>Копировать</button></div><div class=\\"qr-box\\"><div class=\\"qr-empty\\">QR</div><div class=\\"qr-copy\\"><h3>Сканируйте телефоном</h3><p>Откройте сканер QR-кода в VPN-приложении, чтобы добавить подписку без ручного копирования.</p></div></div><div class=\\"app-recommend\\"><div><strong id=\\"app-title\\">Добавить в Happ</strong><span id=\\"app-hint\\">Подходящая версия будет определена по вашему устройству.</span></div><div class=\\"app-actions\\"><a class=\\"button button-link\\" href=\\"happ://add/https://example.com/sub/demo\\">Открыть в Happ</a><a class=\\"button secondary button-link\\" href=\\"https://happ.info/\\" target=\\"_blank\\" rel=\\"noopener\\">Скачать приложение</a></div></div></div></section>\\n<section class=\\"panel\\" data-panel=\\"configs\\"><div class=\\"block\\" style=\\"margin-top:18px\\"><h2>Конфиги в подписке</h2><div class=\\"config-list\\"><div class=\\"empty\\">В подписке пока нет доступных конфигов.</div></div></div></section>\\n\\n<div class=\\"notice\\"><strong>Как подключиться</strong><p>Скопируйте ссылку и добавьте её в приложение как подписку. </p></div>\\n<div class=\\"foot\\">WEB PANEL ONLINE</div>\\n<div class=\\"qr-modal\\" id=\\"config-qr-modal\\" hidden><div class=\\"qr-dialog\\"><button class=\\"modal-close\\" type=\\"button\\" aria-label=\\"Закрыть\\">×</button><h3 id=\\"config-qr-title\\">QR конфигурации</h3><img id=\\"config-qr-image\\" alt=\\"QR-код конфигурации\\"><p>Отсканируйте код в VPN-приложении.</p></div></div>\\n</main></body></html>";\n/* \n                                 Apache License\n                           Version 2.0, January 2004\n                        http://www.apache.org/licenses/\n\n   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\n\n   1. Definitions.\n\n      "License" shall mean the terms and conditions for use, reproduction,\n      and distribution as defined by Sections 1 through 9 of this document.\n\n      "Licensor" shall mean the copyright owner or entity authorized by\n      the copyright owner that is granting the License.\n\n      "Legal Entity" shall mean the union of the acting entity and all\n      other entities that control, are controlled by, or are under common\n      control with that entity. For the purposes of this definition,\n      "control" means (i) the power, direct or indirect, to cause the\n      direction or management of such entity, whether by contract or\n      otherwise, or (ii) ownership of fifty percent (50%) or more of the\n      outstanding shares, or (iii) beneficial ownership of such entity.\n\n      "You" (or "Your") shall mean an individual or Legal Entity\n      exercising permissions granted by this License.\n\n      "Source" form shall mean the preferred form for making modifications,\n      including but not limited to software source code, documentation\n      source, and configuration files.\n\n      "Object" form shall mean any form resulting from mechanical\n      transformation or translation of a Source form, including but\n      not limited to compiled object code, generated documentation,\n      and conversions to other media types.\n\n      "Work" shall mean the work of authorship, whether in Source or\n      Object form, made available under the License, as indicated by a\n      copyright notice that is included in or attached to the work\n      (an example is provided in the Appendix below).\n\n      "Derivative Works" shall mean any work, whether in Source or Object\n      form, that is based on (or derived from) the Work and for which the\n      editorial revisions, annotations, elaborations, or other modifications\n      represent, as a whole, an original work of authorship. For the purposes\n      of this License, Derivative Works shall not include works that remain\n      separable from, or merely link (or bind by name) to the interfaces of,\n      the Work and Derivative Works thereof.\n\n      "Contribution" shall mean any work of authorship, including\n      the original version of the Work and any modifications or additions\n      to that Work or Derivative Works thereof, that is intentionally\n      submitted to Licensor for inclusion in the Work by the copyright owner\n      or by an individual or Legal Entity authorized to submit on behalf of\n      the copyright owner. For the purposes of this definition, "submitted"\n      means any form of electronic, verbal, or written communication sent\n      to the Licensor or its representatives, including but not limited to\n      communication on electronic mailing lists, source code control systems,\n      and issue tracking systems that are managed by, or on behalf of, the\n      Licensor for the purpose of discussing and improving the Work, but\n      excluding communication that is conspicuously marked or otherwise\n      designated in writing by the copyright owner as "Not a Contribution."\n\n      "Contributor" shall mean Licensor and any individual or Legal Entity\n      on behalf of whom a Contribution has been received by Licensor and\n      subsequently incorporated within the Work.\n\n   2. Grant of Copyright License. Subject to the terms and conditions of\n      this License, each Contributor hereby grants to You a perpetual,\n      worldwide, non-exclusive, no-charge, royalty-free, irrevocable\n      copyright license to reproduce, prepare Derivative Works of,\n      publicly display, publicly perform, sublicense, and distribute the\n      Work and such Derivative Works in Source or Object form.\n\n   3. Grant of Patent License. Subject to the terms and conditions of\n      this License, each Contributor hereby grants to You a perpetual,\n      worldwide, non-exclusive, no-charge, royalty-free, irrevocable\n      (except as stated in this section) patent license to make, have made,\n      use, offer to sell, sell, import, and otherwise transfer the Work,\n      where such license applies only to those patent claims licensable\n      by such Contributor that are necessarily infringed by their\n      Contribution(s) alone or by combination of their Contribution(s)\n      with the Work to which such Contribution(s) was submitted. If You\n      institute patent litigation against any entity (including a\n      cross-claim or counterclaim in a lawsuit) alleging that the Work\n      or a Contribution incorporated within the Work constitutes direct\n      or contributory patent infringement, then any patent licenses\n      granted to You under this License for that Work shall terminate\n      as of the date such litigation is filed.\n\n   4. Redistribution. You may reproduce and distribute copies of the\n      Work or Derivative Works thereof in any medium, with or without\n      modifications, and in Source or Object form, provided that You\n      meet the following conditions:\n\n      (a) You must give any other recipients of the Work or\n          Derivative Works a copy of this License; and\n\n      (b) You must cause any modified files to carry prominent notices\n          stating that You changed the files; and\n\n      (c) You must retain, in the Source form of any Derivative Works\n          that You distribute, all copyright, patent, trademark, and\n          attribution notices from the Source form of the Work,\n          excluding those notices that do not pertain to any part of\n          the Derivative Works; and\n\n      (d) If the Work includes a "NOTICE" text file as part of its\n          distribution, then any Derivative Works that You distribute must\n          include a readable copy of the attribution notices contained\n          within such NOTICE file, excluding those notices that do not\n          pertain to any part of the Derivative Works, in at least one\n          of the following places: within a NOTICE text file distributed\n          as part of the Derivative Works; within the Source form or\n          documentation, if provided along with the Derivative Works; or,\n          within a display generated by the Derivative Works, if and\n          wherever such third-party notices normally appear. The contents\n          of the NOTICE file are for informational purposes only and\n          do not modify the License. You may add Your own attribution\n          notices within Derivative Works that You distribute, alongside\n          or as an addendum to the NOTICE text from the Work, provided\n          that such additional attribution notices cannot be construed\n          as modifying the License.\n\n      You may add Your own copyright statement to Your modifications and\n      may provide additional or different license terms and conditions\n      for use, reproduction, or distribution of Your modifications, or\n      for any such Derivative Works as a whole, provided Your use,\n      reproduction, and distribution of the Work otherwise complies with\n      the conditions stated in this License.\n\n   5. Submission of Contributions. Unless You explicitly state otherwise,\n      any Contribution intentionally submitted for inclusion in the Work\n      by You to the Licensor shall be under the terms and conditions of\n      this License, without any additional terms or conditions.\n      Notwithstanding the above, nothing herein shall supersede or modify\n      the terms of any separate license agreement you may have executed\n      with Licensor regarding such Contributions.\n\n   6. Trademarks. This License does not grant permission to use the trade\n      names, trademarks, service marks, or product names of the Licensor,\n      except as required for reasonable and customary use in describing the\n      origin of the Work and reproducing the content of the NOTICE file.\n\n   7. Disclaimer of Warranty. Unless required by applicable law or\n      agreed to in writing, Licensor provides the Work (and each\n      Contributor provides its Contributions) on an "AS IS" BASIS,\n      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or\n      implied, including, without limitation, any warranties or conditions\n      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A\n      PARTICULAR PURPOSE. You are solely responsible for determining the\n      appropriateness of using or redistributing the Work and assume any\n      risks associated with Your exercise of permissions under this License.\n\n   8. Limitation of Liability. In no event and under no legal theory,\n      whether in tort (including negligence), contract, or otherwise,\n      unless required by applicable law (such as deliberate and grossly\n      negligent acts) or agreed to in writing, shall any Contributor be\n      liable to You for damages, including any direct, indirect, special,\n      incidental, or consequential damages of any character arising as a\n      result of this License or out of the use or inability to use the\n      Work (including but not limited to damages for loss of goodwill,\n      work stoppage, computer failure or malfunction, or any and all\n      other commercial damages or losses), even if such Contributor\n      has been advised of the possibility of such damages.\n\n   9. Accepting Warranty or Additional Liability. While redistributing\n      the Work or Derivative Works thereof, You may choose to offer,\n      and charge a fee for, acceptance of support, warranty, indemnity,\n      or other liability obligations and/or rights consistent with this\n      License. However, in accepting such obligations, You may act only\n      on Your own behalf and on Your sole responsibility, not on behalf\n      of any other Contributor, and only if You agree to indemnify,\n      defend, and hold each Contributor harmless for any liability\n      incurred by, or claims asserted against, such Contributor by reason\n      of your accepting any such warranty or additional liability.\n\n   END OF TERMS AND CONDITIONS\n\n   APPENDIX: How to apply the Apache License to your work.\n\n      To apply the Apache License to your work, attach the following\n      boilerplate notice, with the fields enclosed by brackets "[]"\n      replaced with your own identifying information. (Don\'t include\n      the brackets!)  The text should be enclosed in the appropriate\n      comment syntax for the file format. We also recommend that a\n      file or class name and description of purpose be included on the\n      same "printed page" as the copyright notice for easier\n      identification within third-party archives.\n\n   Copyright [yyyy] [name of copyright owner]\n\n   Licensed under the Apache License, Version 2.0 (the "License");\n   you may not use this file except in compliance with the License.\n   You may obtain a copy of the License at\n\n       http://www.apache.org/licenses/LICENSE-2.0\n\n   Unless required by applicable law or agreed to in writing, software\n   distributed under the License is distributed on an "AS IS" BASIS,\n   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.\n   See the License for the specific language governing permissions and\n   limitations under the License.\n\n==============================================================\nThis product also include the following software:\n==============================================================\n\n QRCode for JavaScript\n\n Copyright (c) 2009 Kazuhiko Arase\n\n URL: http://www.d-project.com/\n\n Licensed under the MIT license:\n   http://www.opensource.org/licenses/mit-license.php\n\n The word "QR Code" is registered trademark of \n DENSO WAVE INCORPORATED\n   http://www.denso-wave.com/qrcode/faqpatent-e.html\n\nLocated in ./vendor/QRCode\n- project has been modified to work in Node and some refactoring was done for code cleanup\n */\nconst QRModules={"QR8bitByte":function(module,exports,require){\nvar QRMode = require(\'./QRMode\');\n\nfunction QR8bitByte(data) {\n\tthis.mode = QRMode.MODE_8BIT_BYTE;\n\tthis.data = data;\n}\n\nQR8bitByte.prototype = {\n\n\tgetLength : function() {\n\t\treturn this.data.length;\n\t},\n\t\n\twrite : function(buffer) {\n\t\tfor (var i = 0; i < this.data.length; i++) {\n\t\t\t// not JIS ...\n\t\t\tbuffer.put(this.data.charCodeAt(i), 8);\n\t\t}\n\t}\n};\n\nmodule.exports = QR8bitByte;\n\n},"QRBitBuffer":function(module,exports,require){\nfunction QRBitBuffer() {\n\tthis.buffer = [];\n\tthis.length = 0;\n}\n\nQRBitBuffer.prototype = {\n\n\tget : function(index) {\n\t\tvar bufIndex = Math.floor(index / 8);\n\t\treturn ( (this.buffer[bufIndex] >>> (7 - index % 8) ) & 1) == 1;\n\t},\n\t\n\tput : function(num, length) {\n\t\tfor (var i = 0; i < length; i++) {\n\t\t\tthis.putBit( ( (num >>> (length - i - 1) ) & 1) == 1);\n\t\t}\n\t},\n\t\n\tgetLengthInBits : function() {\n\t\treturn this.length;\n\t},\n\t\n\tputBit : function(bit) {\n\t\n\t\tvar bufIndex = Math.floor(this.length / 8);\n\t\tif (this.buffer.length <= bufIndex) {\n\t\t\tthis.buffer.push(0);\n\t\t}\n\t\n\t\tif (bit) {\n\t\t\tthis.buffer[bufIndex] |= (0x80 >>> (this.length % 8) );\n\t\t}\n\t\n\t\tthis.length++;\n\t}\n};\n\nmodule.exports = QRBitBuffer;\n\n},"QRErrorCorrectLevel":function(module,exports,require){\nmodule.exports = {\n\tL : 1,\n\tM : 0,\n\tQ : 3,\n\tH : 2\n};\n\n\n},"QRMaskPattern":function(module,exports,require){\nmodule.exports = {\n\tPATTERN000 : 0,\n\tPATTERN001 : 1,\n\tPATTERN010 : 2,\n\tPATTERN011 : 3,\n\tPATTERN100 : 4,\n\tPATTERN101 : 5,\n\tPATTERN110 : 6,\n\tPATTERN111 : 7\n};\n\n},"QRMath":function(module,exports,require){\nvar QRMath = {\n\n\tglog : function(n) {\n\t\n\t\tif (n < 1) {\n\t\t\tthrow new Error("glog(" + n + ")");\n\t\t}\n\t\t\n\t\treturn QRMath.LOG_TABLE[n];\n\t},\n\t\n\tgexp : function(n) {\n\t\n\t\twhile (n < 0) {\n\t\t\tn += 255;\n\t\t}\n\t\n\t\twhile (n >= 256) {\n\t\t\tn -= 255;\n\t\t}\n\t\n\t\treturn QRMath.EXP_TABLE[n];\n\t},\n\t\n\tEXP_TABLE : new Array(256),\n\t\n\tLOG_TABLE : new Array(256)\n\n};\n\t\nfor (var i = 0; i < 8; i++) {\n\tQRMath.EXP_TABLE[i] = 1 << i;\n}\nfor (var i = 8; i < 256; i++) {\n\tQRMath.EXP_TABLE[i] = QRMath.EXP_TABLE[i - 4]\n\t\t^ QRMath.EXP_TABLE[i - 5]\n\t\t^ QRMath.EXP_TABLE[i - 6]\n\t\t^ QRMath.EXP_TABLE[i - 8];\n}\nfor (var i = 0; i < 255; i++) {\n\tQRMath.LOG_TABLE[QRMath.EXP_TABLE[i] ] = i;\n}\n\nmodule.exports = QRMath;\n\n},"QRMode":function(module,exports,require){\nmodule.exports = {\n    MODE_NUMBER :       1 << 0,\n    MODE_ALPHA_NUM :    1 << 1,\n    MODE_8BIT_BYTE :    1 << 2,\n    MODE_KANJI :        1 << 3\n};\n\n},"QRPolynomial":function(module,exports,require){\nvar QRMath = require(\'./QRMath\');\n\nfunction QRPolynomial(num, shift) {\n\tif (num.length === undefined) {\n\t\tthrow new Error(num.length + "/" + shift);\n\t}\n\n\tvar offset = 0;\n\n\twhile (offset < num.length && num[offset] === 0) {\n\t\toffset++;\n\t}\n\n\tthis.num = new Array(num.length - offset + shift);\n\tfor (var i = 0; i < num.length - offset; i++) {\n\t\tthis.num[i] = num[i + offset];\n\t}\n}\n\nQRPolynomial.prototype = {\n\n\tget : function(index) {\n\t\treturn this.num[index];\n\t},\n\t\n\tgetLength : function() {\n\t\treturn this.num.length;\n\t},\n\t\n\tmultiply : function(e) {\n\t\n\t\tvar num = new Array(this.getLength() + e.getLength() - 1);\n\t\n\t\tfor (var i = 0; i < this.getLength(); i++) {\n\t\t\tfor (var j = 0; j < e.getLength(); j++) {\n\t\t\t\tnum[i + j] ^= QRMath.gexp(QRMath.glog(this.get(i) ) + QRMath.glog(e.get(j) ) );\n\t\t\t}\n\t\t}\n\t\n\t\treturn new QRPolynomial(num, 0);\n\t},\n\t\n\tmod : function(e) {\n\t\n\t\tif (this.getLength() - e.getLength() < 0) {\n\t\t\treturn this;\n\t\t}\n\t\n\t\tvar ratio = QRMath.glog(this.get(0) ) - QRMath.glog(e.get(0) );\n\t\n\t\tvar num = new Array(this.getLength() );\n\t\t\n\t\tfor (var i = 0; i < this.getLength(); i++) {\n\t\t\tnum[i] = this.get(i);\n\t\t}\n\t\t\n\t\tfor (var x = 0; x < e.getLength(); x++) {\n\t\t\tnum[x] ^= QRMath.gexp(QRMath.glog(e.get(x) ) + ratio);\n\t\t}\n\t\n\t\t// recursive call\n\t\treturn new QRPolynomial(num, 0).mod(e);\n\t}\n};\n\nmodule.exports = QRPolynomial;\n\n},"QRRSBlock":function(module,exports,require){\nvar QRErrorCorrectLevel = require(\'./QRErrorCorrectLevel\');\n\nfunction QRRSBlock(totalCount, dataCount) {\n\tthis.totalCount = totalCount;\n\tthis.dataCount  = dataCount;\n}\n\nQRRSBlock.RS_BLOCK_TABLE = [\n\n\t// L\n\t// M\n\t// Q\n\t// H\n\n\t// 1\n\t[1, 26, 19],\n\t[1, 26, 16],\n\t[1, 26, 13],\n\t[1, 26, 9],\n\t\n\t// 2\n\t[1, 44, 34],\n\t[1, 44, 28],\n\t[1, 44, 22],\n\t[1, 44, 16],\n\n\t// 3\n\t[1, 70, 55],\n\t[1, 70, 44],\n\t[2, 35, 17],\n\t[2, 35, 13],\n\n\t// 4\t\t\n\t[1, 100, 80],\n\t[2, 50, 32],\n\t[2, 50, 24],\n\t[4, 25, 9],\n\t\n\t// 5\n\t[1, 134, 108],\n\t[2, 67, 43],\n\t[2, 33, 15, 2, 34, 16],\n\t[2, 33, 11, 2, 34, 12],\n\t\n\t// 6\n\t[2, 86, 68],\n\t[4, 43, 27],\n\t[4, 43, 19],\n\t[4, 43, 15],\n\t\n\t// 7\t\t\n\t[2, 98, 78],\n\t[4, 49, 31],\n\t[2, 32, 14, 4, 33, 15],\n\t[4, 39, 13, 1, 40, 14],\n\t\n\t// 8\n\t[2, 121, 97],\n\t[2, 60, 38, 2, 61, 39],\n\t[4, 40, 18, 2, 41, 19],\n\t[4, 40, 14, 2, 41, 15],\n\t\n\t// 9\n\t[2, 146, 116],\n\t[3, 58, 36, 2, 59, 37],\n\t[4, 36, 16, 4, 37, 17],\n\t[4, 36, 12, 4, 37, 13],\n\t\n\t// 10\t\t\n\t[2, 86, 68, 2, 87, 69],\n\t[4, 69, 43, 1, 70, 44],\n\t[6, 43, 19, 2, 44, 20],\n\t[6, 43, 15, 2, 44, 16],\n\n\t// 11\n\t[4, 101, 81],\n\t[1, 80, 50, 4, 81, 51],\n\t[4, 50, 22, 4, 51, 23],\n\t[3, 36, 12, 8, 37, 13],\n\n\t// 12\n\t[2, 116, 92, 2, 117, 93],\n\t[6, 58, 36, 2, 59, 37],\n\t[4, 46, 20, 6, 47, 21],\n\t[7, 42, 14, 4, 43, 15],\n\n\t// 13\n\t[4, 133, 107],\n\t[8, 59, 37, 1, 60, 38],\n\t[8, 44, 20, 4, 45, 21],\n\t[12, 33, 11, 4, 34, 12],\n\n\t// 14\n\t[3, 145, 115, 1, 146, 116],\n\t[4, 64, 40, 5, 65, 41],\n\t[11, 36, 16, 5, 37, 17],\n\t[11, 36, 12, 5, 37, 13],\n\n\t// 15\n\t[5, 109, 87, 1, 110, 88],\n\t[5, 65, 41, 5, 66, 42],\n\t[5, 54, 24, 7, 55, 25],\n\t[11, 36, 12],\n\n\t// 16\n\t[5, 122, 98, 1, 123, 99],\n\t[7, 73, 45, 3, 74, 46],\n\t[15, 43, 19, 2, 44, 20],\n\t[3, 45, 15, 13, 46, 16],\n\n\t// 17\n\t[1, 135, 107, 5, 136, 108],\n\t[10, 74, 46, 1, 75, 47],\n\t[1, 50, 22, 15, 51, 23],\n\t[2, 42, 14, 17, 43, 15],\n\n\t// 18\n\t[5, 150, 120, 1, 151, 121],\n\t[9, 69, 43, 4, 70, 44],\n\t[17, 50, 22, 1, 51, 23],\n\t[2, 42, 14, 19, 43, 15],\n\n\t// 19\n\t[3, 141, 113, 4, 142, 114],\n\t[3, 70, 44, 11, 71, 45],\n\t[17, 47, 21, 4, 48, 22],\n\t[9, 39, 13, 16, 40, 14],\n\n\t// 20\n\t[3, 135, 107, 5, 136, 108],\n\t[3, 67, 41, 13, 68, 42],\n\t[15, 54, 24, 5, 55, 25],\n\t[15, 43, 15, 10, 44, 16],\n\n\t// 21\n\t[4, 144, 116, 4, 145, 117],\n\t[17, 68, 42],\n\t[17, 50, 22, 6, 51, 23],\n\t[19, 46, 16, 6, 47, 17],\n\n\t// 22\n\t[2, 139, 111, 7, 140, 112],\n\t[17, 74, 46],\n\t[7, 54, 24, 16, 55, 25],\n\t[34, 37, 13],\n\n\t// 23\n\t[4, 151, 121, 5, 152, 122],\n\t[4, 75, 47, 14, 76, 48],\n\t[11, 54, 24, 14, 55, 25],\n\t[16, 45, 15, 14, 46, 16],\n\n\t// 24\n\t[6, 147, 117, 4, 148, 118],\n\t[6, 73, 45, 14, 74, 46],\n\t[11, 54, 24, 16, 55, 25],\n\t[30, 46, 16, 2, 47, 17],\n\n\t// 25\n\t[8, 132, 106, 4, 133, 107],\n\t[8, 75, 47, 13, 76, 48],\n\t[7, 54, 24, 22, 55, 25],\n\t[22, 45, 15, 13, 46, 16],\n\n\t// 26\n\t[10, 142, 114, 2, 143, 115],\n\t[19, 74, 46, 4, 75, 47],\n\t[28, 50, 22, 6, 51, 23],\n\t[33, 46, 16, 4, 47, 17],\n\n\t// 27\n\t[8, 152, 122, 4, 153, 123],\n\t[22, 73, 45, 3, 74, 46],\n\t[8, 53, 23, 26, 54, 24],\n\t[12, 45, 15, 28, 46, 16],\n\n\t// 28\n\t[3, 147, 117, 10, 148, 118],\n\t[3, 73, 45, 23, 74, 46],\n\t[4, 54, 24, 31, 55, 25],\n\t[11, 45, 15, 31, 46, 16],\n\n\t// 29\n\t[7, 146, 116, 7, 147, 117],\n\t[21, 73, 45, 7, 74, 46],\n\t[1, 53, 23, 37, 54, 24],\n\t[19, 45, 15, 26, 46, 16],\n\n\t// 30\n\t[5, 145, 115, 10, 146, 116],\n\t[19, 75, 47, 10, 76, 48],\n\t[15, 54, 24, 25, 55, 25],\n\t[23, 45, 15, 25, 46, 16],\n\n\t// 31\n\t[13, 145, 115, 3, 146, 116],\n\t[2, 74, 46, 29, 75, 47],\n\t[42, 54, 24, 1, 55, 25],\n\t[23, 45, 15, 28, 46, 16],\n\n\t// 32\n\t[17, 145, 115],\n\t[10, 74, 46, 23, 75, 47],\n\t[10, 54, 24, 35, 55, 25],\n\t[19, 45, 15, 35, 46, 16],\n\n\t// 33\n\t[17, 145, 115, 1, 146, 116],\n\t[14, 74, 46, 21, 75, 47],\n\t[29, 54, 24, 19, 55, 25],\n\t[11, 45, 15, 46, 46, 16],\n\n\t// 34\n\t[13, 145, 115, 6, 146, 116],\n\t[14, 74, 46, 23, 75, 47],\n\t[44, 54, 24, 7, 55, 25],\n\t[59, 46, 16, 1, 47, 17],\n\n\t// 35\n\t[12, 151, 121, 7, 152, 122],\n\t[12, 75, 47, 26, 76, 48],\n\t[39, 54, 24, 14, 55, 25],\n\t[22, 45, 15, 41, 46, 16],\n\n\t// 36\n\t[6, 151, 121, 14, 152, 122],\n\t[6, 75, 47, 34, 76, 48],\n\t[46, 54, 24, 10, 55, 25],\n\t[2, 45, 15, 64, 46, 16],\n\n\t// 37\n\t[17, 152, 122, 4, 153, 123],\n\t[29, 74, 46, 14, 75, 47],\n\t[49, 54, 24, 10, 55, 25],\n\t[24, 45, 15, 46, 46, 16],\n\n\t// 38\n\t[4, 152, 122, 18, 153, 123],\n\t[13, 74, 46, 32, 75, 47],\n\t[48, 54, 24, 14, 55, 25],\n\t[42, 45, 15, 32, 46, 16],\n\n\t// 39\n\t[20, 147, 117, 4, 148, 118],\n\t[40, 75, 47, 7, 76, 48],\n\t[43, 54, 24, 22, 55, 25],\n\t[10, 45, 15, 67, 46, 16],\n\n\t// 40\n\t[19, 148, 118, 6, 149, 119],\n\t[18, 75, 47, 31, 76, 48],\n\t[34, 54, 24, 34, 55, 25],\n\t[20, 45, 15, 61, 46, 16]\n];\n\nQRRSBlock.getRSBlocks = function(typeNumber, errorCorrectLevel) {\n\t\n\tvar rsBlock = QRRSBlock.getRsBlockTable(typeNumber, errorCorrectLevel);\n\t\n\tif (rsBlock === undefined) {\n\t\tthrow new Error("bad rs block @ typeNumber:" + typeNumber + "/errorCorrectLevel:" + errorCorrectLevel);\n\t}\n\n\tvar length = rsBlock.length / 3;\n\t\n\tvar list = [];\n\t\n\tfor (var i = 0; i < length; i++) {\n\n\t\tvar count = rsBlock[i * 3 + 0];\n\t\tvar totalCount = rsBlock[i * 3 + 1];\n\t\tvar dataCount  = rsBlock[i * 3 + 2];\n\n\t\tfor (var j = 0; j < count; j++) {\n\t\t\tlist.push(new QRRSBlock(totalCount, dataCount) );\t\n\t\t}\n\t}\n\t\n\treturn list;\n};\n\nQRRSBlock.getRsBlockTable = function(typeNumber, errorCorrectLevel) {\n\n\tswitch(errorCorrectLevel) {\n\tcase QRErrorCorrectLevel.L :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 0];\n\tcase QRErrorCorrectLevel.M :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 1];\n\tcase QRErrorCorrectLevel.Q :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 2];\n\tcase QRErrorCorrectLevel.H :\n\t\treturn QRRSBlock.RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 3];\n\tdefault :\n\t\treturn undefined;\n\t}\n};\n\nmodule.exports = QRRSBlock;\n\n},"QRUtil":function(module,exports,require){\nvar QRMode = require(\'./QRMode\');\nvar QRPolynomial = require(\'./QRPolynomial\');\nvar QRMath = require(\'./QRMath\');\nvar QRMaskPattern = require(\'./QRMaskPattern\');\n\nvar QRUtil = {\n\n    PATTERN_POSITION_TABLE : [\n        [],\n        [6, 18],\n        [6, 22],\n        [6, 26],\n        [6, 30],\n        [6, 34],\n        [6, 22, 38],\n        [6, 24, 42],\n        [6, 26, 46],\n        [6, 28, 50],\n        [6, 30, 54],        \n        [6, 32, 58],\n        [6, 34, 62],\n        [6, 26, 46, 66],\n        [6, 26, 48, 70],\n        [6, 26, 50, 74],\n        [6, 30, 54, 78],\n        [6, 30, 56, 82],\n        [6, 30, 58, 86],\n        [6, 34, 62, 90],\n        [6, 28, 50, 72, 94],\n        [6, 26, 50, 74, 98],\n        [6, 30, 54, 78, 102],\n        [6, 28, 54, 80, 106],\n        [6, 32, 58, 84, 110],\n        [6, 30, 58, 86, 114],\n        [6, 34, 62, 90, 118],\n        [6, 26, 50, 74, 98, 122],\n        [6, 30, 54, 78, 102, 126],\n        [6, 26, 52, 78, 104, 130],\n        [6, 30, 56, 82, 108, 134],\n        [6, 34, 60, 86, 112, 138],\n        [6, 30, 58, 86, 114, 142],\n        [6, 34, 62, 90, 118, 146],\n        [6, 30, 54, 78, 102, 126, 150],\n        [6, 24, 50, 76, 102, 128, 154],\n        [6, 28, 54, 80, 106, 132, 158],\n        [6, 32, 58, 84, 110, 136, 162],\n        [6, 26, 54, 82, 110, 138, 166],\n        [6, 30, 58, 86, 114, 142, 170]\n    ],\n\n    G15 : (1 << 10) | (1 << 8) | (1 << 5) | (1 << 4) | (1 << 2) | (1 << 1) | (1 << 0),\n    G18 : (1 << 12) | (1 << 11) | (1 << 10) | (1 << 9) | (1 << 8) | (1 << 5) | (1 << 2) | (1 << 0),\n    G15_MASK : (1 << 14) | (1 << 12) | (1 << 10)    | (1 << 4) | (1 << 1),\n\n    getBCHTypeInfo : function(data) {\n        var d = data << 10;\n        while (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G15) >= 0) {\n            d ^= (QRUtil.G15 << (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G15) ) );    \n        }\n        return ( (data << 10) | d) ^ QRUtil.G15_MASK;\n    },\n\n    getBCHTypeNumber : function(data) {\n        var d = data << 12;\n        while (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G18) >= 0) {\n            d ^= (QRUtil.G18 << (QRUtil.getBCHDigit(d) - QRUtil.getBCHDigit(QRUtil.G18) ) );    \n        }\n        return (data << 12) | d;\n    },\n\n    getBCHDigit : function(data) {\n\n        var digit = 0;\n\n        while (data !== 0) {\n            digit++;\n            data >>>= 1;\n        }\n\n        return digit;\n    },\n\n    getPatternPosition : function(typeNumber) {\n        return QRUtil.PATTERN_POSITION_TABLE[typeNumber - 1];\n    },\n\n    getMask : function(maskPattern, i, j) {\n        \n        switch (maskPattern) {\n            \n        case QRMaskPattern.PATTERN000 : return (i + j) % 2 === 0;\n        case QRMaskPattern.PATTERN001 : return i % 2 === 0;\n        case QRMaskPattern.PATTERN010 : return j % 3 === 0;\n        case QRMaskPattern.PATTERN011 : return (i + j) % 3 === 0;\n        case QRMaskPattern.PATTERN100 : return (Math.floor(i / 2) + Math.floor(j / 3) ) % 2 === 0;\n        case QRMaskPattern.PATTERN101 : return (i * j) % 2 + (i * j) % 3 === 0;\n        case QRMaskPattern.PATTERN110 : return ( (i * j) % 2 + (i * j) % 3) % 2 === 0;\n        case QRMaskPattern.PATTERN111 : return ( (i * j) % 3 + (i + j) % 2) % 2 === 0;\n\n        default :\n            throw new Error("bad maskPattern:" + maskPattern);\n        }\n    },\n\n    getErrorCorrectPolynomial : function(errorCorrectLength) {\n\n        var a = new QRPolynomial([1], 0);\n\n        for (var i = 0; i < errorCorrectLength; i++) {\n            a = a.multiply(new QRPolynomial([1, QRMath.gexp(i)], 0) );\n        }\n\n        return a;\n    },\n\n    getLengthInBits : function(mode, type) {\n\n        if (1 <= type && type < 10) {\n\n            // 1 - 9\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 10;\n            case QRMode.MODE_ALPHA_NUM  : return 9;\n            case QRMode.MODE_8BIT_BYTE  : return 8;\n            case QRMode.MODE_KANJI      : return 8;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else if (type < 27) {\n\n            // 10 - 26\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 12;\n            case QRMode.MODE_ALPHA_NUM  : return 11;\n            case QRMode.MODE_8BIT_BYTE  : return 16;\n            case QRMode.MODE_KANJI      : return 10;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else if (type < 41) {\n\n            // 27 - 40\n\n            switch(mode) {\n            case QRMode.MODE_NUMBER     : return 14;\n            case QRMode.MODE_ALPHA_NUM  : return 13;\n            case QRMode.MODE_8BIT_BYTE  : return 16;\n            case QRMode.MODE_KANJI      : return 12;\n            default :\n                throw new Error("mode:" + mode);\n            }\n\n        } else {\n            throw new Error("type:" + type);\n        }\n    },\n\n    getLostPoint : function(qrCode) {\n        \n        var moduleCount = qrCode.getModuleCount();\n        var lostPoint = 0;\n        var row = 0; \n        var col = 0;\n\n        \n        // LEVEL1\n        \n        for (row = 0; row < moduleCount; row++) {\n\n            for (col = 0; col < moduleCount; col++) {\n\n                var sameCount = 0;\n                var dark = qrCode.isDark(row, col);\n\n                for (var r = -1; r <= 1; r++) {\n\n                    if (row + r < 0 || moduleCount <= row + r) {\n                        continue;\n                    }\n\n                    for (var c = -1; c <= 1; c++) {\n\n                        if (col + c < 0 || moduleCount <= col + c) {\n                            continue;\n                        }\n\n                        if (r === 0 && c === 0) {\n                            continue;\n                        }\n\n                        if (dark === qrCode.isDark(row + r, col + c) ) {\n                            sameCount++;\n                        }\n                    }\n                }\n\n                if (sameCount > 5) {\n                    lostPoint += (3 + sameCount - 5);\n                }\n            }\n        }\n\n        // LEVEL2\n\n        for (row = 0; row < moduleCount - 1; row++) {\n            for (col = 0; col < moduleCount - 1; col++) {\n                var count = 0;\n                if (qrCode.isDark(row,     col    ) ) count++;\n                if (qrCode.isDark(row + 1, col    ) ) count++;\n                if (qrCode.isDark(row,     col + 1) ) count++;\n                if (qrCode.isDark(row + 1, col + 1) ) count++;\n                if (count === 0 || count === 4) {\n                    lostPoint += 3;\n                }\n            }\n        }\n\n        // LEVEL3\n\n        for (row = 0; row < moduleCount; row++) {\n            for (col = 0; col < moduleCount - 6; col++) {\n                if (qrCode.isDark(row, col) && \n                        !qrCode.isDark(row, col + 1) && \n                         qrCode.isDark(row, col + 2) && \n                         qrCode.isDark(row, col + 3) && \n                         qrCode.isDark(row, col + 4) && \n                        !qrCode.isDark(row, col + 5) && \n                         qrCode.isDark(row, col + 6) ) {\n                    lostPoint += 40;\n                }\n            }\n        }\n\n        for (col = 0; col < moduleCount; col++) {\n            for (row = 0; row < moduleCount - 6; row++) {\n                if (qrCode.isDark(row, col) &&\n                        !qrCode.isDark(row + 1, col) &&\n                         qrCode.isDark(row + 2, col) &&\n                         qrCode.isDark(row + 3, col) &&\n                         qrCode.isDark(row + 4, col) &&\n                        !qrCode.isDark(row + 5, col) &&\n                         qrCode.isDark(row + 6, col) ) {\n                    lostPoint += 40;\n                }\n            }\n        }\n\n        // LEVEL4\n        \n        var darkCount = 0;\n\n        for (col = 0; col < moduleCount; col++) {\n            for (row = 0; row < moduleCount; row++) {\n                if (qrCode.isDark(row, col) ) {\n                    darkCount++;\n                }\n            }\n        }\n        \n        var ratio = Math.abs(100 * darkCount / moduleCount / moduleCount - 50) / 5;\n        lostPoint += ratio * 10;\n\n        return lostPoint;       \n    }\n\n};\n\nmodule.exports = QRUtil;\n\n},"index":function(module,exports,require){\n//---------------------------------------------------------------------\n// QRCode for JavaScript\n//\n// Copyright (c) 2009 Kazuhiko Arase\n//\n// URL: http://www.d-project.com/\n//\n// Licensed under the MIT license:\n//   http://www.opensource.org/licenses/mit-license.php\n//\n// The word "QR Code" is registered trademark of \n// DENSO WAVE INCORPORATED\n//   http://www.denso-wave.com/qrcode/faqpatent-e.html\n//\n//---------------------------------------------------------------------\n// Modified to work in node for this project (and some refactoring)\n//---------------------------------------------------------------------\n\nvar QR8bitByte = require(\'./QR8bitByte\');\nvar QRUtil = require(\'./QRUtil\');\nvar QRPolynomial = require(\'./QRPolynomial\');\nvar QRRSBlock = require(\'./QRRSBlock\');\nvar QRBitBuffer = require(\'./QRBitBuffer\');\n\nfunction QRCode(typeNumber, errorCorrectLevel) {\n\tthis.typeNumber = typeNumber;\n\tthis.errorCorrectLevel = errorCorrectLevel;\n\tthis.modules = null;\n\tthis.moduleCount = 0;\n\tthis.dataCache = null;\n\tthis.dataList = [];\n}\n\nQRCode.prototype = {\n\t\n\taddData : function(data) {\n\t\tvar newData = new QR8bitByte(data);\n\t\tthis.dataList.push(newData);\n\t\tthis.dataCache = null;\n\t},\n\t\n\tisDark : function(row, col) {\n\t\tif (row < 0 || this.moduleCount <= row || col < 0 || this.moduleCount <= col) {\n\t\t\tthrow new Error(row + "," + col);\n\t\t}\n\t\treturn this.modules[row][col];\n\t},\n\n\tgetModuleCount : function() {\n\t\treturn this.moduleCount;\n\t},\n\t\n\tmake : function() {\n\t\t// Calculate automatically typeNumber if provided is < 1\n\t\tif (this.typeNumber < 1 ){\n\t\t\tvar typeNumber = 1;\n\t\t\tfor (typeNumber = 1; typeNumber < 40; typeNumber++) {\n\t\t\t\tvar rsBlocks = QRRSBlock.getRSBlocks(typeNumber, this.errorCorrectLevel);\n\n\t\t\t\tvar buffer = new QRBitBuffer();\n\t\t\t\tvar totalDataCount = 0;\n\t\t\t\tfor (var i = 0; i < rsBlocks.length; i++) {\n\t\t\t\t\ttotalDataCount += rsBlocks[i].dataCount;\n\t\t\t\t}\n\n\t\t\t\tfor (var x = 0; x < this.dataList.length; x++) {\n\t\t\t\t\tvar data = this.dataList[x];\n\t\t\t\t\tbuffer.put(data.mode, 4);\n\t\t\t\t\tbuffer.put(data.getLength(), QRUtil.getLengthInBits(data.mode, typeNumber) );\n\t\t\t\t\tdata.write(buffer);\n\t\t\t\t}\n\t\t\t\tif (buffer.getLengthInBits() <= totalDataCount * 8)\n\t\t\t\t\tbreak;\n\t\t\t}\n\t\t\tthis.typeNumber = typeNumber;\n\t\t}\n\t\tthis.makeImpl(false, this.getBestMaskPattern() );\n\t},\n\t\n\tmakeImpl : function(test, maskPattern) {\n\t\t\n\t\tthis.moduleCount = this.typeNumber * 4 + 17;\n\t\tthis.modules = new Array(this.moduleCount);\n\t\t\n\t\tfor (var row = 0; row < this.moduleCount; row++) {\n\t\t\t\n\t\t\tthis.modules[row] = new Array(this.moduleCount);\n\t\t\t\n\t\t\tfor (var col = 0; col < this.moduleCount; col++) {\n\t\t\t\tthis.modules[row][col] = null;//(col + row) % 3;\n\t\t\t}\n\t\t}\n\t\n\t\tthis.setupPositionProbePattern(0, 0);\n\t\tthis.setupPositionProbePattern(this.moduleCount - 7, 0);\n\t\tthis.setupPositionProbePattern(0, this.moduleCount - 7);\n\t\tthis.setupPositionAdjustPattern();\n\t\tthis.setupTimingPattern();\n\t\tthis.setupTypeInfo(test, maskPattern);\n\t\t\n\t\tif (this.typeNumber >= 7) {\n\t\t\tthis.setupTypeNumber(test);\n\t\t}\n\t\n\t\tif (this.dataCache === null) {\n\t\t\tthis.dataCache = QRCode.createData(this.typeNumber, this.errorCorrectLevel, this.dataList);\n\t\t}\n\t\n\t\tthis.mapData(this.dataCache, maskPattern);\n\t},\n\n\tsetupPositionProbePattern : function(row, col)  {\n\t\t\n\t\tfor (var r = -1; r <= 7; r++) {\n\t\t\t\n\t\t\tif (row + r <= -1 || this.moduleCount <= row + r) continue;\n\t\t\t\n\t\t\tfor (var c = -1; c <= 7; c++) {\n\t\t\t\t\n\t\t\t\tif (col + c <= -1 || this.moduleCount <= col + c) continue;\n\t\t\t\t\n\t\t\t\tif ( (0 <= r && r <= 6 && (c === 0 || c === 6) ) || \n                     (0 <= c && c <= 6 && (r === 0 || r === 6) ) || \n                     (2 <= r && r <= 4 && 2 <= c && c <= 4) ) {\n\t\t\t\t\tthis.modules[row + r][col + c] = true;\n\t\t\t\t} else {\n\t\t\t\t\tthis.modules[row + r][col + c] = false;\n\t\t\t\t}\n\t\t\t}\t\t\n\t\t}\t\t\n\t},\n\t\n\tgetBestMaskPattern : function() {\n\t\n\t\tvar minLostPoint = 0;\n\t\tvar pattern = 0;\n\t\n\t\tfor (var i = 0; i < 8; i++) {\n\t\t\t\n\t\t\tthis.makeImpl(true, i);\n\t\n\t\t\tvar lostPoint = QRUtil.getLostPoint(this);\n\t\n\t\t\tif (i === 0 || minLostPoint >  lostPoint) {\n\t\t\t\tminLostPoint = lostPoint;\n\t\t\t\tpattern = i;\n\t\t\t}\n\t\t}\n\t\n\t\treturn pattern;\n\t},\n\t\n\tcreateMovieClip : function(target_mc, instance_name, depth) {\n\t\n\t\tvar qr_mc = target_mc.createEmptyMovieClip(instance_name, depth);\n\t\tvar cs = 1;\n\t\n\t\tthis.make();\n\n\t\tfor (var row = 0; row < this.modules.length; row++) {\n\t\t\t\n\t\t\tvar y = row * cs;\n\t\t\t\n\t\t\tfor (var col = 0; col < this.modules[row].length; col++) {\n\t\n\t\t\t\tvar x = col * cs;\n\t\t\t\tvar dark = this.modules[row][col];\n\t\t\t\n\t\t\t\tif (dark) {\n\t\t\t\t\tqr_mc.beginFill(0, 100);\n\t\t\t\t\tqr_mc.moveTo(x, y);\n\t\t\t\t\tqr_mc.lineTo(x + cs, y);\n\t\t\t\t\tqr_mc.lineTo(x + cs, y + cs);\n\t\t\t\t\tqr_mc.lineTo(x, y + cs);\n\t\t\t\t\tqr_mc.endFill();\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\t\n\t\treturn qr_mc;\n\t},\n\n\tsetupTimingPattern : function() {\n\t\t\n\t\tfor (var r = 8; r < this.moduleCount - 8; r++) {\n\t\t\tif (this.modules[r][6] !== null) {\n\t\t\t\tcontinue;\n\t\t\t}\n\t\t\tthis.modules[r][6] = (r % 2 === 0);\n\t\t}\n\t\n\t\tfor (var c = 8; c < this.moduleCount - 8; c++) {\n\t\t\tif (this.modules[6][c] !== null) {\n\t\t\t\tcontinue;\n\t\t\t}\n\t\t\tthis.modules[6][c] = (c % 2 === 0);\n\t\t}\n\t},\n\t\n\tsetupPositionAdjustPattern : function() {\n\t\n\t\tvar pos = QRUtil.getPatternPosition(this.typeNumber);\n\t\t\n\t\tfor (var i = 0; i < pos.length; i++) {\n\t\t\n\t\t\tfor (var j = 0; j < pos.length; j++) {\n\t\t\t\n\t\t\t\tvar row = pos[i];\n\t\t\t\tvar col = pos[j];\n\t\t\t\t\n\t\t\t\tif (this.modules[row][col] !== null) {\n\t\t\t\t\tcontinue;\n\t\t\t\t}\n\t\t\t\t\n\t\t\t\tfor (var r = -2; r <= 2; r++) {\n\t\t\t\t\n\t\t\t\t\tfor (var c = -2; c <= 2; c++) {\n\t\t\t\t\t\n\t\t\t\t\t\tif (Math.abs(r) === 2 || \n                            Math.abs(c) === 2 ||\n                            (r === 0 && c === 0) ) {\n\t\t\t\t\t\t\tthis.modules[row + r][col + c] = true;\n\t\t\t\t\t\t} else {\n\t\t\t\t\t\t\tthis.modules[row + r][col + c] = false;\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t},\n\t\n\tsetupTypeNumber : function(test) {\n\t\n\t\tvar bits = QRUtil.getBCHTypeNumber(this.typeNumber);\n        var mod;\n\t\n\t\tfor (var i = 0; i < 18; i++) {\n\t\t\tmod = (!test && ( (bits >> i) & 1) === 1);\n\t\t\tthis.modules[Math.floor(i / 3)][i % 3 + this.moduleCount - 8 - 3] = mod;\n\t\t}\n\t\n\t\tfor (var x = 0; x < 18; x++) {\n\t\t\tmod = (!test && ( (bits >> x) & 1) === 1);\n\t\t\tthis.modules[x % 3 + this.moduleCount - 8 - 3][Math.floor(x / 3)] = mod;\n\t\t}\n\t},\n\t\n\tsetupTypeInfo : function(test, maskPattern) {\n\t\n\t\tvar data = (this.errorCorrectLevel << 3) | maskPattern;\n\t\tvar bits = QRUtil.getBCHTypeInfo(data);\n        var mod;\n\t\n\t\t// vertical\t\t\n\t\tfor (var v = 0; v < 15; v++) {\n\t\n\t\t\tmod = (!test && ( (bits >> v) & 1) === 1);\n\t\n\t\t\tif (v < 6) {\n\t\t\t\tthis.modules[v][8] = mod;\n\t\t\t} else if (v < 8) {\n\t\t\t\tthis.modules[v + 1][8] = mod;\n\t\t\t} else {\n\t\t\t\tthis.modules[this.moduleCount - 15 + v][8] = mod;\n\t\t\t}\n\t\t}\n\t\n\t\t// horizontal\n\t\tfor (var h = 0; h < 15; h++) {\n\t\n\t\t\tmod = (!test && ( (bits >> h) & 1) === 1);\n\t\t\t\n\t\t\tif (h < 8) {\n\t\t\t\tthis.modules[8][this.moduleCount - h - 1] = mod;\n\t\t\t} else if (h < 9) {\n\t\t\t\tthis.modules[8][15 - h - 1 + 1] = mod;\n\t\t\t} else {\n\t\t\t\tthis.modules[8][15 - h - 1] = mod;\n\t\t\t}\n\t\t}\n\t\n\t\t// fixed module\n\t\tthis.modules[this.moduleCount - 8][8] = (!test);\n\t\n\t},\n\t\n\tmapData : function(data, maskPattern) {\n\t\t\n\t\tvar inc = -1;\n\t\tvar row = this.moduleCount - 1;\n\t\tvar bitIndex = 7;\n\t\tvar byteIndex = 0;\n\t\t\n\t\tfor (var col = this.moduleCount - 1; col > 0; col -= 2) {\n\t\n\t\t\tif (col === 6) col--;\n\t\n\t\t\twhile (true) {\n\t\n\t\t\t\tfor (var c = 0; c < 2; c++) {\n\t\t\t\t\t\n\t\t\t\t\tif (this.modules[row][col - c] === null) {\n\t\t\t\t\t\t\n\t\t\t\t\t\tvar dark = false;\n\t\n\t\t\t\t\t\tif (byteIndex < data.length) {\n\t\t\t\t\t\t\tdark = ( ( (data[byteIndex] >>> bitIndex) & 1) === 1);\n\t\t\t\t\t\t}\n\t\n\t\t\t\t\t\tvar mask = QRUtil.getMask(maskPattern, row, col - c);\n\t\n\t\t\t\t\t\tif (mask) {\n\t\t\t\t\t\t\tdark = !dark;\n\t\t\t\t\t\t}\n\t\t\t\t\t\t\n\t\t\t\t\t\tthis.modules[row][col - c] = dark;\n\t\t\t\t\t\tbitIndex--;\n\t\n\t\t\t\t\t\tif (bitIndex === -1) {\n\t\t\t\t\t\t\tbyteIndex++;\n\t\t\t\t\t\t\tbitIndex = 7;\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\t\t\t\t\t\n\t\t\t\trow += inc;\n\t\n\t\t\t\tif (row < 0 || this.moduleCount <= row) {\n\t\t\t\t\trow -= inc;\n\t\t\t\t\tinc = -inc;\n\t\t\t\t\tbreak;\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\t\n\t}\n\n};\n\nQRCode.PAD0 = 0xEC;\nQRCode.PAD1 = 0x11;\n\nQRCode.createData = function(typeNumber, errorCorrectLevel, dataList) {\n\t\n\tvar rsBlocks = QRRSBlock.getRSBlocks(typeNumber, errorCorrectLevel);\n\t\n\tvar buffer = new QRBitBuffer();\n\t\n\tfor (var i = 0; i < dataList.length; i++) {\n\t\tvar data = dataList[i];\n\t\tbuffer.put(data.mode, 4);\n\t\tbuffer.put(data.getLength(), QRUtil.getLengthInBits(data.mode, typeNumber) );\n\t\tdata.write(buffer);\n\t}\n\n\t// calc num max data.\n\tvar totalDataCount = 0;\n\tfor (var x = 0; x < rsBlocks.length; x++) {\n\t\ttotalDataCount += rsBlocks[x].dataCount;\n\t}\n\n\tif (buffer.getLengthInBits() > totalDataCount * 8) {\n\t\tthrow new Error("code length overflow. (" + \n            buffer.getLengthInBits() + \n            ">" +  \n            totalDataCount * 8 + \n            ")");\n\t}\n\n\t// end code\n\tif (buffer.getLengthInBits() + 4 <= totalDataCount * 8) {\n\t\tbuffer.put(0, 4);\n\t}\n\n\t// padding\n\twhile (buffer.getLengthInBits() % 8 !== 0) {\n\t\tbuffer.putBit(false);\n\t}\n\n\t// padding\n\twhile (true) {\n\t\t\n\t\tif (buffer.getLengthInBits() >= totalDataCount * 8) {\n\t\t\tbreak;\n\t\t}\n\t\tbuffer.put(QRCode.PAD0, 8);\n\t\t\n\t\tif (buffer.getLengthInBits() >= totalDataCount * 8) {\n\t\t\tbreak;\n\t\t}\n\t\tbuffer.put(QRCode.PAD1, 8);\n\t}\n\n\treturn QRCode.createBytes(buffer, rsBlocks);\n};\n\nQRCode.createBytes = function(buffer, rsBlocks) {\n\n\tvar offset = 0;\n\t\n\tvar maxDcCount = 0;\n\tvar maxEcCount = 0;\n\t\n\tvar dcdata = new Array(rsBlocks.length);\n\tvar ecdata = new Array(rsBlocks.length);\n\t\n\tfor (var r = 0; r < rsBlocks.length; r++) {\n\n\t\tvar dcCount = rsBlocks[r].dataCount;\n\t\tvar ecCount = rsBlocks[r].totalCount - dcCount;\n\n\t\tmaxDcCount = Math.max(maxDcCount, dcCount);\n\t\tmaxEcCount = Math.max(maxEcCount, ecCount);\n\t\t\n\t\tdcdata[r] = new Array(dcCount);\n\t\t\n\t\tfor (var i = 0; i < dcdata[r].length; i++) {\n\t\t\tdcdata[r][i] = 0xff & buffer.buffer[i + offset];\n\t\t}\n\t\toffset += dcCount;\n\t\t\n\t\tvar rsPoly = QRUtil.getErrorCorrectPolynomial(ecCount);\n\t\tvar rawPoly = new QRPolynomial(dcdata[r], rsPoly.getLength() - 1);\n\n\t\tvar modPoly = rawPoly.mod(rsPoly);\n\t\tecdata[r] = new Array(rsPoly.getLength() - 1);\n\t\tfor (var x = 0; x < ecdata[r].length; x++) {\n            var modIndex = x + modPoly.getLength() - ecdata[r].length;\n\t\t\tecdata[r][x] = (modIndex >= 0)? modPoly.get(modIndex) : 0;\n\t\t}\n\n\t}\n\t\n\tvar totalCodeCount = 0;\n\tfor (var y = 0; y < rsBlocks.length; y++) {\n\t\ttotalCodeCount += rsBlocks[y].totalCount;\n\t}\n\n\tvar data = new Array(totalCodeCount);\n\tvar index = 0;\n\n\tfor (var z = 0; z < maxDcCount; z++) {\n\t\tfor (var s = 0; s < rsBlocks.length; s++) {\n\t\t\tif (z < dcdata[s].length) {\n\t\t\t\tdata[index++] = dcdata[s][z];\n\t\t\t}\n\t\t}\n\t}\n\n\tfor (var xx = 0; xx < maxEcCount; xx++) {\n\t\tfor (var t = 0; t < rsBlocks.length; t++) {\n\t\t\tif (xx < ecdata[t].length) {\n\t\t\t\tdata[index++] = ecdata[t][xx];\n\t\t\t}\n\t\t}\n\t}\n\n\treturn data;\n\n};\n\nmodule.exports = QRCode;\n\n}};const QRCache={};function qrRequire(n){n=n.replace(/^\\.\\//,"").replace(/\\.js$/,"");if(!QRCache[n]){const m={exports:{}};QRCache[n]=m;QRModules[n](m,m.exports,qrRequire);}return QRCache[n].exports;}\n(() => {\n const data=window.__SUB_PAGE_DATA__;\n if(!data||!data.subUrl)return;\n let url;try{url=new URL(data.subUrl);if(![\'https:\',\'http:\'].includes(url.protocol))return;}catch{return;}\n const bytes=v=>{let n=Math.max(0,Number(v)||0),i=0;const u=[\'Б\',\'КБ\',\'МБ\',\'ГБ\',\'ТБ\'];while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(i?1:0)+\' \'+u[i];};\n const date=v=>Number(v)>0?new Date(Number(v)).toLocaleString(\'ru-RU\'):\'Нет данных\';\n const used=Number(data.usedByte)||((Number(data.downloadByte)||0)+(Number(data.uploadByte)||0)),limit=Number(data.totalByte)||0,expiry=(Number(data.expire)||0)*1000;\n const status=!data.enabled?\'Отключена\':expiry&&expiry<=Date.now()?\'Истекла\':limit&&used>=limit?\'Лимит исчерпан\':\'Доступна\';\n const configs=(Array.isArray(data.links)?data.links:[]).filter(x=>typeof x===\'string\').map((link,i)=>{let name=\'Подключение \'+(i+1),protocol=\'VPN\',detail=\'\';try{const u=new URL(link);if(u.protocol===\'vless:\'){protocol=\'VLESS\';detail=u.searchParams.get(\'security\')===\'reality\'?\'Reality\':\'TCP\';}else if(/^(hysteria2|hy2):$/.test(u.protocol)){protocol=\'Hysteria2\';detail=\'UDP\';}else protocol=u.protocol.slice(0,-1).toUpperCase();if(u.hash)name=decodeURIComponent(u.hash.slice(1));}catch{}return {link,name,protocol,detail};});\n const qrImage=value=>{\n  const QR=qrRequire(\'index\'),level=qrRequire(\'QRErrorCorrectLevel\');const qr=new QR(-1,level.M);\n  qr.addData(Array.from(new TextEncoder().encode(value),x=>String.fromCharCode(x)).join(\'\'));qr.make();\n  const n=qr.getModuleCount(),p=[];for(let r=0;r<n;r++)for(let c=0;c<n;c++)if(qr.isDark(r,c))p.push(\'M\'+(c+4)+\' \'+(r+4)+\'h1v1h-1z\');\n  return \'data:image/svg+xml;charset=utf-8,\'+encodeURIComponent(\'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 \'+(n+8)+\' \'+(n+8)+\'" shape-rendering="crispEdges"><rect width="100%" height="100%" fill="white"/><path d="\'+p.join(\'\')+\'" fill="black"/></svg>\');\n };\n const frame=document.createElement(\'iframe\');frame.title=\'Персональная подписка WPO\';frame.style.cssText=\'border:0;width:100%;display:block;min-height:100vh\';frame.setAttribute(\'allow\',\'clipboard-write\');\n frame.onload=()=>{\n  try{\n   const d=frame.contentDocument, q=s=>d.querySelector(s), all=s=>Array.from(d.querySelectorAll(s));\n   const set=(s,v)=>{const x=q(s);if(x)x.textContent=v;};\n   const make=(tag,cls,txt)=>{const el=d.createElement(tag);if(cls)el.className=cls;if(txt!==undefined)el.textContent=txt;return el;};\n   const add=(parent,...children)=>{parent.append(...children);return parent;};\n   const copy=async(btn,value)=>{const old=btn.textContent;try{await navigator.clipboard.writeText(value);btn.textContent=\'Скопировано\';setTimeout(()=>btn.textContent=old,1800);}catch{prompt(\'Скопируйте ссылку\',value);}};\n   d.title=(data.subTitle||\'WPO VPN\')+\' · подписка\';set(\'h1\',data.subTitle||\'WPO VPN\');\n   const statusEl=q(\'.status\');statusEl.className=\'status \'+(status===\'Доступна\'?\'ok\':\'off\');statusEl.replaceChildren(make(\'i\',\'dot\'),d.createTextNode(status));\n   const vals=[bytes(used),\'↓ \'+bytes(data.downloadByte),\'↑ \'+bytes(data.uploadByte),data.maxDevices?String(data.maxDevices):\'Нет данных\',expiry?date(expiry):\'Без срока\',limit?bytes(used)+\' / \'+bytes(limit):\'Без лимита\'];\n   all(\'.stat strong\').forEach((x,i)=>x.textContent=vals[i]);\n   const rows=all(\'.details .row strong\');[data.createdAt?date(Number(data.createdAt)*1000):\'Нет данных\',date(data.lastOnline),data.maxDevices?\'Лимит \'+data.maxDevices:\'Нет данных\',url.hostname].forEach((v,i)=>{if(rows[i])rows[i].textContent=v;});\n   set(\'.sub-value code\',url.href);q(\'.app-actions a\').href=\'happ://add/\'+url.href;q(\'.app-actions a:last-child\').href=\'https://happ.su/\';\n   const qr=make(\'img\');qr.alt=\'QR-код подписки\';qr.src=qrImage(url.href);q(\'.qr-empty\').replaceWith(qr);\n   const connections=q(\'.connections\'),cards=q(\'.config-list\');connections.replaceChildren();cards.replaceChildren();\n   for(const c of configs){\n    const card=make(\'div\',\'connection\');add(card,make(\'div\',\'protocol\',c.protocol+(c.detail?\' \'+c.detail:\'\')),make(\'strong\',\'\',c.name),make(\'span\',\'\',c.detail?\'Прямое подключение · \'+c.detail:\'Подключение\'));\n    connections.append(card);\n    const row=make(\'div\',\'config-row\'),main=make(\'div\',\'config-main\'),tags=make(\'div\'),actions=make(\'div\',\'config-actions\');\n    tags.append(make(\'b\',\'\',c.protocol));if(c.detail)tags.append(make(\'b\',\'\',c.detail));\n    add(main,tags,make(\'strong\',\'\',c.name));const cp=make(\'button\',\'mini\',\'Копировать\'),qrBtn=make(\'button\',\'mini\',\'QR\');\n    cp.onclick=()=>copy(cp,c.link);qrBtn.onclick=()=>{try{q(\'#config-qr-image\').src=qrImage(c.link);set(\'#config-qr-title\',c.name);q(\'#config-qr-modal\').hidden=false;}catch{alert(\'Не удалось создать QR-код. Скопируйте конфигурацию.\');}};\n    add(actions,cp,qrBtn);add(row,main,actions);cards.append(row);\n   }\n   if(!configs.length){connections.append(make(\'div\',\'empty\',\'В подписке пока нет доступных подключений.\'));cards.append(make(\'div\',\'empty\',\'В подписке пока нет доступных конфигов.\'));}\n   all(\'[data-copy-sub]\').forEach(x=>x.onclick=()=>copy(x,url.href));\n   const activate=name=>{all(\'[data-tab]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.tab===name));all(\'[data-panel]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.panel===name));};\n   all(\'[data-tab]\').forEach(x=>x.onclick=()=>activate(x.dataset.tab));all(\'[data-open-tab]\').forEach(x=>x.onclick=()=>activate(x.dataset.openTab));\n   q(\'[onclick="location.reload()"]\').onclick=()=>location.reload();\n   const modal=q(\'#config-qr-modal\');q(\'.modal-close\').onclick=()=>{modal.hidden=true;};modal.onclick=e=>{if(e.target===modal)modal.hidden=true;};d.addEventListener(\'keydown\',e=>{if(e.key===\'Escape\')modal.hidden=true;});\n   const ua=navigator.userAgent.toLowerCase();if(/iphone|ipad|ipod/.test(ua))set(\'#app-title\',\'Happ для iPhone и iPad\');else if(/android/.test(ua))set(\'#app-title\',\'Happ для Android\');else if(/windows/.test(ua))set(\'#app-title\',\'Happ Desktop для Windows\');else if(/macintosh|mac os/.test(ua))set(\'#app-title\',\'Happ для macOS\');\n   for(const [label,value] of [[\'JSON\',data.subJsonUrl],[\'Clash / Mihomo\',data.subClashUrl]]){if(!value)continue;try{const u=new URL(value);if(![\'https:\',\'http:\'].includes(u.protocol))continue;const btn=make(\'button\',\'mini\',\'Копировать \'+label);btn.onclick=()=>copy(btn,u.href);q(\'.app-recommend\').after(btn);}catch{}}\n   try{const u=new URL(data.subSupportUrl);if([\'https:\',\'http:\',\'tg:\'].includes(u.protocol)){const a=make(\'a\',\'button secondary button-link\',\'Техническая поддержка\');a.href=u.href;a.target=\'_blank\';a.rel=\'noopener noreferrer\';q(\'.notice\').append(a);}}catch{}\n   if(data.announce){const note=make(\'div\',\'notice\',data.announce);q(\'.hero\').after(note);}\n   const app=document.getElementById(\'app\');if(app)app.hidden=true;document.body.style.margin=\'0\';document.body.style.background=\'#090d13\';\n   frame.style.visibility=\'visible\';\n   const resize=()=>{const h=Math.max(window.innerHeight,Math.ceil(q(\'.wrap\').getBoundingClientRect().height));if(frame.style.height!==h+\'px\')frame.style.height=h+\'px\';};new ResizeObserver(resize).observe(q(\'.wrap\'));resize();\n  }catch(error){frame.remove();console.error(\'WPO subscription fallback\',error);}\n };\n frame.style.visibility=\'hidden\';frame.srcdoc=CLASSIC_HTML;document.body.append(frame);\n})();\n')
    write(target/"index.html", """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WPO — Подписка</title><style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(ellipse at top,#243d79,#10182e 65%);color:#edf3ff;font:16px system-ui;padding:24px}main{width:min(100%,520px);background:#192743;border:1px solid #354972;border-radius:24px;padding:36px;box-shadow:0 18px 70px #080e2080}b{font-size:32px;color:#70a4ff;letter-spacing:.08em}h1{font-size:28px;margin:32px 0 12px}p{color:#b9c8e0;line-height:1.7}aside{margin-top:28px;padding:18px;border-radius:12px;background:#111e37;border:1px solid #354972}small{color:#9cb0d1}</style><main><b>WPO</b><h1>Ваша подписка</h1><p>Откройте персональную ссылку, полученную при подключении. На странице будут доступны ваши серверы, трафик, срок действия и настройки подключения.</p><aside>Персональная ссылка необходима для защиты данных подписки.</aside><p><small>Web Panel Online</small></p></main></html>""")

def repair_installation():
    state=json.loads((ROOT/"state.json").read_text())
    node=sites.domain_name(state["node"])
    sites.ensure_node_site(node,ROOT/"sites")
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
    if previous!=updated:
        try:
            write(conf,updated)
            compose("exec","-T","nginx","nginx","-t")
            compose("exec","-T","nginx","nginx","-s","reload")
        except Exception:
            write(conf,previous)
            compose("exec","-T","nginx","nginx","-s","reload")
            raise
    if state.get("panel"):
        compose("exec","-T","nginx","nginx","-t",capture=True)
        compose("exec","-T","nginx","nginx","-s","reload",capture=True)
        try:
            time.sleep(1)
            with urllib.request.urlopen("https://"+state["panel"]+"/",timeout=8) as response:
                html=response.read(2_000_000)
            with urllib.request.urlopen("https://"+state["panel"]+"/wpo-panel.js?v=14",timeout=8) as response:
                js=response.read(100_000)
            with urllib.request.urlopen("https://"+state["panel"]+"/wpo-icon.png?v=3",timeout=8) as response:
                icon=response.read(100_000)
            with urllib.request.urlopen("https://"+state["panel"]+"/favicon.ico?v=3",timeout=8) as response:
                favicon=response.read(100_000)
            if favicon!=(ROOT/"sites"/state["sub"]/"favicon.ico").read_bytes() or b'href="/favicon.ico?v=3"' not in html: raise RuntimeError("Favicon не доставлен браузеру")
            if icon!=(ROOT/"sites"/state["sub"]/"wpo-icon.png").read_bytes(): raise RuntimeError("Логотип не доставлен браузеру")
            if b'/wpo-panel.js?v=14' not in html or js != (ROOT/'sites'/state['sub']/'wpo-panel.js').read_bytes() or b'openCalendar' not in js:
                raise RuntimeError("файлы интерфейса не доставлены браузеру")
        except (OSError,RuntimeError) as error:
            raise RuntimeError("Проверка интерфейса: "+str(error)) from error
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

def update():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    repair_installation()
    print("Интерфейс обновлён: v14",flush=True)
    update_app()
    print("Обновление завершено.",flush=True)

def update_app():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    print("Загрузка обновления приложения...",flush=True)
    binary=download_app()
    if binary is None:
        print("Проверка и исправления завершены. Новое приложение ещё не опубликовано.",flush=True)
        return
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
    if all(mount in cfg["services"][name]["volumes"] for name in names):
        try:
            verify_versions()
            print("Уже установлена актуальная версия.",flush=True)
            return
        except Exception:
            print("Проверка версии не пройдена. Повторный запуск служб.",flush=True)
    backup()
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
    except Exception:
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
    p.add_argument("--update",action="store_true",help="Обновить установленную WPO")
    p.add_argument("--mode",choices=["panel","node"])
    for field in ["panel","node","sub","email","manager","name"]: p.add_argument("--"+field)
    p.add_argument("--archive",type=Path)
    p.add_argument("--expected-ip",action="append",default=[],help="Ожидаемый публичный IP VPS (можно повторить)")
    p.add_argument("--preflight",action="store_true",help="Только проверки, без установки и изменений")
    p.add_argument("--plan",action="store_true",help="Показать конфигурацию без установки")
    p.add_argument("--check",action="store_true",help="Проверить генератор, ничего не устанавливать")
    a=p.parse_args()
    if a.update_app:
        with install_logging(): update_app()
        return
    if a.update:
        with install_logging(): update()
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
            print("Установка Web Panel Online\n1. Установить панель + ноду\n2. Установить только ноду\n3. Состояние служб\n4. Сертификаты\n5. Обновить\n6. Резервное копирование\n7. Восстановление\n8. Диагностика\n9. Удалить всё\n0. Выход")
            choice=input("Выберите пункт: ")
            if choice=="0": return
            if choice=="9":
                try:
                    uninstall()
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
        if choice=="5": update(); return
        if choice=="6": backup(); return
        if choice=="7": restore(); return
        if choice=="8": compose("config","--quiet"); compose("exec","-T","nginx","nginx","-t"); compose("ps"); return
        if choice not in ("1","2"): raise RuntimeError("Неверный пункт")
        a.mode="panel" if choice=="1" else "node"
    install(a)

if __name__=="__main__":
    try: main()
    except (Exception,KeyboardInterrupt) as e:
        print("Установка не завершена:",e,file=sys.stderr)
        sys.exit(1)
