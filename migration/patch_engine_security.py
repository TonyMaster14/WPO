#!/usr/bin/env python3
"""WPO fixes on the pinned engine; keep SSH host-key verification mandatory."""
import sys
from pathlib import Path

def apply(root):
    root=Path(root)
    file=root/"wpp_ssh_cascade.py"
    source=file.read_text(encoding="utf-8")
    before="        password=raw.get('password')\n        if node is None:"
    after=("        password=raw.get('password')\n"
           "        if password is not None and (not isinstance(password,str) or len(password)>1024):\n"
           "            raise SSHError('Некорректный пароль root.')\n"
           "        if node is None:")
    if source.count(before)!=1:raise ValueError("SSH engine anchor changed")
    file.write_text(source.replace(before,after,1),encoding="utf-8")
    panel=root/"install-panel.sh"
    source=panel.read_text(encoding="utf-8")
    before='                if operation=="save":\n                    previous_registry=connection_store.load(CONNECTIONS_FILE)'
    after=('                if operation=="save":\n'
           '                    if any(form.get(key) for key in ("ssh_host","ssh_password","ssh_middle_host","ssh_middle_password")):\n'
           '                        raise connection_store.ConnectionError("Настройте SSH-мост в разделе каскада с подтверждением отпечатка сервера.")\n'
           '                    previous_registry=connection_store.load(CONNECTIONS_FILE)')
    if source.count(before)!=1:raise ValueError("Connection editor anchor changed")
    panel.write_text(source.replace(before,after,1),encoding="utf-8")

if __name__=="__main__":apply(sys.argv[1])
