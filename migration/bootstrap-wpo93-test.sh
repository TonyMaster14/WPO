#!/usr/bin/env bash
# WPO v1.0.0 build 93 — clean-server test release.
set -Eeuo pipefail
umask 077
die(){ printf 'Ошибка: %s\n' "$*" >&2; exit 1; }
[[ $# -eq 0 ]] || die 'Эта сборка поддерживает только чистую установку.'
[[ $EUID -eq 0 ]] || die 'Запустите через sudo.'
[[ "$(uname -m)" == x86_64 ]] || die 'Требуется amd64.'
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]] || die 'Требуется Ubuntu 24.04.'
for legacy in /etc/x-ui /etc/systemd/system/x-ui.service /etc/systemd/system/wpo.service /opt/wpo /var/lib/wpo /var/lib/tproxy-panel/data.json /etc/web-proxy-panel/wpo-package.json /etc/systemd/system/wpo-gateway.service; do
    [[ ! -e "$legacy" ]] || die 'Обнаружена существующая панель. Используйте чистый тестовый VPS.'
done
for cmd in curl python3 tar sha256sum; do command -v "$cmd" >/dev/null || die "Не найдена команда $cmd"; done
[[ -t 0 ]] || { exec </dev/tty || die 'Требуется интерактивный терминал.'; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
base='https://github.com/TonyMaster14/WPO/releases/download/v1.0.0-build93'
name='wpo-v1.0.0-build93-test.tar.gz'
printf '%s\n' 'WPO v1.0.0 · сборка №93 — тестовый релиз. Только чистый VPS.'
curl --fail --location --retry 3 --proto '=https' "$base/$name" -o "$work/$name"
curl --fail --location --retry 3 --proto '=https' "$base/$name.sha256" -o "$work/$name.sha256"
(cd "$work"; sha256sum --strict -c "$name.sha256")
mkdir "$work/package"
python3 - "$work/$name" "$work/package" <<'PY'
import sys,tarfile
with tarfile.open(sys.argv[1],"r:gz") as archive:
    archive.extractall(sys.argv[2],filter="data")
PY
bash "$work/package/install-wpo.sh"
