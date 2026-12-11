#!/usr/bin/env python3
"""Replace the local XHTTP transport with VLESS Reality on public TCP/443."""
from pathlib import Path
import shutil
import sys

def apply(root):
    root=Path(root)
    def change(name,pairs):
        file=root/name
        source=file.read_text(encoding="utf-8")
        for before,after in pairs:
            if source.count(before)!=1:raise ValueError(f"{name}: unexpected anchor: {before[:150]}")
            source=source.replace(before,after,1)
        file.write_text(source,encoding="utf-8")
    def section(name,start,end,revised):
        file=root/name
        source=file.read_text(encoding="utf-8")
        begin=source.index(start)
        finish=source.index(end,begin+len(start))
        file.write_text(source[:begin]+revised+source[finish:],encoding="utf-8")

    change("wpp_ip_mode.py",[
        ("PORT = 8443\n","PORT = 443\nLISTEN_PORT = 18443\n"),
        ("def is_reality(connection):",'''def public_address(address=None, stored=None):
    if is_ip(address):
        return address
    stored=Path('/etc/web-proxy-panel/mtproto-host') if stored is None else Path(stored)
    try:
        candidate=stored.read_text(encoding='utf-8').strip()
    except OSError:
        candidate=''
    if is_ip(candidate):
        return candidate
    raise ValueError('Не найден публичный IPv4 VPS для REALITY.')

def is_reality(connection):'''),
        ("    if not is_ip(address):\n        raise ValueError('Для REALITY укажите публичный IPv4.')","    address=public_address(address)"),
        ("'tag': 'vless-reality', 'listen': '0.0.0.0', 'port': PORT","'tag': 'vless-reality', 'listen': '127.0.0.1', 'port': LISTEN_PORT"),
    ])
    change("wpp_connections.py",[
        ('        _base("vless-direct", "VLESS REALITY · напрямую" if wpp_ip_mode.ip_mode() else "VLESS XHTTP · напрямую", "vless", route="reality" if wpp_ip_mode.ip_mode() else "direct", fingerprint="chrome", mode="auto", uplink_method="POST"),',
         '        _base("vless-direct", "VLESS Reality", "vless", route="reality", port=wpp_ip_mode.PORT),'),
        ('    if wpp_ip_mode.is_reality(item) and not (wpp_ip_mode.ip_mode() or wpp_ip_mode.REALITY.exists()):\n        raise ConnectionError("REALITY доступен в режиме по IP и сохраняется после добавления домена.")',
         '    if wpp_ip_mode.is_reality(item) and not wpp_ip_mode.REALITY.is_file():\n        raise ConnectionError("Ключи Reality не созданы. Проверьте установку WPO.")'),
    ])
    section("wpp_connections.py",'    if protocol == "vless":\n        route = str(config.get("route", "direct"))','    else:\n        result["config"] = {"port": _integer', '''    if protocol == "vless":
        if config.get("route","reality")!="reality":
            raise ConnectionError("В этой версии WPO поддерживается только VLESS Reality. Старые подключения требуют переноса на новую конфигурацию.")
        if clean_plan(config.get("cascade"))["mode"]!="direct":
            raise ConnectionError("Для VLESS Reality настройте каскад через SSH.")
        result["config"]={"route":"reality","port":wpp_ip_mode.PORT}
        if config.get("ssh_entry"):
            try:result["config"]["ssh_entry"]=ssh_cascade.client_entry(config["ssh_entry"])
            except ssh_cascade.SSHError as exc:raise ConnectionError(str(exc)) from exc
        return result
''')
    section("wpp_connections.py",'    if protocol == "vless" and sig[1] == "cdn":','    mapping = {"vless": "vless-direct"', '''    if protocol=="vless" and sig[1]=="cdn":
        raise ConnectionError("Старое CDN-подключение VLESS не поддерживается.")
''')
    # Keep the existing ID so subscriptions do not need a second default VLESS ID.
    change("install-panel.sh",[
        ('if wpp_ip_mode.is_ip(sys.argv[2]):\n    wpp_ip_mode.ensure_reality(sys.argv[2], xray=sys.argv[3])',
         'wpp_ip_mode.ensure_reality(sys.argv[2], xray=sys.argv[3])'),
        ('    vless=wpp_cascade.relay_clients(cascade_state)\n    vless_reality=[]\n    vless_cdn=[]\n    vless_beget=[]\n    vless_selectel=[]\n    vless_vk=[]\n    vless_timeweb=[]',
         '    vless_reality=wpp_cascade.relay_clients(cascade_state)'),
        ('    if vless_reality:\n        reality=wpp_ip_mode.ensure_reality(wpp_ip_mode.host(),xray=XRAY_BIN)',
         '    if reality_ids or vless_reality:\n        reality=wpp_ip_mode.ensure_reality(wpp_ip_mode.host(),xray=XRAY_BIN)'),
        ('    direct_connection=next((item for item in registry["connections"] if wpp_connections._xray_bucket(item)=="direct"),{})\n    wpp_cascade.check_relay_listener(config,cascade_state,wpp_connections.inbound_tag(direct_connection) if direct_connection else "vless-xhttp")',
         '    wpp_cascade.check_relay_listener(config,cascade_state,"vless-reality")'),
        ('    caddy_text=wpp_cdn_doctor.connection_routes(caddy_text,xray_path,registry)',
         '    caddy_text=wpp_cdn_doctor.connection_routes(caddy_text,xray_path,registry)'),
        ('if p in {2398,443,8080,8081,8090} or p in used',
         'if p in {2398,443,8080,8081,8090,9443,wpp_ip_mode.LISTEN_PORT} or p in used'),
        ('            if route_mode=="xhttp":','            if route_mode=="xhttp":') if False else
        ('"route":form.get("route","direct"),"provider":provider,','"route":form.get("route","reality"),"provider":provider,'),
    ])
    section("install-panel.sh",'            profile=u.get("cdn") if isinstance(u.get("cdn"),dict) else {}\n            if profile.get("enabled")','        elif protocol=="hysteria":',
         '            raise RuntimeError("Найден устаревший VLESS-профиль. Выберите VLESS Reality.")\n')
    section("install-panel.sh",'    if vless:\n        inbounds.append({','    if hysteria:\n',
         '')
    section("install-panel.sh",'        if wpp_ip_mode.ip_mode():\n            if str(options.get("vless_route","direct"))=="cdn":','    elif protocol=="hysteria":',
         '''        if str(options.get("vless_route","reality"))!="reality":
            raise ValueError("Выберите VLESS Reality.")
        u.setdefault("connection_id","vless-direct")
''')
    section("install-panel.sh",'        route=cdn.vless_route(DOMAIN,user.get("cdn") if user else None)','    if protocol=="hysteria":\n        route=connection_store.ssh_cascade.apply_client',
         '        raise RuntimeError("Профиль VLESS Reality не найден.")\n')
    section("install-panel.sh",'def cascade_description():','def cascade_apply_runtime():',
         '''def cascade_description():
    reality=wpp_ip_mode.load_reality()
    inbound=wpp_ip_mode.inbound(reality,[])
    return {"ok":True,"capabilities":[wpp_cascade.CAPABILITY],
            "listener_hash":wpp_cascade.listener_hash(inbound),
            "endpoint":wpp_cascade.endpoint({"host":cascade_domain(),
                "address":reality["address"],"port":wpp_ip_mode.PORT,
                "server_name":reality["server_name"],"public_key":reality["public_key"],
                "short_id":reality["short_id"]},with_key=False)}

''')
    # Strip the managed legacy Caddy routes on both install and runtime refresh.
    change("install-panel.sh",[
        ('s = s[:m.start()] + route + s[m.start():]',
         '''s = s[:m.start()] + route + s[m.start():]
s = wpp_cdn_doctor.connection_routes(s,xray_path,{"connections":[]})''')
    ])
    section("wpp_cdn_doctor.py",'def connection_routes(text, xray_path, registry):','def _atomic_write(',
         '''def connection_routes(text, xray_path, registry):
    value=remove_caddy_probe(text)
    return re.sub(r"(?ms)^[ \\t]*# WPP XRAY ROUTES BEGIN[ \\t]*\\n.*?^[ \\t]*# WPP XRAY ROUTES END[ \\t]*\\n?", "",value)

def repair_caddy_text(text, xray_path):
    return connection_routes(text,xray_path,{"connections":[]})

''')
    # Managed inter-panel relay links used the withdrawn transport. Keep
    # Hysteria panel cascades working over authenticated Reality relay links.
    change("wpp_cascade.py",[
        ("CAPABILITY = 'cascade-v1'","CAPABILITY = 'cascade-reality-v1'"),
        ("from wpp_ip_mode import is_ip, is_reality","from wpp_ip_mode import is_ip, is_reality, DOMAIN_RE, KEY_RE, FLOW, load_reality"),
    ])
    section("wpp_cascade.py",'def endpoint(raw, with_key=True):','def relay_key(value):',
         '''def endpoint(raw, with_key=True):
    if not isinstance(raw,dict):raise CascadeError('Нода вернула некорректное подключение Reality.')
    host=hostname(raw.get('host',''))
    address=raw.get('address','')
    sni=raw.get('server_name','')
    public=raw.get('public_key','')
    short=raw.get('short_id','')
    if not (isinstance(address,str) and is_ip(address) and raw.get('port')==443
            and isinstance(sni,str) and DOMAIN_RE.fullmatch(sni)
            and isinstance(public,str) and KEY_RE.fullmatch(public)
            and isinstance(short,str) and re.fullmatch(r'[0-9a-f]{16}',short)):
        raise CascadeError('Некорректные параметры Reality на ноде. Обновите все ноды WPO.')
    result={'host':host,'address':address,'port':443,'server_name':sni,'public_key':public,'short_id':short}
    if with_key:result['uuid']=relay_key(raw.get('uuid'))
    return result


''')
    section("wpp_cascade.py",'def outbound(tag, target):','def hysteria_outbound(',
         '''def outbound(tag,target):
    target=endpoint(target)
    return {'tag':tag,'protocol':'vless',
            'settings':{'vnext':[{'address':target['address'],'port':443,
                                 'users':[{'id':target['uuid'],'encryption':'none','flow':FLOW}]}]},
            'streamSettings':{'network':'raw','security':'reality',
                'realitySettings':{'serverName':target['server_name'],'fingerprint':'chrome',
                                   'password':target['public_key'],'shortId':target['short_id']}}}


''')
    section("wpp_cascade.py",'    path = inbound.get(\'streamSettings\', {}).get(\'xhttpSettings\', {}).get(\'path\')','\n\nclass Controller:',
         '''    for relay in state['relays'].values():
        if relay.get('probe_only'):
            continue
        pinned=relay.get('local_endpoint')
        if pinned:
            expected=endpoint(pinned,with_key=False)
            cfg=load_reality()
            if any(expected[k]!=cfg[k] for k in ('address','server_name','public_key','short_id')):
                raise CascadeError('Параметры Reality используются каскадом. Сначала отключите цепочку.')
        if relay.get('listener_hash') and relay['listener_hash']!=listener_hash(inbound):
            raise CascadeError('Транспорт Reality используется каскадом. Сначала отключите цепочку.')
''')
    # No editor option may create an XHTTP/CDN local connection.
    file=root/"wpp_ui.py"
    source=file.read_text(encoding="utf-8")
    source=source.replace("VLESS XHTTP: подключение напрямую или через выбранный CDN.","VLESS Reality: защищённое TCP-подключение через порт 443.")
    source=source.replace("VLESS XHTTP","VLESS Reality").replace("VLESS REALITY","VLESS Reality")
    source=source.replace('<option value="direct">Напрямую · XHTTP</option><option value="reality">REALITY · TCP 8443</option><option value="cdn">Через CDN</option>',
                          '<option value="reality">VLESS Reality · TCP 443</option>')
    source=source.replace("set('route',c.route||(route.dataset.ipMode==='1'?'reality':'direct'));","set('route','reality');")
    source=source.replace("Путь XHTTP, локальный порт, tag и настройки транспорта сохраняются; Caddy и ссылки обновляются вместе с ними.","Локальный порт, tag и параметры транспорта сохраняются.")
    source=source.replace("Для VLESS сохраняется схема XHTTP → Caddy (TLS на Caddy).","Ключи Reality управляются панелью и не выводятся в редактор.")
    source=source.replace("Панель работает по IP. VLESS использует REALITY.","Панель работает по IP. Доступен VLESS Reality.")
    source=source.replace("('cdn-doctor','CDN Doctor','search'),","")
    source=source.replace(" · WPP</title>"," · WPO</title>")
    file.write_text(source,encoding="utf-8")
    for name in ("wpp_cascade_ui.py","frontend/cascade/editor.html","frontend/cascade/production.js"):
        file=root/name
        source=file.read_text(encoding="utf-8").replace("VLESS XHTTP","VLESS Reality").replace("VLESS REALITY","VLESS Reality")
        file.write_text(source,encoding="utf-8")
    change("install-webproxy-core.sh",[
        ("REALITY (8443/tcp)","Reality (443/tcp)")
    ])
    change("install-final.sh",[
        ('wpp_progress 92 "Проверка служб"',
         '''wpp_progress 92 "Настройка TCP/443 для Reality"
apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends haproxy
python3 "$BASE/wpo_gateway.py"
wpp_progress 94 "Проверка служб"''')
    ])
    change("uninstall-web-proxy.sh",[
        ('  tproxy-panel.service web-proxy-panel.service web-proxy-panel-mtproxy.service \\',
         '  wpo-gateway.service tproxy-panel.service web-proxy-panel.service web-proxy-panel-mtproxy.service \\'),
        ('  /etc/systemd/system/tproxy-panel.service \\',
         '  /etc/systemd/system/wpo-gateway.service \\\n  /etc/systemd/system/tproxy-panel.service \\')
    ])
    shutil.copyfile(Path(__file__).with_name("wpo_gateway.py"),root/"wpo_gateway.py")

if __name__=="__main__":apply(sys.argv[1])
