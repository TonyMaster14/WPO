#!/usr/bin/env python3
"""Wire the original WPO dashboard/sidebar into the authenticated engine shell."""
from pathlib import Path
import shutil
import sys

def apply(root):
    root=Path(root)
    file=root/"install-panel.sh"
    s=file.read_text(encoding="utf-8")
    def once(before,after):
        nonlocal s
        if s.count(before)!=1:raise ValueError("WPO dashboard anchor changed: "+before)
        s=s.replace(before,after,1)
    if s.count("for module in wpo_sapphire.py wpp_subscriptions.py ")!=2:raise ValueError("Install layout changed")
    s=s.replace("for module in wpo_sapphire.py wpp_subscriptions.py ","for module in wpo_overview.py wpo_sapphire.py wpp_subscriptions.py ")
    once("import wpp_metrics as server_metrics\n","import wpp_metrics as server_metrics\nimport wpo_overview\n")
    once("    return page_layout(title,body,PANEL_PATH,active,DOMAIN)\n","    return wpo_overview.decorate(page_layout(title,body,PANEL_PATH,active,DOMAIN),active)\n")
    once('        if not self.require_panel_session(path): return\n\n        if wpp_ip_mode.is_ip(DOMAIN)', '        if not self.require_panel_session(path): return\n        if path==PANEL_PATH+"/wpo-overview":\n            self.send_json(wpo_overview.overview()); return\n\n        if wpp_ip_mode.is_ip(DOMAIN)')
    once('            self.send_html(login_ui(PANEL_PATH)); return','            self.send_html(wpo_overview.login()); return')
    file.write_text(s,encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("wpo_overview.py"),root/"wpo_overview.py")

if __name__=="__main__":apply(sys.argv[1])
