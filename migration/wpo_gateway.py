#!/usr/bin/env python3
"""Public TCP/443 TLS multiplexer for WPO. Private backends never bind public IP."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import wpp_ip_mode as ip

CADDY=Path("/etc/caddy/Caddyfile")
CONFIG=Path("/etc/web-proxy-panel/wpo-gateway.cfg")
UNIT=Path("/etc/systemd/system/wpo-gateway.service")
BACKUP=Path("/etc/web-proxy-panel/caddy-before-wpo-gateway")
HTTPS_PORT=9443
MARKER="# WPO TLS GATEWAY"
SERVICE="""[Unit]
Description=WPO TCP 443 TLS gateway
After=network-online.target caddy.service
Wants=network-online.target
[Service]
Type=simple
ExecStartPre=/usr/sbin/haproxy -c -f /etc/web-proxy-panel/wpo-gateway.cfg
ExecStart=/usr/sbin/haproxy -W -db -f /etc/web-proxy-panel/wpo-gateway.cfg
Restart=on-failure
RestartSec=2
NoNewPrivileges=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
"""

def remove_legacy_routes(text):
    import wpp_cdn_doctor
    text=wpp_cdn_doctor.remove_caddy_probe(text)
    return re.sub(r"(?ms)^[ \t]*# WPP XRAY ROUTES BEGIN[ \t]*\n.*?^[ \t]*# WPP XRAY ROUTES END[ \t]*\n?", "",text)

def caddy_text(text):
    text=remove_legacy_routes(text)
    text=re.sub(r"(?ms)^[ \t]*# WPO TLS GATEWAY BEGIN[ \t]*\n.*?^[ \t]*# WPO TLS GATEWAY END[ \t]*\n?","",text)
    if not re.match(r"\s*\{",text):
        raise ValueError("Не найден глобальный блок Caddy.")
    if re.search(r"(?m)^\s*(https_port|default_bind)\s",text):
        raise ValueError("Нестандартные порты Caddy: требуется чистый VPS.")
    point=text.index("{")+1
    block=f"""
    {MARKER} BEGIN
    https_port {HTTPS_PORT}
    default_bind 127.0.0.1
    servers 127.0.0.1:{HTTPS_PORT} {{
        protocols h1 h2
        listener_wrappers {{
            proxy_protocol {{
                timeout 2s
                allow 127.0.0.1/32
                fallback_policy reject
            }}
            tls
        }}
    }}
    {MARKER} END
"""
    return text[:point]+block+text[point:].lstrip("\r\n")

def haproxy_text(target=ip.TARGET,public_port=443,caddy_port=HTTPS_PORT,reality_port=ip.LISTEN_PORT):
    if not ip.DOMAIN_RE.fullmatch(target):
        raise ValueError("Некорректное имя REALITY.")
    for port in (public_port,caddy_port,reality_port):
        if type(port) is not int or not 1<=port<=65535:raise ValueError("Invalid gateway port")
    if len({public_port,caddy_port,reality_port})!=3:raise ValueError("Conflicting gateway ports")
    return f"""global
    user haproxy
    group haproxy
    maxconn 8192
defaults
    mode tcp
    timeout connect 5s
    timeout client 1h
    timeout server 1h
frontend wpo_tls
    bind 0.0.0.0:{public_port}
    tcp-request inspect-delay 5s
    tcp-request content accept if {{ req.ssl_hello_type 1 }}
    use_backend wpo_reality if {{ req.ssl_sni -i {target} }}
    default_backend wpo_https
backend wpo_reality
    server reality 127.0.0.1:{reality_port}
backend wpo_https
    server caddy 127.0.0.1:{caddy_port} send-proxy-v2
"""

def run(*args,timeout=60):
    return subprocess.run(args,check=True,timeout=timeout,capture_output=True,text=True).stdout

def validate_adapted(config):
    app=config.get("apps",{}).get("http",{})
    if app.get("https_port")!=HTTPS_PORT:raise ValueError("Caddy HTTPS internal port is not configured")
    servers=app.get("servers",{})
    if not servers:raise ValueError("No HTTPS listener")
    for server in servers.values():
        if server.get("listen")!=[f"127.0.0.1:{HTTPS_PORT}"]:
            raise ValueError("Unexpected public Caddy listener; refusing to switch 443")
        wrappers=[row.get("wrapper") for row in server.get("listener_wrappers",[])]
        if wrappers[:2]!=["proxy_protocol","tls"]:raise ValueError("Caddy PROXY protocol wrapper missing")
        if "h3" in server.get("protocols",[]):raise ValueError("Unexpected HTTP/3 listener")

def install():
    if Path("/etc/web-proxy-panel/caddy-owned").read_text().strip()!="WEB_PANEL_PROXY_V2_CADDY_OWNER":
        raise ValueError("WPO 443 requires a dedicated clean VPS, not shared Caddy.")
    unit=Path("/etc/systemd/system/tproxy-panel.service").read_text()
    domain=ip.read_env(unit,"WEBPROXY_DOMAIN")
    panel=ip.read_env(unit,"WEBPROXY_PANEL_PATH")
    if not (ip.is_ip(domain) or ip.DOMAIN_RE.fullmatch(domain)) or domain==ip.TARGET or not re.fullmatch(r"/panel-[a-z0-9-]{3,64}",panel):
        raise ValueError("Invalid panel domain or path")
    reality=ip.load_reality()
    if reality["server_name"]==domain:raise ValueError("Panel domain conflicts with REALITY server name")
    before=CADDY.read_bytes()
    if MARKER.encode() in before or UNIT.exists():
        raise ValueError("Gateway already configured. In-place reinstall is not supported.")
    revised=caddy_text(before.decode("utf-8"))
    # Validate both configurations before changing the listening port.
    with tempfile.NamedTemporaryFile("w",suffix=".Caddyfile",dir=CADDY.parent) as stage:
        stage.write(revised);stage.flush()
        adapted=json.loads(run("caddy","adapt","--config",stage.name,"--adapter","caddyfile"))
        validate_adapted(adapted)
        run("caddy","validate","--config",stage.name,"--adapter","caddyfile")
    ip.atomic(CONFIG,haproxy_text(reality["server_name"]).encode())
    run("/usr/sbin/haproxy","-c","-f",str(CONFIG))
    ip.atomic(BACKUP,before)
    ip.atomic(UNIT,SERVICE.encode(),0o644)
    try:
        ip.atomic(CADDY,revised.encode())
        run("systemctl","daemon-reload")
        run("systemctl","restart","caddy.service")
        run("systemctl","enable","--now","wpo-gateway.service")
        reply=run("curl","-q","--noproxy","*","-fsS","--retry","5","--retry-all-errors","--retry-delay","1","--max-time","8","--resolve",f"{domain}:443:127.0.0.1",f"https://{domain}{panel}/__health",timeout=60)
        if reply.strip()!="OK":raise ValueError("Public HTTPS health check failed")
    except BaseException:
        subprocess.run(["systemctl","disable","--now","wpo-gateway.service"],check=False)
        ip.atomic(CADDY,before)
        UNIT.unlink(missing_ok=True)
        CONFIG.unlink(missing_ok=True)
        run("systemctl","daemon-reload")
        run("systemctl","restart","caddy.service")
        raise
    print("WPO: REALITY и HTTPS доступны через публичный TCP/443.")

if __name__=="__main__":
    install()
