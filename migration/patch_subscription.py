#!/usr/bin/env python3
"""WPO build 91: apply a narrow, fail-closed patch to the pinned WPP engine."""
import argparse
from pathlib import Path

def apply(root):
    path = Path(root) / "install-panel.sh"
    source = path.read_text(encoding="utf-8")
    start = source.index("    def serve_subscription(self,locator):\n")
    end = source.index("    def serve_direct_profile(self,token):\n", start)
    old = source[start:end]
    body = old

    def replace_once(before, after):
        nonlocal body
        if body.count(before) != 1:
            raise ValueError("Upstream subscription code changed; review WPO patch: " + before)
        body = body.replace(before, after, 1)

    replace_once(
        '            if "text/html" in self.headers.get("Accept",""):\n',
        '            subscription_agent=self.headers.get("User-Agent","").lower()\n'
        '            requested_format=parse_qs(urlparse(self.path).query).get("format",[""])[0].lower()\n'
        '            explicit_json=requested_format in ("xray","xray-json","json")\n'
        '            requested_view=parse_qs(urlparse(self.path).query).get("view",[""])[0].lower()\n'
        '            client_request=("happ" in subscription_agent or "incy" in subscription_agent or "hiddify" in subscription_agent\n'
        '                            or explicit_json or requested_format=="links" or requested_view=="raw")\n'
        '            if not client_request and "text/html" in self.headers.get("Accept","").lower():\n'
    )
    replace_once(
        '            subscription_agent=self.headers.get("User-Agent","").lower()\n'
        '            happ="happ" in subscription_agent\n',
        '            happ="happ" in subscription_agent\n'
    )
    replace_once(
        '            requested_format=parse_qs(urlparse(self.path).query).get("format",[""])[0].lower()\n'
        '            has_external=external_subs.configured(subscription)\n'
        '            failover=bool(subscription.get("failover_enabled",True)) and len(lines)>1\n'
        '            explicit_json=requested_format in ("xray","xray-json","json")\n',
        '            has_external=external_subs.configured(subscription)\n'
        '            failover=bool(subscription.get("failover_enabled",True)) and len(lines)>1\n'
    )
    replace_once(
        '            self.send_data(base64.b64encode(("\\n".join(lines)+"\\n").encode()).decode(),headers=headers)\n',
        '            if not lines:\n'
        '                self.send_data("Нет доступных подключений. Обновите подписку позже.",503,\n'
        '                               headers={**headers,"Retry-After":"45"}); return\n'
        '            self.send_data(base64.b64encode(("\\n".join(lines)+"\\n").encode()).decode(),headers=headers)\n'
    )
    path.write_text(source[:start]+body+source[end:],encoding="utf-8")

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream",type=Path)
    apply(parser.parse_args().upstream)
