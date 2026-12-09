#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo 'Требуется python3'; exit 1; }
command -v docker >/dev/null || { echo 'Docker не найден на этом VPS'; exit 1; }
python3 - <<'PY'
import json
import re
import socket
import subprocess
import sys
from urllib.parse import urlsplit

def run(args, data=None):
    try:
        result = subprocess.run(args, input=data, capture_output=True, text=True, timeout=40)
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None

def pick(obj, keys):
    if not isinstance(obj, dict):
        return {}
    return {key: obj[key] for key in keys if key in obj}

def safe_value(value):
    if isinstance(value, dict):
        return {key: safe_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [safe_value(item) for item in value]
    if isinstance(value, str):
        if '://' in value:
            try:
                url = urlsplit(value)
                host = url.hostname or ''
                if ':' in host:
                    host = '[' + host + ']'
                port = ':' + str(url.port) if url.port else ''
                path = url.path if url.path in ('', '/', '/dns-query') else '/[path-redacted]'
                return url.scheme + '://' + host + port + path
            except ValueError:
                return '[URL redacted]'
        return re.sub(r'(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b', '[UUID]', value)
    return value

def config_report(config):
    if not isinstance(config, dict):
        return {'error': 'Unsupported configuration format'}
    result = {'inbounds': [], 'outbounds': []}
    routing = config.get('routing', {})
    result['routing'] = pick(routing, ['domainStrategy', 'domainMatcher'])
    result['routing']['hasScript'] = bool(routing.get('script'))
    result['routing']['rules'] = [pick(rule, [
        'type', 'ruleTag', 'domain', 'ip', 'port', 'sourcePort', 'network', 'protocol',
        'inboundTag', 'outboundTag', 'balancerTag', 'enabled', 'source'])
        for rule in routing.get('rules', [])]
    result['routing']['balancers'] = [pick(item, ['tag', 'selector', 'fallbackTag'])
                                     for item in routing.get('balancers', [])]
    dns = config.get('dns', {})
    result['dns'] = pick(dns, ['hosts', 'queryStrategy', 'disableCache', 'disableFallback',
                              'disableFallbackIfMatch', 'tag', 'clientIp'])
    result['dns']['servers'] = [pick(server, ['address', 'port', 'domains', 'expectIPs',
        'unexpectedIPs', 'skipFallback', 'queryStrategy', 'clientIp', 'tag'])
        if isinstance(server, dict) else server for server in dns.get('servers', [])]
    pools = config.get('fakedns', [])
    if isinstance(pools, dict):
        pools = [pools]
    result['fakedns'] = [pick(pool, ['ipPool', 'poolSize']) for pool in pools]
    for inbound in config.get('inbounds', []):
        item = pick(inbound, ['tag', 'protocol', 'port', 'listen'])
        item['sniffing'] = pick(inbound.get('sniffing', {}), [
            'enabled', 'destOverride', 'metadataOnly', 'routeOnly', 'domainsExcluded', 'ipsExcluded'])
        result['inbounds'].append(item)
    for outbound in config.get('outbounds', []):
        item = pick(outbound, ['tag', 'protocol', 'sendThrough'])
        item['proxySettings'] = pick(outbound.get('proxySettings', {}), ['tag', 'transportLayer'])
        settings = outbound.get('settings', {})
        item['settings'] = pick(settings, ['domainStrategy', 'redirect', 'address', 'port',
                                          'network', 'nonIPQuery', 'strategy'])
        for key in ['servers', 'vnext', 'peers']:
            if key in settings:
                item['settings'][key] = [pick(server, ['address', 'port', 'endpoint', 'allowedIPs'])
                                         for server in settings[key]]
        stream = outbound.get('streamSettings', {})
        item['streamSettings'] = pick(stream, ['network', 'security'])
        item['streamSettings']['sockopt'] = pick(stream.get('sockopt', {}), [
            'dialerProxy', 'mark', 'interface', 'domainStrategy', 'tcpFastOpen'])
        item['streamSettings']['tlsSettings'] = pick(stream.get('tlsSettings', {}), [
            'serverName', 'alpn', 'allowInsecure', 'fingerprint'])
        item['streamSettings']['realitySettings'] = pick(stream.get('realitySettings', {}), [
            'serverName', 'fingerprint'])
        result['outbounds'].append(item)
    return safe_value(result)

def database_query(container, sql):
    command = 'PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=15000" exec psql -X -qAt -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-${POSTGRES_USER:-postgres}}"'
    output = run(['docker', 'exec', '-i', container, 'sh', '-c', command], sql)
    if output is None:
        return None
    try:
        return [json.loads(line) for line in output.splitlines() if line.strip()]
    except ValueError:
        return None

def main():
    raw = run(['docker', 'ps', '--format', '{{json .}}'])
    if raw is None:
        sys.exit('Не удалось получить список контейнеров. Запустите через sudo.')
    containers = [json.loads(line) for line in raw.splitlines() if line.strip()]
    report = {'kind': 'Remnawave routing and DNS diagnostics', 'host': socket.gethostname(), 'containers': [], 'nodes': [],
              'profiles': [], 'profileAssignments': [], 'clientTemplates': [], 'notes': []}
    for container in containers:
        name, image = container['Names'], container['Image']
        identity = (name + ' ' + image + ' ' + container.get('Labels', '')).lower()
        if 'remna' not in identity:
            continue
        report['containers'].append({'name': name, 'image': image, 'status': container['Status']})
        if 'remnanode' in name.lower() or 'remnawave/node' in image.lower():
            config = None
            candidates = [(['cli', '--dump-config-raw'], 'node CLI snapshot'),
                          (['cli', '--dump-config'], 'node CLI snapshot'),
                          (['cat', '/var/lib/rnode/xray/xray-config.json'], 'saved node config')]
            for command, source in candidates:
                output = run(['docker', 'exec', name, *command])
                output = re.sub(r'\x1b\[[0-9;]*m', '', output or '')
                try:
                    candidate, _ = json.JSONDecoder().raw_decode(output[output.index('{'):])
                except ValueError:
                    continue
                if isinstance(candidate, dict) and ('inbounds' in candidate or 'routing' in candidate):
                    config = candidate
                    break
            if config is not None:
                report['nodes'].append({'container': name, 'source': source, 'config': config_report(config)})
            else:
                report['notes'].append(name + ': конфигурация недоступна через CLI и известный путь файла')
        if 'postgres' in image.lower():
            profiles = database_query(name, "SELECT json_build_object('name', name, 'config', config) FROM config_profiles ORDER BY name;")
            if profiles is None:
                report['notes'].append(name + ': не удалось прочитать профили через локальное подключение PostgreSQL')
                continue
            for profile in profiles:
                report['profiles'].append({'name': profile['name'], 'config': config_report(profile['config'])})
            assignments = database_query(name, "SELECT json_build_object('node', n.name, 'address', n.address, 'profile', p.name) FROM nodes n LEFT JOIN config_profiles p ON p.uuid = n.active_config_profile_uuid ORDER BY n.name;")
            report['profileAssignments'].extend(assignments or [])
            templates = database_query(name, "SELECT json_build_object('name', name, 'type', template_type, 'config', template_json) FROM subscription_templates WHERE template_json IS NOT NULL;")
            for template in templates or []:
                cfg = template.get('config')
                if isinstance(cfg, dict) and ('routing' in cfg or 'outbounds' in cfg):
                    report['clientTemplates'].append({'name': template['name'], 'type': template['type'], 'config': config_report(cfg)})
    if not report['containers']:
        report['notes'].append('Контейнеры Remnawave не найдены. Запустите на VPS с рабочей Remnawave.')
    print(json.dumps(safe_value(report), ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
PY
