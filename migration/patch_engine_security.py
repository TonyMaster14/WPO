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

if __name__=="__main__":apply(sys.argv[1])
