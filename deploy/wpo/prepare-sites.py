#!/usr/bin/env python3
"""Prepare domain web roots before WPO startup. No service management."""
import argparse
import base64
import struct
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
    (root/"favicons").mkdir(exist_ok=True)
    (root/'wpo-icon.png').write_bytes(base64.b64decode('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'))
    (root/'favicons/wpo-16x16.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAADA0lEQVR4nHWTb0idZRjGf/f9Pu9533nWLGJImXb8c8gxEVbsT0fFsg9NlgUJDSEogz4UrPqwgij6EBGjor6EFET1IYjYohmN/qxVG6tt6nTZ1DnJDZIksA3PMfWc87zP0wezFrXr+3Vx37/7vsR7LyLivzlXah0dGekql4uGq8mBmoCG+uzw7o7qA9ZaBGDf+9/2Hfv68DtTE+MqIiCA/69fRLDWUpOpY1uutf/Vpx940hw+u9T2+r6X3v384AE2VFbaJEkE/z/uvxSYkIs/T/nFQuHx/sZbZs3IyPCu85MTxFGY2OKSCeM0qnrVgOJygfS6yF2YPufGx0bvVxEVZ0tU1Tazvethong9ziX/2sAD3nu8c7S099K45W6cs4oIqiiJLXFdVR1dj+xlY00T5eISoootF7HllVV+LiGM0+x86DnqWzqx5SIqilpXJqrYwNkf9jMzdoGmrfeujvpHnpb2Xu7qfRFbWsaWVqhr7qC4Yjl+8DVMGIF36Bpd7z3TZ74ku6WTVJzmmmuraLvvCbbv7CazuYOV5QWacz3MzYxTuDSHCWOc96sBzjnCqIKJkwOYVMjNm9rZsWsPS4V5fjp+lI6eZ6iuu43qhmbOfPcBiPzNR9cwmTAiPz/LxfFBOnqeYvPt3Zw49DZHPnqZyutv4J5HX6FweZ7Z6SFSUQXeuysCrkA+duxDaptu4teZMc6fPkT+91mGvnqPpq1Zpoa/YHHhN9SkWPsVIyJ+lYEjjCv4ZXqQ00eOMjn4GYktEUYVTA5+yo0NTUyeGsCkYrxzSBAgiDeJTUJry05FEVF8Yhl4aw/GhKTi9XgPhctz7H/jMUwqwpgYweMS65xLjNZns6dqMg1ayC94wCHiojjtNAidc85575yIumhd2qkGTgS3WMgnG6uqtTZTP6S726o/2ZbL9d+6o914RDUwKhqoaqBBYDQIjKoGKqKqgVHv0Ux2U9h6Z+f3fX13vCCrBQl48+PRZyfGfux2iTUgePw/t1pro8eDkGnMDu99MPe8iFz6E2PfRcd6KfwLAAAAAElFTkSuQmCC'))
    (root/'favicons/wpo-32x32.png').write_bytes(base64.b64decode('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'))
    png = (root/"favicons/wpo-32x32.png").read_bytes()
    (root/"favicon.ico").write_bytes(struct.pack("<HHHBBBBHHII", 0, 1, 1, 32, 32, 0, 0, 1, 32, len(png), 22) + png)
    content = f"""<!doctype html><html lang="{language}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><link rel="icon" type="image/png" sizes="16x16" href="/favicons/wpo-16x16.png?v=19"><link rel="icon" type="image/png" sizes="32x32" href="/favicons/wpo-32x32.png?v=19"><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#10182e;color:#edf3ff;font:16px system-ui}}main{{max-width:520px;margin:24px;padding:36px;background:#192743;border:1px solid #354972;border-radius:24px}}b{{color:#70a4ff;font-size:28px}}p{{line-height:1.7;color:#b9c8e0}}</style><main><b style="display:flex;align-items:center;gap:12px"><img src="/wpo-icon.png" width="40" height="40" alt="">WPO</b><h1>{heading}</h1><p>{description}</p><p>{note}</p></main></html>"""
    (root/"index.html").write_text(content, encoding="utf-8")


def ensure_node_site(domain, output, archive=None, language=None):
    domain=domain_name(domain)
    target=output/domain
    marker=target/".wpo-template.json"
    try:
        if json.loads(marker.read_text()).get("version")==4 and json.loads(marker.read_text()).get("language")==language and complete_site(target): return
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
        (staging/domain/".wpo-template.json").write_text(json.dumps({"version":4,"template":"validated","language":language}))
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
