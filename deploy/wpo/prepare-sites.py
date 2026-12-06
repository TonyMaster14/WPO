#!/usr/bin/env python3
"""Prepare domain web roots before WPO startup. No service management."""
import argparse
import ipaddress
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

DOWNLOAD_LIMIT = 2 * 1024**3
UNPACK_LIMIT = 4 * 1024**3
MAX_ENTRIES = 150000
RESERVE = 1024**3
CATALOG = Path(__file__).parent / "templates" / "catalog.json"

def domain_name(value):
    value = value.lower().rstrip(".")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ValueError("Требуется домен, не IP")
    if len(value) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", value):
        raise ValueError("Некорректный домен: " + value)
    return value

def validated_entries(z):
    entries=z.infolist()
    if len(entries)>MAX_ENTRIES:
        raise ValueError("Слишком много файлов в архиве шаблонов")
    total=0
    for item in entries:
        path=PurePosixPath(item.filename)
        mode=item.external_attr >> 16
        if path.is_absolute() or ".." in path.parts or "\\" in item.filename or stat.S_ISLNK(mode):
            raise ValueError("Небезопасный архив")
        total+=item.file_size
        if total>UNPACK_LIMIT:
            raise ValueError("Распакованный архив превышает 4 ГБ")
    return entries

def unpack(archive,root):
    with zipfile.ZipFile(archive) as z:
        entries=validated_entries(z)
        if shutil.disk_usage(root).free < sum(i.file_size for i in entries)+RESERVE:
            raise ValueError("Недостаточно места для распаковки шаблонов")
        z.extractall(root)

def candidates(root):
    return sorted(p.parent for p in root.rglob("index.html") if p.is_file()
                  and p.parent != root and not any(x.startswith(".") for x in p.relative_to(root).parts))

def prepare(domains, output, archive=None):
    domains = list(dict.fromkeys(domain_name(d) for d in domains))
    output.mkdir(parents=True, exist_ok=True)
    pending = []
    for d in domains:
        target = output / d
        if target.is_symlink():
            raise ValueError("Недопустимая ссылка: " + d)
        if target.exists():
            if not (target / "index.html").is_file():
                raise ValueError("Существующий каталог без index.html: " + d)
        else:
            pending.append(d)
    if not pending:
        return
    with tempfile.TemporaryDirectory(prefix=".wpo-sites-", dir=output) as temp:
        work = Path(temp)
        source = work / "source"
        source.mkdir()
        if archive is None:
            # The exact Simple collection used by eGames; fetch on the
            # owner's VPS rather than redistributing its assets in WPO.
            collection = json.loads(CATALOG.read_text())["collections"][0]
            url = collection["repository"] + "/archive/" + collection["revision"] + ".zip"
            archive = work / "source.zip"
            with urllib.request.urlopen(url, timeout=45) as response, archive.open("wb") as f:
                size = 0
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > DOWNLOAD_LIMIT:
                        raise ValueError("Архив шаблонов превышает 2 ГБ")
                    if shutil.disk_usage(work).free < len(chunk) + RESERVE:
                        raise ValueError("Недостаточно места для загрузки шаблонов")
                    f.write(chunk)
        # Read the ZIP directory and extract only the selected sites, not the whole collection.
        staged=[]
        with zipfile.ZipFile(archive) as z:
            entries=validated_entries(z)
            choices=sorted({PurePosixPath(i.filename).parent for i in entries
                if not i.is_dir() and PurePosixPath(i.filename).name=="index.html"
                and PurePosixPath(i.filename).parent!=PurePosixPath(".")
                and not any(x.startswith(".") for x in PurePosixPath(i.filename).parts)})
            choices=[p for p in choices if len(p.parts)>=2] or choices
            if not choices:
                raise ValueError("В коллекции нет index.html")
            secrets.SystemRandom().shuffle(choices)
            for i,d in enumerate(pending):
                selected=choices[i%len(choices)]
                target=work/("site-"+str(i))
                files=[(entry,PurePosixPath(entry.filename).relative_to(selected)) for entry in entries
                       if PurePosixPath(entry.filename).is_relative_to(selected)]
                if shutil.disk_usage(work).free < sum(entry.file_size for entry,_ in files)+RESERVE:
                    raise ValueError("Недостаточно места для установки шаблона")
                target.mkdir()
                for entry,relative in files:
                    dest=target.joinpath(*relative.parts)
                    if entry.is_dir():
                        dest.mkdir(parents=True,exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        with z.open(entry) as src,dest.open("wb") as out:
                            shutil.copyfileobj(src,out)
                if not (target/"index.html").stat().st_size:
                    raise ValueError("Пустой шаблон")
                (target/".wpo-template.json").write_text(json.dumps({"template":str(selected)}))
                staged.append((d,target))
        for d, target in staged:
            if (output / d).exists():
                raise ValueError("Каталог создан параллельно: " + d)
            target.rename(output / d)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("/var/www/wpo"))
    p.add_argument("--archive", type=Path, help="Local collection archive with permission to use")
    p.add_argument("domains", nargs="+")
    args = p.parse_args()
    try:
        prepare(args.domains, args.root, args.archive)
    except Exception as e:
        p.exit(1, "Установка шаблона сайта: ошибка: " + str(e) + "\n")
    print("Шаблон сайта установлен")

if __name__ == "__main__":
    main()
