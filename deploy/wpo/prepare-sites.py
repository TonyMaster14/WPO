#!/usr/bin/env python3
"""Prepare domain web roots before WPO startup. No service management."""
import argparse
import ipaddress
from html.parser import HTMLParser
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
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

def complete_site(root):
    class Assets(HTMLParser):
        missing = False
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            value = attrs.get("src") if tag in ("script","img","source") else attrs.get("href") if tag == "link" else None
            if not value: return
            url = urllib.parse.urlsplit(value)
            if url.scheme or url.netloc or not url.path: return
            target = (root / urllib.parse.unquote(url.path).lstrip("/")).resolve()
            if not target.is_relative_to(root.resolve()) or not target.is_file(): self.missing = True
    parser = Assets()
    parser.feed((root / "index.html").read_text(errors="replace"))
    return not parser.missing

def fallback_site(root):
    root.mkdir(parents=True, exist_ok=True)
    (root/"index.html").write_text("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Northline — Digital journal</title><style>*{box-sizing:border-box}body{margin:0;background:#102638;color:#f3f7fa;font:16px system-ui}main{max-width:1100px;margin:auto;padding:40px 24px}nav{letter-spacing:.2em;font-weight:700}header{padding:100px 0 70px;background:radial-gradient(ellipse at 85% 20%,#367d91,transparent 55%)}h1{font-size:clamp(48px,9vw,100px);line-height:1;margin:20px 0}p{max-width:560px;color:#c3d9df;line-height:1.7}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:18px}article{padding:24px;background:#19384b;border:1px solid #315569;border-radius:18px}small{color:#91c8cf}footer{padding:40px 0;color:#a4becb}</style><main><nav>NORTHLINE / JOURNAL</nav><header><small>DESIGN · NATURE · EVERYDAY</small><h1>Find your<br>quiet space.</h1><p>A digital journal exploring thoughtful design, northern landscapes and the beauty of simple things.</p></header><section><article><small>01 / DESIGN</small><h2>Less, but better</h2><p>Ideas for intentional spaces.</p></article><article><small>02 / NATURE</small><h2>Northern light</h2><p>Inspired by the changing seasons.</p></article><article><small>03 / JOURNAL</small><h2>Slow moments</h2><p>A fresh look at everyday life.</p></article></section><footer>Northline · Digital journal</footer></main></html>""",encoding="utf-8")
    (root/".wpo-template.json").write_text(json.dumps({"version":2,"template":"Northline"}))

def service_site(root, language):
    if language not in ("ru", "en"):
        raise ValueError("Unsupported site language")
    title, heading, description, note = (
        ("WPO — Информация о ноде", "Сервис WPO", "Эта страница принадлежит сетевой ноде Web Panel Online.", "Для получения доступа обратитесь к администратору сервиса.")
        if language == "ru" else
        ("WPO — Node information", "WPO service", "This page belongs to a Web Panel Online network node.", "Contact your service administrator for access.")
    )
    root.mkdir(parents=True, exist_ok=True)
    content = f"""<!doctype html><html lang="{language}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#10182e;color:#edf3ff;font:16px system-ui}}main{{max-width:520px;margin:24px;padding:36px;background:#192743;border:1px solid #354972;border-radius:24px}}b{{color:#70a4ff;font-size:28px}}p{{line-height:1.7;color:#b9c8e0}}</style><main><b>WPO</b><h1>{heading}</h1><p>{description}</p><p>{note}</p></main></html>"""
    (root/"index.html").write_text(content, encoding="utf-8")


def ensure_node_site(domain, output, archive=None, language=None):
    domain=domain_name(domain)
    target=output/domain
    marker=target/".wpo-template.json"
    try:
        if json.loads(marker.read_text()).get("version")==3 and json.loads(marker.read_text()).get("language")==language and complete_site(target): return
    except (OSError, ValueError): pass
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        staging=Path(tmp)
        try:
            if language is not None:
                service_site(staging/domain, language)
            elif target.exists() and archive is None:
                fallback_site(staging/domain)
            else:
                prepare([domain],staging,archive)
            if not complete_site(staging/domain): raise ValueError("Неполный шаблон")
        except (OSError,ValueError):
            shutil.rmtree(staging/domain,ignore_errors=True)
            if language is not None: service_site(staging/domain, language)
            else: fallback_site(staging/domain)
            print("Использован встроенный шаблон сайта",flush=True)
        (staging/domain/".wpo-template.json").write_text(json.dumps({"version":3,"template":"validated","language":language}))
        if target.exists(): target.rename(staging/"previous")
        try: (staging/domain).rename(target)
        except Exception:
            if (staging/"previous").exists(): (staging/"previous").rename(target)
            raise

def prepare_remote(domains, output, work):
    """Fetch only small complete sites from the pinned collection."""
    collection = json.loads(CATALOG.read_text())["collections"][0]
    repo = collection["repository"].removeprefix("https://github.com/")
    rev = collection["revision"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not re.fullmatch(r"[a-f0-9]{40}", rev):
        raise ValueError("Некорректный каталог шаблонов")
    url = f"https://api.github.com/repos/{repo}/git/trees/{rev}?recursive=1"
    request = urllib.request.Request(url, headers={"User-Agent":"WPO-installer"})
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read(16 * 1024 * 1024))
    if payload.get("truncated"):
        raise ValueError("Неполный каталог шаблонов")
    files = []
    for entry in payload["tree"]:
        path = PurePosixPath(entry["path"])
        if path.is_absolute() or ".." in path.parts or "\\" in entry["path"]:
            raise ValueError("Небезопасный путь шаблона")
        if entry.get("type") == "blob" and entry.get("mode") in ("100644", "100755"):
            files.append((path, int(entry["size"])))
    choices = []
    for path, size in files:
        if path.name != "index.html" or len(path.parts) < 2 or not size:
            continue
        folder = path.parent
        group = [(p,n) for p,n in files if p.is_relative_to(folder)]
        if len(group) <= 100 and sum(n for _,n in group) <= 8 * 1024 * 1024:
            choices.append((folder,group))
    if not choices:
        raise ValueError("В коллекции нет компактных шаблонов")
    choices = [(f,g) for f,g in choices if not any(f != other and f.is_relative_to(other) for other,_ in choices)]
    secrets.SystemRandom().shuffle(choices)
    staged = []
    jobs = []
    for i, domain in enumerate(domains):
        folder, group = choices[i % len(choices)]
        target = work / ("site-" + str(i))
        target.mkdir()
        for path, size in group:
            dest = target.joinpath(*path.relative_to(folder).parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            jobs.append((path,dest,size))
        (target / ".wpo-template.json").write_text(json.dumps({"template":str(folder),"revision":rev}))
        staged.append((domain,target))
    def download(job):
        path, dest, size = job
        url = f"https://raw.githubusercontent.com/{repo}/{rev}/" + urllib.parse.quote(str(path))
        with urllib.request.urlopen(url, timeout=20) as response:
            data = response.read(size + 1)
        if len(data) != size:
            raise ValueError("Повреждённый файл шаблона")
        dest.write_bytes(data)
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(download, jobs))
    for domain, target in staged:
        if not (target / "index.html").stat().st_size:
            raise ValueError("Пустой шаблон")
        if (output / domain).exists():
            raise ValueError("Каталог создан параллельно: " + domain)
        target.rename(output / domain)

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
            prepare_remote(pending, output, work)
            return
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
