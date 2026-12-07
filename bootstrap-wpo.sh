#!/usr/bin/env bash
set -euo pipefail
if [[ ${EUID} -ne 0 ]]; then
  echo "Запустите установщик через sudo." >&2
  exit 1
fi
if [[ $(uname -m) != x86_64 ]]; then
  echo "Готовый образ пока доступен только для amd64." >&2
  exit 1
fi
if ! command -v python3 >/dev/null; then
  echo "Требуется Python 3 (в Ubuntu 24.04 установлен по умолчанию)." >&2
  exit 1
fi
export WPO_RELEASE_IMAGE=ghcr.io/tonymaster14/wpo:wpo-0.4.29
install_dir=/usr/local/lib/wpo-installer
install -d -m 0755 "$install_dir"
python3 - "$install_dir" <<'PY'
import pathlib, sys, urllib.request, os, tempfile
root=pathlib.Path(sys.argv[1])
base="https://raw.githubusercontent.com/TonyMaster14/WPO/main/deploy/wpo/"
for name in ("install-wpo.py", "prepare-sites.py", "templates/catalog.json"):
    target=root/name
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(urllib.request.Request(base+name+'?v='+str(__import__('time').time_ns()), headers={'Cache-Control':'no-cache'}),timeout=30) as response:
        data=response.read(2_000_000)
    fd,tmp=tempfile.mkstemp(dir=target.parent)
    with os.fdopen(fd,"wb") as f:
        f.write(data)
    os.replace(tmp,target)
PY
cat > /usr/local/bin/wpo <<'WPO'
#!/usr/bin/env bash
set -euo pipefail
export WPO_RELEASE_IMAGE=ghcr.io/tonymaster14/wpo:wpo-0.4.29
if [[ ${1:-} == update ]]; then
  shift
  f=$(mktemp)
  trap 'rm -f "$f"' EXIT
  curl -fsSL "https://raw.githubusercontent.com/TonyMaster14/WPO/main/bootstrap-wpo.sh?v=$(date +%s)" -o "$f"
  bash "$f" --update "$@"
  exit
fi
exec python3 /usr/local/lib/wpo-installer/install-wpo.py "$@"
WPO
chmod 0755 /usr/local/bin/wpo
# A piped bootstrap consumes stdin; restore the terminal for menu and prompts.
if [[ ! -t 0 && -t 2 ]] && ( : </dev/tty ) 2>/dev/null; then
  exec python3 "$install_dir/install-wpo.py" "$@" </dev/tty
fi
exec python3 "$install_dir/install-wpo.py" "$@"
