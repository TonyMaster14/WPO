"""Authenticated WPO dashboard adapter; no old backend or credentials."""
import time
from pathlib import Path
import re
import wpp_metrics

def count_sockets(protocol, proc=Path("/proc")):
    count=0
    for name in (protocol,protocol+"6"):
        try:
            rows=(proc/"net"/name).read_text(encoding="ascii").splitlines()[1:]
        except FileNotFoundError:
            if name==protocol:return None
            continue
        except OSError:
            return None
        count+=sum(1 for row in rows if row.strip())
    return count

def overview():
    data=wpp_metrics.dashboard_data(1)
    raw=data.get("latest",{})
    if not raw or not 0<=time.time()-raw.get("time",0)<180:
        return {"latest":{},"history":[]}
    keys=("time","cpu","cores","ram_total","ram_used","swap_total","swap_used","disk_total","disk_used","uptime","up","down","up_rate","down_rate","services")
    latest={k:raw.get(k) for k in keys}
    latest.update(tcp_count=count_sockets("tcp"),udp_count=count_sockets("udp"))
    return {"latest":latest,"history":[{k:p.get(k) for k in ("time","cpu","up_rate","down_rate")} for p in data.get("history",[])]}

def decorate(markup,active):
    template=(Path(__file__).resolve().parent/"wpo-sapphire"/"engine-panel.html").read_text(encoding="utf-8")
    assets=re.findall(r'<(?:script|link)\b[^>]*(?:src|href)="/wpp-sub/_sapphire/assets/[^"]+"[^>]*>(?:</script>)?',template)
    if not any(a.startswith("<script") for a in assets):raise ValueError("WPO dashboard asset missing")
    if markup.count('<div class="workspace">')!=1:raise ValueError("WPO shell anchor changed")
    markup=markup.replace('<div class="workspace">','<div id="wpo-engine-sidebar"></div><div class="workspace">',1)
    if active=="dashboard":
        markup=markup.replace("<main>","<main><div id=\"wpo-engine-dashboard\"></div><details class=\"wpo-native-controls\"><summary>Управление службами и дополнительные данные</summary>",1).replace("</main>","</details></main>",1)
    return markup.replace("</head>","".join(assets)+"</head>",1)
