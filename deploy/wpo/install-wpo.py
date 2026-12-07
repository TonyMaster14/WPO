#!/usr/bin/env python3
"""WPO experimental installer for fresh Ubuntu 24.04 / Debian hosts."""
import argparse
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
 sub_filter '</head>' '<link rel="stylesheet" href="/wpo-sub.css?v=3"><script defer src="/wpo-sub.js?v=2"></script></head>';
 }"""

def nginx_config(panel, node, sub, tls=True, node_site_direct=False):
    for domain in [x for x in (panel,node,sub) if x]:
        if sites.domain_name(domain) != domain: raise ValueError("Некорректный домен")
    http = """events {}
http {
 include /etc/nginx/mime.types;
 map $http_upgrade $connection_upgrade { default upgrade; '' close; }
 map $upstream_http_subscription_userinfo $wpo_default_title { "" ""; default "base64:V1BPIFZQTg=="; }
 map $upstream_http_profile_title $wpo_profile_title { "" $wpo_default_title; default $upstream_http_profile_title; }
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
        http += server(panel, 9443, f"location = /wpo-panel.css {{ root /sites/{sub}; try_files $uri =404; add_header Cache-Control no-store; }}" + " location = /wpo-panel.js { root /sites/"+sub+"; try_files $uri =404; add_header Cache-Control no-store; }" + proxy("panel:2053").rstrip()[:-1] + """
 proxy_set_header Accept-Encoding "";
 sub_filter_once on;
 sub_filter '</head>' '<link rel="stylesheet" href="/wpo-panel.css?v=4"><script defer src="/wpo-panel.js?v=3"></script></head>';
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
    write(target/"wpo-panel.js", """(() => {
 const refresh=()=>{
 for(const a of document.querySelectorAll('a.address-visible:not(.egress-ip),a.address-hidden:not(.egress-ip)')){
  try {
   const u=new URL(a.getAttribute('href'));
   if(!['http:','https:'].includes(u.protocol))continue;
   if(!u.hostname.includes('.')||/^\\d+\\.\\d+\\.\\d+\\.\\d+$/.test(u.hostname))continue;
   const link='https://'+u.hostname+'/';
   if(a.href!==link)a.href=link;
   if(a.textContent!==u.hostname)a.textContent=u.hostname;
   if(!a.classList.contains('wpo-node-address'))a.classList.add('wpo-node-address');
  }catch{}
 }
 };
 const observer=new MutationObserver(refresh);
 observer.observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['href','class']});
 refresh();
 setInterval(refresh,1000);
})()
""")
    write(target/"wpo-panel.css", ".inbound-host-remarks{display:none!important}\na.address-hidden:not(.egress-ip),a.wpo-node-address{filter:none!important}\n.address-header .ip-toggle-icon,.card-stats .ip-toggle-icon{display:none!important}\n")
    write(target/"wpo-sub.css", '/* MIT License\n\nCopyright (c) 2026 POLESNIESOVETI12\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n */body.wpo-classic-sub{color-scheme:dark;--bg:#090d13;--panel:#151b24;--panel2:#111720;--line:#293445;--text:#f2f5fb;--muted:#8f9bb0;--blue:#3b82f6;--green:#35d399}#wpo-old-page [hidden]{display:none!important}\n#wpo-old-page,#wpo-old-page *{box-sizing:border-box}body.wpo-classic-sub{margin:0;min-height:100vh;background:radial-gradient(circle at 12% -10%,#17325a 0,transparent 33%),radial-gradient(circle at 100% 15%,#201d4a 0,transparent 30%),var(--bg);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--text)}#wpo-old-page .wrap{width:min(980px,calc(100% - 32px));margin:0 auto;padding:42px 0 54px}#wpo-old-page .top{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:22px}#wpo-old-page .brand{display:flex;align-items:center;gap:12px;color:#c9d4e7;font-weight:700;letter-spacing:.02em}#wpo-old-page .mark{display:grid;place-items:center;width:42px;height:42px;border:1px solid #315c9b;border-radius:12px;background:#122442;color:#66a3ff;font-size:16px;overflow:hidden}#wpo-old-page .mark img{display:block;width:100%;height:100%;object-fit:cover}#wpo-old-page .status{display:flex;align-items:center;gap:8px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:#121821;color:#b7c2d3;font-size:12px}#wpo-old-page .dot{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px #35d39918}#wpo-old-page .status.off .dot{background:#ff6375;box-shadow:0 0 0 4px #ff637518}#wpo-old-page .hero,#wpo-old-page .block{border:1px solid var(--line);background:linear-gradient(145deg,#18212eeb,#121821f5);box-shadow:0 22px 70px #0005}#wpo-old-page .hero{border-radius:24px;padding:30px}#wpo-old-page .eyebrow{margin-bottom:7px;color:#6ea8ff;font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.1em}#wpo-old-page h1{margin:0;font-size:clamp(26px,5vw,40px);line-height:1.15;letter-spacing:-.035em}#wpo-old-page .subline{margin:10px 0 24px;color:var(--muted)}#wpo-old-page .actions{display:flex;flex-wrap:wrap;gap:10px}#wpo-old-page .button{appearance:none;border:1px solid #4b8df8;border-radius:12px;background:var(--blue);color:white;padding:11px 16px;font:inherit;font-weight:750;cursor:pointer}#wpo-old-page .button.secondary{border-color:var(--line);background:#151c26;color:#d9e2ef}#wpo-old-page .button.done{border-color:#249f77;background:#16765b}#wpo-old-page .stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:18px}#wpo-old-page .stat{min-width:0;border:1px solid #293647;border-radius:15px;background:#10161f;padding:16px}#wpo-old-page .stat span{display:block;color:var(--muted);font-size:12px}#wpo-old-page .stat strong{display:block;margin-top:7px;font-size:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#wpo-old-page .tabs{display:flex;gap:5px;margin:20px 0 0;padding:5px;border:1px solid var(--line);border-radius:14px;background:#0e141d;overflow:auto}#wpo-old-page .tab{flex:1;min-width:max-content;border:0;border-radius:10px;background:transparent;color:#8f9bb0;padding:10px 14px;font:inherit;font-weight:700;cursor:pointer}#wpo-old-page .tab.active{background:#172b49;color:#72aaff}#wpo-old-page .panel{display:none}#wpo-old-page .panel.active{display:block}#wpo-old-page .layout{display:grid;grid-template-columns:1.45fr .8fr;gap:18px;margin-top:18px}#wpo-old-page .block{border-radius:20px;padding:22px}#wpo-old-page .block h2{margin:0 0 16px;font-size:17px}#wpo-old-page .connections{display:grid;gap:10px}#wpo-old-page .connection{position:relative;display:grid;gap:3px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:15px 16px}#wpo-old-page .connection>strong{padding-right:100px}#wpo-old-page .connection>span{color:var(--muted);font-size:12px}#wpo-old-page .protocol{position:absolute;top:13px;right:13px;padding:4px 8px;border-radius:8px;background:#14294a;color:#65a4ff;font-size:10px;font-weight:800}#wpo-old-page .connection-traffic{display:flex;align-items:end;justify-content:space-between;gap:14px;margin-top:12px;padding-top:11px;border-top:1px solid #25303f}#wpo-old-page .connection-traffic b{font-size:15px}#wpo-old-page .connection-traffic small{color:#8090a8;text-align:right}#wpo-old-page .details{display:grid;gap:0}#wpo-old-page .row{display:flex;justify-content:space-between;gap:18px;padding:13px 0;border-bottom:1px solid #273141}#wpo-old-page .row:last-child{border-bottom:0}#wpo-old-page .row span{color:var(--muted)}#wpo-old-page .row strong{text-align:right}#wpo-old-page .subscription-row{display:flex;align-items:center;gap:12px;border:1px solid #2c3849;border-radius:14px;background:#10161f;padding:14px}#wpo-old-page .sub-icon{display:grid;place-items:center;width:42px;height:42px;border-radius:11px;background:#153c22;color:#54d576;font-weight:800}#wpo-old-page .sub-value{min-width:0;flex:1}#wpo-old-page .sub-value strong{display:block}#wpo-old-page .sub-value code{display:block;color:#8f9bb0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#wpo-old-page .qr-box{display:flex;align-items:center;gap:22px;margin-top:15px;border:1px dashed #31517f;border-radius:16px;background:#101720;padding:17px}#wpo-old-page .qr-box img,#wpo-old-page .qr-empty{width:132px;height:132px;border-radius:10px;background:white;padding:8px;object-fit:contain}#wpo-old-page .qr-empty{display:grid;place-items:center;color:#111;font-size:25px;font-weight:900}#wpo-old-page .qr-copy h3{margin:0 0 7px}#wpo-old-page .qr-copy p{margin:0;color:var(--muted)}#wpo-old-page .apps{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}#wpo-old-page .app-card{border:1px solid #293647;border-radius:14px;background:#10161f;padding:16px}#wpo-old-page .app-card strong{display:block}#wpo-old-page .app-card span{display:block;margin-top:4px;color:var(--muted);font-size:12px}#wpo-old-page .config-list{display:grid;gap:9px}#wpo-old-page .config-row{display:flex;align-items:center;gap:14px;border:1px solid #293647;border-radius:14px;background:#10161f;padding:12px}#wpo-old-page .config-main{min-width:0;flex:1}#wpo-old-page .config-main>div{display:flex;gap:6px}#wpo-old-page .config-main>div b{padding:3px 7px;border-radius:6px;background:#14294a;color:#72aaff;font-size:10px;text-transform:uppercase}#wpo-old-page .config-main>strong{display:block;margin-top:6px}#wpo-old-page .config-main>span{display:block;color:var(--muted);font-size:11px}#wpo-old-page .config-actions{display:flex;gap:7px}#wpo-old-page .mini{border:1px solid #35445a;border-radius:9px;background:#151d28;color:#dce5f2;padding:8px 10px;font:inherit;font-size:12px;font-weight:700;cursor:pointer}#wpo-old-page .mini.done{border-color:#249f77;color:#55d4aa}#wpo-old-page .config-note{max-width:150px;color:#7f8ca1;font-size:11px;text-align:right}#wpo-old-page .qr-modal{position:fixed;inset:0;z-index:50;display:grid;place-items:center;padding:20px;background:#03060acc;backdrop-filter:blur(8px)}#wpo-old-page .qr-dialog{position:relative;width:min(390px,100%);border:1px solid #34445b;border-radius:20px;background:#151c26;padding:28px;text-align:center;box-shadow:0 30px 100px #000}#wpo-old-page .qr-dialog img{display:block;width:230px;height:230px;margin:16px auto 10px;border-radius:14px;background:white;padding:10px}#wpo-old-page .qr-dialog h3{margin:0;font-size:19px}#wpo-old-page .qr-dialog p{margin:0;color:var(--muted)}#wpo-old-page .modal-close{position:absolute;top:12px;right:12px;width:36px;height:36px;border:1px solid #364257;border-radius:10px;background:#111720;color:white;font-size:20px;cursor:pointer}#wpo-old-page .notice{margin-top:18px;padding:16px 18px;border:1px solid #28436b;border-radius:15px;background:#11223b;color:#c7dbfa}#wpo-old-page .notice strong{display:block;margin-bottom:4px;color:#f2f7ff}#wpo-old-page .notice p{margin:0;color:#9fb1ca}#wpo-old-page .foot{text-align:center;color:#68758a;font-size:12px;margin-top:20px}#wpo-old-page .empty{color:var(--muted);padding:14px}\n@media(max-width:760px){#wpo-old-page .wrap{width:min(100% - 20px,980px);padding-top:20px}#wpo-old-page .hero{padding:21px}#wpo-old-page .stats{grid-template-columns:repeat(2,1fr)}#wpo-old-page .layout{grid-template-columns:1fr}#wpo-old-page .top{margin-bottom:14px}#wpo-old-page .connection>strong{padding-right:0;padding-top:28px}#wpo-old-page .protocol{left:13px;right:auto}#wpo-old-page .row{align-items:flex-start}#wpo-old-page .row strong{max-width:58%}#wpo-old-page .qr-box{align-items:flex-start}#wpo-old-page .apps{grid-template-columns:1fr}}@media(max-width:480px){#wpo-old-page .qr-box{flex-direction:column}#wpo-old-page .qr-box img,#wpo-old-page .qr-empty{width:116px;height:116px}#wpo-old-page .subscription-row{align-items:flex-start;flex-wrap:wrap}#wpo-old-page .sub-value{width:calc(100% - 58px);flex:none}}#wpo-old-page .subscription-row{border-color:#303b4b;border-radius:12px;background:#171d26;padding:13px}#wpo-old-page .sub-icon{width:40px;height:40px;border:1px solid #3266ad;border-radius:10px;background:#132c52;color:#67a6ff;font-size:11px;letter-spacing:.04em}#wpo-old-page .sub-value strong{font-size:13px}#wpo-old-page .sub-value code{margin-top:2px;color:#8795aa;font-size:11px}#wpo-old-page .qr-box{border-color:#315887;border-radius:12px;background:#171d26}#wpo-old-page .qr-box img,#wpo-old-page .qr-empty{border-radius:8px}#wpo-old-page .config-main>div b{border:1px solid #294e82;border-radius:5px;background:#132845;color:#67a6ff}#wpo-old-page .mini{border-radius:8px;background:#171d26}#wpo-old-page .app-recommend{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-top:15px;padding:16px;border:1px solid #315887;border-radius:12px;background:linear-gradient(135deg,#132845,#171d26)}#wpo-old-page .app-recommend strong,#wpo-old-page .app-recommend span{display:block}#wpo-old-page .app-recommend span{margin-top:3px;color:var(--muted);font-size:12px}#wpo-old-page .app-actions{display:flex;gap:8px;flex-wrap:wrap}#wpo-old-page .button-link{text-decoration:none;text-align:center}#wpo-old-page .failover-note{display:flex;align-items:center;gap:9px;margin-top:14px;color:#a9bdd8;font-size:12px}#wpo-old-page .failover-note i{width:8px;height:8px;border-radius:50%;background:#35d399;box-shadow:0 0 0 4px #35d39918}#wpo-old-page .devices{display:grid;gap:9px}#wpo-old-page .device-card{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:13px;border:1px solid #303b4b;border-radius:12px;background:#171d26}#wpo-old-page .device-card.revoked{opacity:.7}#wpo-old-page .device-copy{min-width:0}#wpo-old-page .device-copy strong,#wpo-old-page .device-copy small{display:block}#wpo-old-page .device-copy small{margin-top:3px;color:var(--muted);font-size:11px}#wpo-old-page .device-state{display:inline-block;margin-bottom:5px;color:#51d7aa;font-size:10px;font-weight:800;text-transform:uppercase}#wpo-old-page .revoked .device-state{color:#ff7485}#wpo-old-page .device-actions,#wpo-old-page .device-actions form{display:flex;align-items:center;gap:7px}#wpo-old-page .device-actions input{width:170px;border:1px solid #35445a;border-radius:8px;background:#10161f;color:var(--text);padding:8px 9px;font:inherit;font-size:12px}#wpo-old-page .mini.danger{border-color:#663541;color:#ff7d8c}@media(max-width:650px){#wpo-old-page .app-recommend,#wpo-old-page .device-card{align-items:stretch;flex-direction:column}#wpo-old-page .device-actions,#wpo-old-page .device-actions form{width:100%}#wpo-old-page .device-actions form{flex:1}#wpo-old-page .device-actions input{width:100%;min-width:0}#wpo-old-page .app-actions .button{flex:1}}\n@media(max-width:600px){#wpo-old-page .wrap{width:calc(100% - 20px);padding:12px 0 28px}#wpo-old-page .hero,#wpo-old-page .block{padding:14px}#wpo-old-page .button,#wpo-old-page .tab,#wpo-old-page .mini{min-height:44px}#wpo-old-page .actions,#wpo-old-page .app-actions{gap:7px}#wpo-old-page .stats{gap:8px}#wpo-old-page .stat{padding:10px}#wpo-old-page .stat strong{white-space:normal;overflow-wrap:anywhere}#wpo-old-page .tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}#wpo-old-page .tab{padding:7px 4px;text-align:center;justify-content:center}#wpo-old-page .subscription-row,#wpo-old-page .config-row,#wpo-old-page .device-card{min-width:0}#wpo-old-page .device-actions input{font-size:16px}#wpo-old-page .qr-box,#wpo-old-page .app-recommend{gap:12px}\n}\n\n#wpo-old-page .qr-box svg{width:132px;height:132px;background:white;border-radius:10px;padding:8px} #wpo-old-page [data-support]{color:#72aaff} #wpo-old-page .usage-track{height:7px;border-radius:8px;background:#293445;margin-top:14px;overflow:hidden} #wpo-old-page .usage-track span{display:block;height:100%;background:#3b82f6} body:not(.wpo-classic-sub) #wpo-old-page{display:none} body.wpo-classic-sub #app{display:none!important} @media(hover:hover){#wpo-old-page button:hover,#wpo-old-page .button:hover{transform:translateY(-2px)}}')
    write(target/"wpo-sub.js", '(() => {\n const data=window.__SUB_PAGE_DATA__;\n if(!data||!data.subUrl) return;\n let url;try{url=new URL(data.subUrl);if(![\'https:\',\'http:\'].includes(url.protocol))return;}catch{return;}\n const esc=v=>String(v??\'\').replace(/[&<>"\']/g,c=>({\'&\':\'&amp;\',\'<\':\'&lt;\',\'>\':\'&gt;\',\'"\':\'&quot;\',"\'":\'&#39;\'}[c]));\n const bytes=v=>{let n=Math.max(0,Number(v)||0),i=0;const u=[\'Б\',\'КБ\',\'МБ\',\'ГБ\',\'ТБ\'];while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(i?1:0)+\' \'+u[i];};\n const date=v=>Number(v)>0?new Date(Number(v)).toLocaleString(\'ru-RU\'):\'Без срока\';\n const used=Number(data.usedByte)||((Number(data.downloadByte)||0)+(Number(data.uploadByte)||0));\n const limit=Number(data.totalByte)||0,expiry=(Number(data.expire)||0)*1000;\n const status=!data.enabled?\'Отключена\':expiry&&expiry<=Date.now()?\'Истекла\':limit&&used>=limit?\'Лимит исчерпан\':\'Активна\';\n const title=data.subTitle||\'WPO VPN\';\n const links=Array.isArray(data.links)?data.links.filter(x=>typeof x===\'string\'):[];\n const config=links.map((link,i)=>{let name=\'Подключение \'+(i+1),protocol=\'VPN\';try{const u=new URL(link);protocol=u.protocol===\'vless:\'?\'VLESS Reality\':/^(hysteria2|hy2):$/.test(u.protocol)?\'Hysteria 2\':u.protocol.replace(\':\',\'\').toUpperCase();if(u.hash)name=decodeURIComponent(u.hash.slice(1));}catch{}return {link,name,protocol};});\n const copy=async(btn,value)=>{const old=btn.textContent;try{await navigator.clipboard.writeText(value);btn.textContent=\'Скопировано\';setTimeout(()=>btn.textContent=old,1800);}catch{prompt(\'Скопируйте ссылку\',value);}};\n const stat=(label,value)=>\'<div class="stat"><span>\'+esc(label)+\'</span><strong>\'+esc(value)+\'</strong></div>\';\n const row=(label,value)=>\'<div class="row"><span>\'+esc(label)+\'</span><strong>\'+esc(value)+\'</strong></div>\';\n const mount=()=>{\n  if(document.getElementById(\'wpo-old-page\'))return true;\n  const qr=document.querySelector(\'.sub-qr-code svg\');\n  const app=document.getElementById(\'app\');\n  if(!app||!qr)return false;\n  const page=document.createElement(\'main\');page.id=\'wpo-old-page\';page.className=\'wrap\';\n  page.innerHTML=\'<div class="top"><div class="brand"><div class="mark">WPO</div><span>WEB PANEL ONLINE</span></div><div class="status \'+(status===\'Активна\'?\'ok\':\'off\')+\'"><i class="dot"></i>\'+esc(status)+\'</div></div>\'+\n  \'<section class="hero"><div class="eyebrow">Ваша подписка</div><h1>\'+esc(title)+\'</h1><p class="subline">Все подключения и состояние доступа в одном месте.</p><div class="actions"><button class="button" data-copy-sub>Скопировать ссылку</button><button class="button secondary" data-open-tab="subscription">Показать QR</button><button class="button secondary" data-refresh>Обновить данные</button></div><div class="stats">\'+stat(\'Использовано\',bytes(used))+stat(\'Получено\',\'↓ \'+bytes(data.downloadByte))+stat(\'Отправлено\',\'↑ \'+bytes(data.uploadByte))+stat(\'Осталось дней\',expiry?Math.max(0,Math.ceil((expiry-Date.now())/86400000)):\'∞\')+stat(\'Срок действия\',date(expiry))+stat(\'Лимит трафика\',limit?bytes(used)+\' / \'+bytes(limit):\'Без лимита\')+\'</div>\'+(limit?\'<div class="usage-track"><span style="width:\'+Math.min(100,Math.max(0,used/limit*100))+\'%"></span></div>\':\'\')+\'</section>\'+\n  \'<nav class="tabs" role="tablist"><button class="tab active" data-tab="overview">Обзор</button><button class="tab" data-tab="subscription">Подписка</button><button class="tab" data-tab="configs">Конфиги</button></nav>\'+\n  \'<section class="panel active" data-panel="overview"><div class="layout"><section class="block"><h2>Доступные подключения</h2><div class="connections">\'+(config.map(c=>\'<div class="connection"><div class="protocol">\'+esc(c.protocol)+\'</div><strong>\'+esc(c.name)+\'</strong></div>\').join(\'\')||\'<div class="empty">Нет доступных подключений.</div>\')+\'</div></section><aside class="block"><h2>Информация</h2><div class="details">\'+row(\'Последняя активность\',Number(data.lastOnline)>0?date(data.lastOnline):\'Нет данных\')+row(\'Сервер\',url.hostname)+row(\'Статус\',status)+\'</div></aside></div></section>\'+\n  \'<section class="panel" data-panel="subscription"><div class="block" style="margin-top:18px"><h2>Ссылка подписки</h2><div class="subscription-row"><div class="sub-icon">SUB</div><div class="sub-value"><strong>Подписка</strong><code>\'+esc(url.href)+\'</code></div><button class="button secondary" data-copy-sub>Копировать</button></div><div class="qr-box"><div data-qr-slot></div><div class="qr-copy"><h3>Сканируйте телефоном</h3><p>Откройте сканер QR-кода в VPN-приложении, чтобы добавить подписку.</p></div></div><div class="app-recommend"><div><strong>Добавить в Happ</strong><span>Подключение в одно нажатие</span></div><div class="app-actions"><a class="button button-link" data-happ>Открыть в Happ</a><a class="button secondary button-link" href="https://happ.su/" target="_blank" rel="noopener noreferrer">Скачать приложение</a></div></div><div data-extra-links></div></div></section>\'+\n  \'<section class="panel" data-panel="configs"><div class="block" style="margin-top:18px"><h2>Конфиги в подписке</h2><div class="config-list">\'+(config.map((c,i)=>\'<div class="config-row"><div class="config-main"><div><b>\'+esc(c.protocol)+\'</b></div><strong>\'+esc(c.name)+\'</strong></div><div class="config-actions"><button class="mini" data-config="\'+i+\'">Копировать</button></div></div>\').join(\'\')||\'<div class="empty">Нет конфигов.</div>\')+\'</div></div></section>\'+\n  \'<div class="notice"><strong>Как подключиться</strong><p>Скопируйте ссылку и добавьте её в Happ как подписку.</p><a data-support hidden>Техническая поддержка</a></div><div class="foot">WEB PANEL ONLINE · <button class="mini" data-standard>Другие приложения и QR конфигов</button></div>\';\n  page.querySelector(\'[data-qr-slot]\').append(qr.cloneNode(true));\n  page.querySelector(\'[data-happ]\').href=\'happ://add/\'+url.href;\n  for(const [label,value] of [[\'JSON\',data.subJsonUrl],[\'Clash / Mihomo\',data.subClashUrl]]){if(!value)continue;try{const u=new URL(value);if(![\'http:\',\'https:\'].includes(u.protocol))continue;const btn=document.createElement(\'button\');btn.className=\'mini\';btn.textContent=\'Копировать \'+label;btn.onclick=()=>copy(btn,u.href);page.querySelector(\'[data-extra-links]\').append(btn);}catch{}}\n  try{const support=new URL(data.subSupportUrl);if([\'http:\',\'https:\',\'tg:\'].includes(support.protocol)){const a=page.querySelector(\'[data-support]\');a.href=support.href;a.hidden=false;}}catch{}\n  const activate=name=>{page.querySelectorAll(\'[data-tab]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.tab===name));page.querySelectorAll(\'[data-panel]\').forEach(x=>x.classList.toggle(\'active\',x.dataset.panel===name));};\n  page.querySelectorAll(\'[data-tab]\').forEach(x=>x.onclick=()=>activate(x.dataset.tab));\n  page.querySelector(\'[data-open-tab]\').onclick=()=>activate(\'subscription\');\n  page.querySelectorAll(\'[data-copy-sub]\').forEach(x=>x.onclick=()=>copy(x,url.href));\n  page.querySelectorAll(\'[data-config]\').forEach(x=>x.onclick=()=>copy(x,config[Number(x.dataset.config)].link));\n  page.querySelector(\'[data-refresh]\').onclick=()=>location.reload();\n  page.querySelector(\'[data-standard]\').onclick=()=>{page.remove();document.body.classList.remove(\'wpo-classic-sub\');app.hidden=false;};\n  document.body.append(page);document.body.classList.add(\'wpo-classic-sub\');app.hidden=true;return true;\n };\n if(!mount()){const observer=new MutationObserver(()=>{if(mount())observer.disconnect();});observer.observe(document.body,{childList:true,subtree:true});setTimeout(()=>observer.disconnect(),15000);}\n})();\n')
    write(target/"index.html", """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WPO — Подписка</title><style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(ellipse at top,#243d79,#10182e 65%);color:#edf3ff;font:16px system-ui;padding:24px}main{width:min(100%,520px);background:#192743;border:1px solid #354972;border-radius:24px;padding:36px;box-shadow:0 18px 70px #080e2080}b{font-size:32px;color:#70a4ff;letter-spacing:.08em}h1{font-size:28px;margin:32px 0 12px}p{color:#b9c8e0;line-height:1.7}aside{margin-top:28px;padding:18px;border-radius:12px;background:#111e37;border:1px solid #354972}small{color:#9cb0d1}</style><main><b>WPO</b><h1>Ваша подписка</h1><p>Откройте персональную ссылку, полученную при подключении. На странице будут доступны ваши серверы, трафик, срок действия и настройки подключения.</p><aside>Персональная ссылка необходима для защиты данных подписки.</aside><p><small>Web Panel Online</small></p></main></html>""")

def repair_installation():
    state=json.loads((ROOT/"state.json").read_text())
    node=sites.domain_name(state["node"])
    sites.ensure_node_site(node,ROOT/"sites")
    print("Шаблон сайта установлен: "+node,flush=True)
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
    if state.get("sub"): print("Страница подписки обновлена",flush=True)
    if state.get("panel"):
        try:
            time.sleep(1)
            with urllib.request.urlopen("https://"+state["panel"]+"/",timeout=8) as response:
                html=response.read(2_000_000)
            with urllib.request.urlopen("https://"+state["panel"]+"/wpo-panel.js?v=3",timeout=8) as response:
                js=response.read(100_000)
            if b'/wpo-panel.js?v=3' not in html or b'wpo-node-address' not in js:
                raise RuntimeError("файлы интерфейса не доставлены браузеру")
            print("Файлы интерфейса доступны",flush=True)
        except (OSError,RuntimeError) as error:
            print("Проверка интерфейса: "+str(error),flush=True)
    try:
        index=ROOT/"sites"/node/"index.html"
        with urllib.request.urlopen("https://"+node+"/",timeout=12) as response:
            if response.read(index.stat().st_size+1)!=index.read_bytes():
                raise RuntimeError("HTTPS возвращает другой сайт")
        print("HTTPS сайта ноды проверен: "+node,flush=True)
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
        print("Название подключения: "+name,flush=True)

def update():
    if not (ROOT/"state.json").is_file(): raise RuntimeError("WPO не установлена")
    repair_installation()
    print("Обновление завершено. Без загрузки образа и приложения.",flush=True)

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
    if all(mount in cfg["services"][name]["volumes"] for name in names):
        print("Уже установлена актуальная версия.",flush=True)
        return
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

