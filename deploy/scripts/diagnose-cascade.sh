#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo "Требуется python3"; exit 1; }
python3 - <<'PY'
import json
import subprocess
import sys

compose = ["docker", "compose", "--project-name", "wpo", "-f", "/opt/wpo/compose.json"]
def read_node(*args):
    result = subprocess.run(compose + ["exec", "-T", "node", *args],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError("Не удалось прочитать данные службы node. Запустите команду на VPS с установленной WPO-нодой.")
    return result.stdout

def pick(obj, keys):
    return {key: obj[key] for key in keys if key in obj}

try:
    config = json.loads(read_node("cat", "/app/bin/config.json"))
    report = {
        "source": "Saved Xray configuration on this WPO node",
        "version": read_node("/app/x-ui", "-v").strip(),
        "inbounds": [],
        "outbounds": [],
        "routing": pick(config.get("routing", {}), ["domainStrategy", "domainMatcher"]),
    }
    for inbound in config.get("inbounds", []):
        item = pick(inbound, ["tag", "protocol", "port", "listen"])
        item["sniffing"] = pick(inbound.get("sniffing", {}), [
            "enabled", "destOverride", "metadataOnly", "routeOnly", "domainsExcluded", "ipsExcluded"])
        report["inbounds"].append(item)
    for outbound in config.get("outbounds", []):
        item = pick(outbound, ["tag", "protocol", "sendThrough"])
        item["proxySettings"] = pick(outbound.get("proxySettings", {}), ["tag"])
        item["sockopt"] = pick(outbound.get("streamSettings", {}).get("sockopt", {}), ["dialerProxy", "interface", "mark"])
        report["outbounds"].append(item)
    routing = config.get("routing", {})
    report["routing"]["hasScript"] = bool(routing.get("script"))
    report["routing"]["rules"] = [
        pick(rule, ["ruleTag", "type", "inboundTag", "outboundTag", "balancerTag",
                    "domain", "ip", "port", "network", "protocol", "enabled"])
        for rule in routing.get("rules", []) if isinstance(rule, dict)]
    report["routing"]["balancers"] = [
        pick(balancer, ["tag", "selector", "fallbackTag"])
        for balancer in routing.get("balancers", []) if isinstance(balancer, dict)]
    report["geodata"] = read_node("sha256sum", "/app/bin/geoip.dat", "/app/bin/geosite.dat").strip().splitlines()
    print(json.dumps(report, ensure_ascii=False, indent=2))
except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
    print(str(error), file=sys.stderr)
    sys.exit(1)
PY
