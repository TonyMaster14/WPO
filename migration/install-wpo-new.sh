#!/usr/bin/env bash
# WPO 93 localization candidate: single local-node installation.
set -Eeuo pipefail
BASE="$(cd -- "$(dirname -- "$0")" && pwd)"
die() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }
case "${1:-}" in
    --help|-h)
        printf '%s\n' 'WPO v1.0.0 · сборка 93 (тестовая)' 'Установка панели и встроенной ноды.' 'Нет режима отдельной ноды.' 'Параметры: --check, --help. Без параметров: установка на чистый сервер.'
        exit 0 ;;
    --check|'') ;;
    *) die 'Неизвестный параметр. Используйте --help.' ;;
esac
[[ $# -le 1 ]] || die 'Лишние аргументы.'
for file in WPO-PACKAGE.json LICENSE THIRD-PARTY-NOTICES.md install-final.sh install-panel.sh install-webproxy-core.sh update.sh wpo_sapphire.py wpo-sapphire/subpage.html wpo-sapphire/engine-login.html wpo_gateway.py SHA256SUMS; do
    [[ -s "$BASE/$file" ]] || die "Неполный пакет: $file"
done
(cd "$BASE" && sha256sum --strict -c SHA256SUMS >/dev/null) || die 'Нарушена целостность пакета.'
if [[ "${1:-}" == --check ]]; then
    printf '%s\n' 'WPO: целостность пакета подтверждена. Службы не запускались.'
    exit 0
fi
[[ $EUID -eq 0 ]] || die 'Запустите установщик с правами root.'
[[ "$(uname -m)" == x86_64 ]] || die 'Поддерживается x86_64.'
[[ -r /etc/os-release ]] || die 'Не удалось определить ОС.'
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]] || die 'Для этой сборки проверяется Ubuntu 24.04.'
for legacy in /etc/web-proxy-panel/wpo-package.json /var/lib/tproxy-panel/data.json /etc/systemd/system/wpo-gateway.service /etc/x-ui /etc/systemd/system/x-ui.service /etc/systemd/system/wpo.service /opt/wpo /var/lib/wpo; do
    [[ ! -e "$legacy" ]] || die 'Обнаружена старая WPO/3X-UI. Нужен чистый тестовый VPS.'
done
printf '%s\n' 'WPO v1.0.0 · панель + встроенная нода'
exec bash "$BASE/install-final.sh"
