#!/usr/bin/env python3
"""Integrate the compiled, original Sapphire frontend with pinned engine."""
import argparse
from pathlib import Path
import shutil

def apply(root, overlay):
    root=Path(root)
    file=root/"install-panel.sh"
    source=file.read_text(encoding="utf-8")
    def once(before,after):
        nonlocal source
        if source.count(before)!=1:
            raise ValueError("Unexpected upstream integration anchor: "+before)
        source=source.replace(before,after,1)
    if source.count("for module in wpp_subscriptions.py ")!=2:
        raise ValueError("Unexpected module installation layout")
    source=source.replace("for module in wpp_subscriptions.py ","for module in wpo_sapphire.py wpp_subscriptions.py ")
    once('install -d -o root -g root -m 0755 "$APP_DIR/cascade-ui"\n',
         '[[ -s "$BASE/wpo-sapphire/subpage.html" ]] || die "WPO Sapphire build missing"\n'
         'install -d -o root -g root -m 0755 "$APP_DIR/wpo-sapphire"\n'
         'cp -a "$BASE/wpo-sapphire/." "$APP_DIR/wpo-sapphire/"\n'
         'chown -R root:root "$APP_DIR/wpo-sapphire"\n'
         'find "$APP_DIR/wpo-sapphire" -type d -exec chmod 0755 {} +\n'
         'find "$APP_DIR/wpo-sapphire" -type f -exec chmod 0644 {} +\n'
         'install -d -o root -g root -m 0755 "$APP_DIR/cascade-ui"\n')
    once('from wpp_subscription_dashboard import render as subscription_dashboard\n',
         'from wpp_subscription_dashboard import render as upstream_subscription_dashboard\n'
         'from wpo_sapphire import render as subscription_dashboard, snapshot as sapphire_snapshot, manual_config as sapphire_manual_config, asset as sapphire_asset, ASSET_PREFIX\n')
    once('        if path.startswith(SUB_PREFIX):\n',
         '        if path.startswith(ASSET_PREFIX):\n'
         '            result=sapphire_asset(path)\n'
         '            if result is None: self.send_data("Not found",404); return\n'
         '            body,mime=result\n'
         '            self.send_response(200); self.send_header("Content-Type",mime)\n'
         '            self.send_header("Content-Length",str(len(body))); self.send_header("Cache-Control","public, max-age=3600")\n'
         '            self.send_header("X-Content-Type-Options","nosniff"); self.end_headers(); self.wfile.write(body); return\n'
         '        if path.startswith(SUB_PREFIX):\n')
    once('            if not client_request and "text/html" in self.headers.get("Accept","").lower():\n',
         '            if requested_format=="manual":\n'
         '                try:\n'
         '                    cid=parse_qs(urlparse(self.path).query).get("connection",[""])[0]\n'
         '                    data=sapphire_manual_config(subscription,users(),traffic(),cid,proxy_connection,\n'
         '                        lambda p:proxy_link(p["protocol"],p["secret"],p["backend_port"],proxy_connection_name(p,p["protocol"]),p.get("username","")),\n'
         '                        lambda p,c:extra_protocols.native_client_link(p,c,DOMAIN))\n'
         '                    self.send_json(data); return\n'
         '                except (PermissionError,LookupError):self.send_json({"error":"manual_unavailable"},404); return\n'
         '                except (RuntimeError,ValueError,OSError):self.send_json({"error":"manual_unavailable"},503); return\n'
         '            if requested_format=="info":\n'
         '                self.send_json(sapphire_snapshot(subscription,users(),traffic(),subscription_public_url(DOMAIN,subscription))); return\n'
         '            if not client_request and "text/html" in self.headers.get("Accept","").lower():\n'
         '                if requested_view!="configs":\n'
         '                    self.send_html(subscription_dashboard(subscription,users(),traffic(),subscription_public_url(DOMAIN,subscription))); return\n')
    once('                self.send_html(subscription_dashboard(subscription,dashboard_profiles,traffic(),subscription_url,qr_data,config_items,logo_data,action_url,action_token)); return\n',
         '                self.send_html(upstream_subscription_dashboard(subscription,dashboard_profiles,traffic(),subscription_url,qr_data,config_items,logo_data,action_url,action_token)); return\n')
    shutil.copyfile(overlay,root/"wpo_sapphire.py")
    file.write_text(source,encoding="utf-8")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("upstream",type=Path)
    p.add_argument("--overlay",type=Path,default=Path(__file__).with_name("wpo_sapphire.py"))
    a=p.parse_args()
    apply(a.upstream,a.overlay)
