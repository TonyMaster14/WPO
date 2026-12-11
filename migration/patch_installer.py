#!/usr/bin/env python3
"""Build a WPO-owned installation package from the pinned Python engine."""
import argparse
import json
from pathlib import Path
import shutil

ENGINE = "1a89786344ae40b2dd85fb77e08048287511b30f"
VERSION = "1.0.0"
REPO = "https://github.com/TonyMaster14/WPO.git"

def apply(root):
    root=Path(root)
    def change(file, substitutions):
        p=root/file
        s=p.read_text(encoding="utf-8")
        for before, after in substitutions:
            if s.count(before)!=1:
                raise ValueError(f"{file}: unexpected source anchor: {before}")
            s=s.replace(before,after,1)
        p.write_text(s,encoding="utf-8")
    change("install-final.sh",[
        ('echo "WEB PANEL PROXY V 3.0.3: preparing server..."',
         'echo "WPO v1.0.0 — установка панели и встроенной ноды"'),
        ('WEB_PANEL_PROXY_PACKAGE_VERSION="3.0.3" bash',
         'WEB_PANEL_PROXY_PACKAGE_VERSION="1.0.0" bash'),
        ("printf '%s\\n' '3.0.3' > /etc/web-proxy-panel/version",
         "printf '%s\\n' '1.0.0' > /etc/web-proxy-panel/version\n"
         'install -o root -g root -m 0644 "$BASE/WPO-PACKAGE.json" /etc/web-proxy-panel/wpo-package.json'),
        ('wpp_progress_start "Проверка пакета"',
         '[[ -s "$BASE/WPO-PACKAGE.json" && -s "$BASE/wpo_sapphire.py" && -s "$BASE/wpo-sapphire/subpage.html" ]] || die "WPO package incomplete"\n'
         'if [[ -d /etc/x-ui || -e /etc/systemd/system/x-ui.service || -e /etc/systemd/system/wpo.service || -d /opt/wpo || -d /var/lib/wpo ]]; then\n'
         '    die "Legacy WPO/3X-UI installation detected. Use a clean test VPS; data migration is not supported by this candidate."\n'
         'fi\n'
         'wpp_progress_start "Проверка пакета"')
    ])
    change("install-panel.sh",[
        ('"version":"3.0.3","domain":DOMAIN','"version":"1.0.0","domain":DOMAIN'),
        ('echo "          WEB PANEL PROXY V 3.0.3 UPDATED"','echo "             WPO v1.0.0 UPDATED"'),
        ('echo "         WEB PANEL PROXY V 3.0.3 IS READY"','echo "             WPO v1.0.0 IS READY"'),
        ('echo "  https://github.com/POLESNIESOVETI12/web-panel-proxy"','echo "  https://github.com/TonyMaster14/WPO"'),
    ])
    change("update.sh",[
        ('REPOSITORY="https://github.com/POLESNIESOVETI12/web-panel-proxy.git"',
         'REPOSITORY="'+REPO+'"'),
        ('CONTROLLER_VERSION="3.0.3"','CONTROLLER_VERSION="1.0.0"'),
        ('CONTROLLER_REVISION=2026120503','CONTROLLER_REVISION=2026121101'),
        ('RELEASE_REF="v3.0.3"','RELEASE_REF="v1.0.0"'),
        ('    install -d -m 0700 "$TEMP_DIR/source/frontend/cascade"\n',
         '    install -d -m 0700 "$TEMP_DIR/source/frontend/cascade"\n'
         '    [[ -s "$LOCAL_SOURCE/WPO-PACKAGE.json" && -s "$LOCAL_SOURCE/wpo_sapphire.py" && -s "$LOCAL_SOURCE/wpo-sapphire/subpage.html" ]] || die "WPO overlay missing"\n'
         '    cp -a "$LOCAL_SOURCE/WPO-PACKAGE.json" "$LOCAL_SOURCE/wpo_overview.py" "$LOCAL_SOURCE/wpo_sapphire.py" "$LOCAL_SOURCE/wpo-sapphire" "$TEMP_DIR/source/"\n'),
        ('command -v flock >/dev/null 2>&1 || die "flock is required (package: util-linux)."',
         '[[ -n "$LOCAL_SOURCE" ]] || die "Remote WPO updates are disabled in this migration candidate. Use a verified local WPO package."\n'
         '[[ -s /etc/web-proxy-panel/wpo-package.json ]] || die "Not a WPO new-engine installation."\n'
         'command -v flock >/dev/null 2>&1 || die "flock is required (package: util-linux)."')
    ])
    change("wpp_update.py",[
        ("REPO = 'https://github.com/POLESNIESOVETI12/web-panel-proxy.git'", "REPO = '"+REPO+"'"),
        ("def check_release():\n    with _lock():",
         "def check_release():\n    raise ValueError('Удалённое обновление отключено в предварительной сборке WPO.')\n    with _lock():")
    ])
    (root/"WPO-PACKAGE.json").write_text(json.dumps({"product":"WPO","version":VERSION,
        "build":93,"engine_commit":ENGINE,"status":"localization-test-candidate","install_mode":"panel-local-node",
        "legacy_upgrade":False,"remote_update":False},indent=2)+"\n",encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("install-wpo-new.sh"),root/"install-wpo.sh")
    # Never leave the donor installer entry point fetching an unrelated project.
    (root/"install.sh").write_text('#!/usr/bin/env bash\nset -euo pipefail\nexec bash "$(cd -- "$(dirname -- "$0")" && pwd)/install-wpo.sh" "$@"\n',encoding="utf-8")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("upstream",type=Path)
    apply(p.parse_args().upstream)
