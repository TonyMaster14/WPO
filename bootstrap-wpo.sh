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
# Use the same published revision for installer code and application binary.
WPO_RELEASE_TAG=$(python3 - "$install_dir" <<'PY'
import json, os, pathlib, re, sys, tempfile, urllib.request, shutil
from concurrent.futures import ThreadPoolExecutor
root = pathlib.Path(sys.argv[1])
api = "https://api.github.com/repos/TonyMaster14/WPO/releases/latest"
headers = {"User-Agent": "WPO-installer", "Cache-Control": "no-cache"}
with urllib.request.urlopen(urllib.request.Request(api, headers=headers), timeout=30) as response:
    release = json.load(response)
tag = release.get("tag_name", "")
if not re.fullmatch(r"wpo-app-[a-f0-9]{40}", tag) or release.get("draft") or release.get("prerelease"):
    raise SystemExit("Нет опубликованной стабильной сборки WPO.")
if not {"wpo-amd64.gz", "wpo-amd64.gz.sha256"}.issubset({a["name"] for a in release.get("assets", [])}):
    raise SystemExit("Опубликованная сборка WPO неполная.")
revision = tag.removeprefix("wpo-app-")
base = "https://raw.githubusercontent.com/TonyMaster14/WPO/" + revision + "/deploy/wpo/"
with tempfile.TemporaryDirectory(prefix=".release-", dir=root) as work:
    stage = pathlib.Path(work)
    names = ("install-wpo.py", "prepare-sites.py", "templates/catalog.json", "full-backup.py")
    def download(name):
        with urllib.request.urlopen(urllib.request.Request(base + name, headers=headers), timeout=30) as response:
            data = response.read(2_000_001)
        if not data or len(data) > 2_000_000:
            raise SystemExit("Некорректный файл установщика: " + name)
        if name.endswith(".py"):
            compile(data, name, "exec")
        else:
            json.loads(data)
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(download, names))
    # Publish a complete immutable directory before changing the current pointer.
    releases = root / "releases"
    releases.mkdir(exist_ok=True)
    bundle = releases / tag
    if not bundle.exists():
        try:
            os.rename(stage, bundle)
        except OSError:
            if not bundle.is_dir(): raise
    pointer = root / (".current-" + next(tempfile._get_candidate_names()))
    pointer.symlink_to(bundle)
    os.replace(pointer, root / "current")
print(tag)
PY
)
export WPO_RELEASE_TAG
echo "Web Panel Online | Стабильная сборка: $WPO_RELEASE_TAG"
cat > /usr/local/bin/wpo <<'WPO'
#!/usr/bin/env bash
set -euo pipefail
export WPO_RELEASE_IMAGE=ghcr.io/tonymaster14/wpo:wpo-0.4.29
if [[ ${1:-} == update || ${1:-} == --update || ${1:-} == --update-app ]]; then
  action=$1
  shift
  [[ $action != update ]] || action=--update
  f=$(mktemp)
  trap 'rm -f "$f"' EXIT
  curl -fsSL "https://raw.githubusercontent.com/TonyMaster14/WPO/main/bootstrap-wpo.sh?v=$(date +%s)" -o "$f"
  bash "$f" "$action" "$@"
  exit
fi
if [[ -f /usr/local/lib/wpo-installer/current/install-wpo.py ]]; then
  exec python3 /usr/local/lib/wpo-installer/current/install-wpo.py "$@"
fi
exec python3 /usr/local/lib/wpo-installer/install-wpo.py "$@"
WPO
chmod 0755 /usr/local/bin/wpo
# A piped bootstrap consumes stdin; restore the terminal for menu and prompts.
if [[ ! -t 0 && -t 2 ]] && ( : </dev/tty ) 2>/dev/null; then
  exec python3 "$install_dir/releases/$WPO_RELEASE_TAG/install-wpo.py" "$@" </dev/tty
fi
exec python3 "$install_dir/releases/$WPO_RELEASE_TAG/install-wpo.py" "$@"
