"""Read-only WPO Sapphire view for the new engine. Never provisions credentials."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit, urlencode
import wpp_access
import wpp_external_subscriptions as external
from wpp_subscriptions import IMPORT_PROTOCOLS

ROOT = Path(__file__).resolve().parent / "wpo-sapphire"
ASSET_PREFIX = "/wpp-sub/_sapphire/assets/"
MIME = {".js":"application/javascript; charset=utf-8", ".css":"text/css; charset=utf-8",
        ".svg":"image/svg+xml", ".png":"image/png", ".webp":"image/webp",
        ".woff2":"font/woff2", ".woff":"font/woff", ".ttf":"font/ttf",
        ".json":"application/json"}

def snapshot(subscription, profiles, traffic_state, public_url):
    account_ids = wpp_access.subscription_ids({"users":profiles}, subscription)
    totals = wpp_access.period_totals(subscription, wpp_access.totals(account_ids,traffic_state))
    devices = [d for d in subscription.get("devices", []) if isinstance(d,dict) and not d.get("revoked")]
    limit = max(0,int(subscription.get("max_devices",0) or 0))
    data = {"sId":str(subscription["id"]), "enabled":bool(subscription.get("enabled",True)),
            "subTitle":str(subscription.get("name") or "VPN"), "subUrl":public_url,
            "downloadByte":totals["down"], "uploadByte":totals["up"], "usedByte":totals["up"]+totals["down"],
            "totalByte":max(0,int(subscription.get("traffic_limit_bytes",0) or 0)),
            "expire":max(0,int(subscription.get("expires_at",0) or 0)), "subUpdates":6,
            "deviceSummary":{"limit":limit,"registered":len(devices) if limit else 0,
            "devices":[{"model":str(d.get("name") or "Устройство"),"os":"","app":"","appVersion":"",
                        "lastSeen":max(0,int(d.get("last_seen",0) or 0))*1000} for d in devices] if limit else []}}
    specs=[c for c in subscription.get("connections",[]) if isinstance(c,dict)]
    can_import=any(c.get("protocol") in IMPORT_PROTOCOLS for c in specs)
    has_external=external.configured(subscription)
    parts=urlsplit(public_url)
    def variant(**query):
        return urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),""))
    # External feeds may contain protocols that the Xray JSON exporter cannot
    # express. Never advertise an explicit JSON link that silently drops them.
    if can_import and not has_external:
        data["subJsonUrl"]=variant(format="json")
    if can_import or has_external:
        data["subLinksUrl"]=variant(format="links")
    elif specs:
        data["subUrl"]=""
    if any(c.get("protocol") not in IMPORT_PROTOCOLS for c in specs):
        data["manualConfigsUrl"]=variant(view="configs")
    return data

def render(subscription, profiles, traffic_state, public_url="", *unused):
    data = snapshot(subscription,profiles,traffic_state,public_url)
    # Escape script terminators even if a subscription name contains HTML.
    payload=json.dumps(data,ensure_ascii=True,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    template=(ROOT/"subpage.html").read_text(encoding="utf-8")
    if template.count("</head>")!=1:
        raise ValueError("Invalid Sapphire HTML")
    script='<script>window.__SUB_PAGE_DATA__='+payload+';</script>'
    return template.replace("</head>",script+"</head>",1)

def asset(path):
    if not path.startswith(ASSET_PREFIX):
        return None
    name=path[len(ASSET_PREFIX):]
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,255}",name) or ".." in name:
        return None
    root=(ROOT/"assets").resolve()
    file=(root/name).resolve()
    mime=MIME.get(file.suffix)
    if not mime or file.parent!=root or not file.is_file():
        return None
    return file.read_bytes(),mime
