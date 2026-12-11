#!/usr/bin/env python3
"""WPO dual VLESS transports. Preserve existing connection IDs and keys."""
from pathlib import Path
import sys

def apply(root):
    root=Path(root)
    def change(name, pairs):
        file=root/name
        source=file.read_text(encoding="utf-8")
        for before,after in pairs:
            if source.count(before)!=1:
                raise ValueError(f"{name}: expected one anchor: {before[:120]}")
            source=source.replace(before,after,1)
        file.write_text(source,encoding="utf-8")

    change("wpp_ip_mode.py",[
        ("def is_reality(connection):",'''def public_address(address=None, stored=None):
    """Use the verified public IPv4 recorded by the core installer, not CDN DNS."""
    if is_ip(address):
        return address
    stored=Path('/etc/web-proxy-panel/mtproto-host') if stored is None else Path(stored)
    try:
        candidate=stored.read_text(encoding='utf-8').strip()
    except OSError:
        candidate=''
    if is_ip(candidate):
        return candidate
    raise ValueError('Не найден публичный IPv4 VPS для REALITY. Проверьте адрес сервера.')

def is_reality(connection):'''),
        ("    if not is_ip(address):\n        raise ValueError('Для REALITY укажите публичный IPv4.')",
         "    address=public_address(address)")
    ])
    change("wpp_connections.py",[
        ('        _base("vless-direct", "VLESS REALITY · напрямую" if wpp_ip_mode.ip_mode() else "VLESS XHTTP · напрямую", "vless", route="reality" if wpp_ip_mode.ip_mode() else "direct", fingerprint="chrome", mode="auto", uplink_method="POST"),',
         '        _base("vless-reality", "VLESS TCP REALITY · напрямую", "vless", route="reality", port=wpp_ip_mode.PORT),\n        _base("vless-direct", "VLESS XHTTP · напрямую", "vless", route="direct", fingerprint="chrome", mode="auto", uplink_method="POST"),'),
        ('        if wpp_ip_mode.ip_mode():\n            if route == "cdn": raise ConnectionError("В режиме по IP CDN недоступен. Добавьте домен.")\n            route = "reality"',
         '        if wpp_ip_mode.ip_mode() and route == "cdn":\n            raise ConnectionError("В режиме по IP CDN недоступен. Добавьте домен.")'),
        ('    for base in defaults():\n        if base["id"] not in current and base["id"] not in deleted: current[base["id"]] = base; changed = True',
         '''    # Older IP installations used vless-direct for REALITY. Never change
    # its route or invalidate existing subscriptions. Add XHTTP under a new ID.
    legacy_reality=wpp_ip_mode.is_reality(current.get("vless-direct"))
    for base in defaults():
        if legacy_reality and base["id"]=="vless-reality":
            continue
        if legacy_reality and base["id"]=="vless-direct":
            base={**base,"id":"vless-xhttp"}
        if base["id"] not in current and base["id"] not in deleted:
            current[base["id"]] = base; changed = True'''),
        ('    data = {"schema": SCHEMA, "connections": list(current.values()), "deleted": sorted(deleted)}',
         '''    ordered=sorted(current.values(),key=lambda row: 0 if wpp_ip_mode.is_reality(row) else 1 if row.get("protocol")=="vless" else 2)
    changed=changed or list(current.values())!=ordered
    data = {"schema": SCHEMA, "connections": ordered, "deleted": sorted(deleted)}'''),
        ('    if wpp_ip_mode.is_reality(item) and not (wpp_ip_mode.ip_mode() or wpp_ip_mode.REALITY.exists()):\n        raise ConnectionError("REALITY доступен в режиме по IP и сохраняется после добавления домена.")',
         '    if wpp_ip_mode.is_reality(item) and not wpp_ip_mode.REALITY.is_file():\n        raise ConnectionError("Ключи REALITY не созданы. Проверьте установку WPO.")')
    ])
    change("install-panel.sh",[
        ('if wpp_ip_mode.is_ip(sys.argv[2]):\n    wpp_ip_mode.ensure_reality(sys.argv[2], xray=sys.argv[3])',
         'wpp_ip_mode.ensure_reality(sys.argv[2], xray=sys.argv[3])'),
        ('            u.setdefault("connection_id","vless-direct")',
         '            if not connection_id:\n                registry=wpp_connections.ensure(CONNECTIONS,d["users"],persist=False)\n                preferred=next((row for row in registry["connections"] if wpp_ip_mode.is_reality(row) and row.get("enabled")),None)\n                if preferred: u["connection_id"]=preferred["id"]'),
        ('if p in {2398,443,8080,8081,8090} or p in used',
         'if p in {2398,443,8080,8081,8090,wpp_ip_mode.PORT} or p in used')
    ])
    change("wpp_ui.py",[
        ("set('route',c.route||(route.dataset.ipMode==='1'?'reality':'direct'));",
         "set('route',c.route||'reality');"),
        (r"if(ip){for(const option of route.options)option.disabled=option.value!==\'reality\';",
         r"if(ip){for(const option of route.options)option.disabled=option.value===\'cdn\';"),
        (r"const observer=new MutationObserver(()=>{if(ip&&route.value!==\'reality\'){route.value=\'reality\';route.dispatchEvent(new Event(\'change\',{bubbles:true}));}});",
         r"const observer=new MutationObserver(()=>{if(ip&&route.value===\'cdn\'){route.value=\'reality\';route.dispatchEvent(new Event(\'change\',{bubbles:true}));}});"),
        ("if item.get('id') in ('vless-direct','hysteria-primary') else ''",
         "if item.get('id') in ('vless-reality','vless-direct','vless-xhttp','hysteria-primary') else ''"),
        ("'VLESS REALITY' if reality else protocol_names.get(protocol,protocol)",
         "'VLESS TCP REALITY' if reality else protocol_names.get(protocol,protocol)"),
        ("Панель работает по IP. VLESS использует REALITY.",
         "Панель работает по IP. Доступны VLESS REALITY и XHTTP; для CDN требуется домен.")
    ])

if __name__=="__main__":
    apply(sys.argv[1])
