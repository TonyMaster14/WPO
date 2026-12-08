#!/usr/bin/env python3
"""Prepare domain web roots before WPO startup. No service management."""
import argparse
import base64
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
    (root/'wpo-icon.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAPlUlEQVR4nN1be3RURZr/fVX39u1XukkMhFcI7yQgIiII6iC46gzKHvGRds+4jmf2qLvi6qyruzs7rkZ2j485OnOOOuuZ1dk561lH3UZ5HGHwHQQHBYGJQyCBSCCB8EggIQ+6+77q2z9udwiSkI7J8PD3V/rmVt2vfl/Vr776qgrIEuXMoqKCtXg8LrMtc7ZRXs6ioqIibSNTNmX6fKmcWTwJMBFx5tnDD8cDkUuGGsePH8eQb23u4OA44NkgDLX0Jze2d/9fPB6XsVjMPVP5MxIQj7OMxcgFgP9cvr00J5pzkxTyBhCXSCFzlHLB3DeJf06kHUPMyhFS2+FY1uZER+eKv71l2iYAbk8OPKV8Tw+Zmby6Sb3w1hdzho0Y/e8kxAIzZWqHDh5A/Z5aHGs+Aik1MHqs96yBQFDKRTAUxrhJxRgxagxyIjkAsL21pfmZ+2+e/ibQe284jQBmpgxbr76748lI7kWPHT7YqH20ZgUqv9zstLQ0k23ZxKzOqee/CSKC1DSVk5PDpdMulfNvuIkuuWw2Ojva3qqu3bnk2SWLWplZEJE6pVz3H2nP49k3PhtSkF/w6+iQ/Njqt9/glf/3uursaJf+QACapoOIADqv2g8wg5nhui7MVBJCCHXN9Qv5rnsflAD/samx/m8e/uurK8uZxdJuJJzSiooK1hYsIPfVd3cuGz666LYXnnncqnhvjR6OREnTNCilwHxuu3yfIIIgAYDR3nYcEyaX2D976pe6IOzdX/31LPPoda1PPnlSE0SmXDzOcsECcl5eXvlE3rDht73wzOPWpx++5xuSdxEJIeC67vnfeABghlIulFIYkpuHfXu+1p967GHbVTxu+ITCt5YuJbVs2cl2C68Mi1iM3OfjX8wcWjDisTXvvOFWvLdGj0SHXDgN7wGO4yAciaBu9y791Zeec3Lzh1/38sqvHojFyI3HWQJpAp4EADBdFLnoFwcbD+gr3nod4UiUlFK9136BwHUcRIbkYsvGDbLig9UqGsn7j6f+e/3QWBkUM5PgtCg8/9qGSYFQ6KqP1qzkjo52qWnaBev508AMISV9uHoF64aROzQ/7yYQ8bp1kGLdOq8X5A4ddquZsrQ/btnkBvwBfBe8n4FSCn7Dj4Z9ddizu5qDOeGy8vJy0dy8jEVz8zIGAJ/fuPbwwf1oPdZM8rvk/TRISlimKWprdhBBzE0EZ4RisZgrYrGYKv9VPCwgSvftqYVtWUII0XeNFyBICNq3p5Y1ny9nzPgRxYAngmx2BHUiih5tPuJ5/nwLcgYDzBBCoKW5iUGk6ZoWBQANAAy/zSC4mqaduZKuIANgPo+Con7YJTUNYAZJ3QHSBHgFQWcqSCSglINEsg1ghm4EoPn84HMslv21K9NG5boEdCPgzB8hOHYKRiCCGfN/CJ8/jJot7+PowV0w/GEwnxsSBsOuvgkgb7lpBCNYfP/LKJoyBayA6fPKsPxXD+DI/p3QdePsD4cz2rUERxp2QvcF+iShT7kXJGAmO3DxlbehqHQK2lssdLRayMmN4oqF98N1LBCd/VkjY9fUObdg7BTPrs5WC+EhUcy58QEo18mqnqyGAMDpLgUIIdMfZ+SPnIxQTj5sKwESEjiLvYAZEFLDyPEzYZsMKbymKBfQjRBIZDeT9ek6ZgXdF0TNljVoa26FpnlFHIeRVzAU4y6eByt1okuFzwqIYNtJ5I+cjKLSWbAtpHMUgOs6qPpD3PNFFhxkQQBDN4I4tPcrbPnof+HzExQrEDwvlM6+GULq/dcAIq83CekZ3w8IEnCsJIpnLkQgbMB1vanPCAjs+dMmVG18B4Y/J6sZKiu3KeXCH4qitvJ9dLYlIaUAiGCZjNGTLkXBmKmwrSQoywiSSICVi0RnKxIdLXBsM+uyGS8Hw3mYfNlCOJZXX8bb1ZtWQGg60HMO9DRk91VmaJqB1qZ67K3aAJ+fwKyglIIRkCi+/EY4dgqURZ/zpi4Tui+IOQvvw7xbH0FuwQRYyc6sSCASsMwTKCyeg/xRo2Dbnpd1XeBoYyPqaz6H7gtmPTVnPXAZDCJC9eZVcF2vIUQExwLGTZ2HQDgPruucedylpy6fP4TFS17GX/zwH3D14ntwxz/+BgVFF8M2k33OKBmSJ156Q9cwZFbQfMDubWuR7GyBlBqyTVZnT4BS8BkhHKj9Ek0NddB9XlHbVhg6uhBFJXNhmyfO2IDM1HXZtXdjbOkUtB9LT13RKL53yz/37TUi2LaJ3GFFGD9tHizTc4qUAolOE7u2roXmC0D1IzDrl3QLIWEmO7Br6xpoejqsTDNdesViANT7jhQRHMdEJG8kpl19OxKdCpqmQ+o+JE64KCq5FGNLr0Iq2e5NqT19nwRs8wQmz/g+wtEAXFcBzPAZhP27tuJo427oeqBf03G/CFCsoPkC2Fu1HslOs0sMbZNRVDIL+aMmw7aTPa4mBQnYVhJX/OB+RPKicF10vZfp1nMXPQSfEQKrnnezlHJhBHJQfPkiOLY3DDNN/bryAzBU1uLXZVe/3maGrgfQfKAa9TVfQjcIYIbrKgTCBopnLoRjJU+LCUh4wjVs9BRMu/oWmEkF0Y0kEgJmykVhcQlKZi1CKtEG8Y1ekKlj9KRZGDZmPGxLASDoukBr01HUba/wyOvndNz/6CXNcPWmlenfnjI7FjD5soW9iiErhSt+cD90Q0IpAERg5q5xTyRgmwqXX/9jhKPD0nV0Iwne+6Wzb4aU6CqrG0Bt5QfobGuClHq/o9F+E+B9NIT6ms9xtLERun5SDPNHjTpNDElIpBLtGDvlapTOvtbzvhBgBqRG0H3e35QeSgWFozFjwY+QShw/2Qu6xG8sxl38PVgpBpGAEAJm0kXNl6uh6ca32qfsfw9gQEoNyc4W7N62FprPI6U3MWTlwmeEMHfRQ1DKE00vumQ07d+N3dvWwQh4iUshBFIJhUvn34GCwqmwzQQonezwxO+G08TvQG1leuUX/Fa5iW8VwGfEcNfWtWcUQyl1pBJtKJm1CIXFJbBMBRIivb4gbPv4Nax7+2m4joIQAIjguoxwNIzLr7/XI0DIXsWPCKjevArKtfsdTg+IgIwYHm3c3asYulYKSrkIR4fh8ut/DNtU6RBYwTAEGmpqULe9Au3HDuKr9StgBES6F0ikEgols65DYfEc2GYCjpXsVfz2Vn0Knz/Ur7l/4AQAaTHkXsUwFBmKRMcxzFhwNwoKR8NOBy0gAILw+eoXYaY64POHsGnty+hobYemeUSyAnyGjisX/SQtdoMvfgMmoFcxtBSGjh6F4eOmIxTNx/Rrbj8pfErB8AvU/Wkz9lVvhOHPgZQ62lsPoXLdmydXmkIglVQomjIDY0quhD8UxYRL5g2q+A2YgF7FEN7YHD9tPq76y4cRyYvAcbyHJADLtPHZque9GY4ApRz4AxFs/fi3OFzfAJ9PdIkqAZhz0xKUzr4Z/pAfyuVBE7+BE4BTxTCRFkMiQioBTJ17Ky6+6nYkO718vFIu/AGBXVs+xJGGqnTE5xmeCbG3ffIaNJ8333uBD1AwZiq+d8sjsFJeMDRY4jcoBHQXw/27tsJnUA+RGKWX0wLtre34fM2L0H3BU0RLKRf+YBQ7vliOvVWV8AfkSa9yuo6u7wm0Nrdgb9X6AYlfBgPPYxGDofB15QeejT28oljB5ydUrnsTrU310HTjdNEignIdbH7/11Cu6nFZrdLL3vqdG3CivXlA4pfBgAlgZviMEOq2V6C16agnht2MYlbw+QQO1zdg68e/hT8YheLTFzusFPyBCOqq1mPHF+/BH/SGTXd4yRSF6s2rIKQclBNqA+8BzJBSR2dbE2orP4Bu4JRuyQxoPsK2T16Dmezwwtte7GZmaD4D2z75H5hJG0KeJNPLRwgcqtuFg3WVp2jIQDAoqVwGQ9P9qNn8LpKdJjK7y960R6jbvhU7v1jheb+XpS6Q6S1BHG6owtaPfwfDoJNkEoOIsXPTci+HOEhZ6MEhgBlS09HRehi27YKIoVwHSrmQGqHy0zfgOCaQhdEqnYbf/tlbSCZsCIGuQ08kCMebG0BicLo/MEgEeFvPGhInWlGz+V0EcwR0v4ZIno76mirU12xMp6nPeGy3qy5N96H92EFs/+wdhKMSuiERydXRsKsKRxp2QDcCg7YVl+XOUN9gVtA0A+uX/xypxHGMnTITLYcP4A+rXoTrWNA0X9ZGs1LQjSA2rHwOZrLtlLpsM+FFf+cbAUDmuKoPn69+CZt+L+G6rrdd3Y/Gd4eU+ul1DfJG7DcIGJyTIUYw6gUtRMAAD1IMZl09oYsAAuhMCt0fdI31QbB1MOsC0HX6TaQzsQIAUkGbGWyHQuEBx9bnM5gZoVAYBCjX9vbPRTwel8/eV9YOoGbcpBJITVPn+tjLnwVEUK7isRMnCce2kkdaDlYDgBg6tIyIiC3b3jRyVCHCORF2Xfc71xNYKUgp1PiJJXBZ7Ziam2plZiGam73R1d5ydFk4ksOl06YLM5X9Tu+FACKCbVkoGDGai6deAtM0347FYu4rr2yVIhYjl5nps+q12yzT2r3ghkUkhFDnzRG4QYAQEqaZ4rnzFghNl86xlkMrAeDgwZmuAIBlyyCWLV1qtbe2PjF95my65vqFqqPtuHem7gKHlBInTnRg3MRid/Ff3SU6jrf+17/cOb82Hme5dCkpAQCZ8/N/XzYj3tJ8eNld9z2ojZ9cYne2t6PPw5PnMaSUME0TgWDQvfehRzXbTO3dfaT2X8uZRVkZFNBtLVBWBhWPs9x/qOHvHMfe/thTv9SLJkywj7e2QEiJC+n8sLdlriFxohM+n+7+0xNPy8Kx4xPNTY2x5+5Z3JF+p3uuyUPmVtUvXt84bUThmHcs05r0m5eec77cuEEKKcnvD6SXoeepPpCXfrMsE2YqxeMnFrv3PPSoVjRhYsfh/fVLHrpj9uvd70ICPV+bE0Skfvr08oumzJr+u5xo3vcr3l+ND9eschr27SHLtIQQRGIQl6QDhbdxquC6iqUUaviI0TznmvnazbEfgVjtbjxQf9cjd165OX0pzDm1bA/ofrXsldXVD0ajuf9GRMP21NagtnoH6utq+djRJpby3N8rIAKUqxAMhTF24iQxbmIJSqZOg88wzMSJzleqt219/Oc/jbV90/Nd5XurOHOHkIj4qVc/KhhVOPZGfzC4GIQrWal8IXWcV0PB2zFqZ8YO27GXNx1uXP3onVfVAKc69JvoM9z75pXT8hd+H8kfWTDZH46EU6nOwV1Pf1toGuyU6XYm3J0/u/uKY5nH8XhclpWVqd7uDWcNZqaT19LPb3i2slZezllNW/8Po2MyDNYSPiEAAAAASUVORK5CYII='))
    (root/'favicons/wpo-16x16.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAADA0lEQVR4nHWTb0idZRjGf/f9Pu9533nWLGJImXb8c8gxEVbsT0fFsg9NlgUJDSEogz4UrPqwgij6EBGjor6EFET1IYjYohmN/qxVG6tt6nTZ1DnJDZIksA3PMfWc87zP0wezFrXr+3Vx37/7vsR7LyLivzlXah0dGekql4uGq8mBmoCG+uzw7o7qA9ZaBGDf+9/2Hfv68DtTE+MqIiCA/69fRLDWUpOpY1uutf/Vpx940hw+u9T2+r6X3v384AE2VFbaJEkE/z/uvxSYkIs/T/nFQuHx/sZbZs3IyPCu85MTxFGY2OKSCeM0qnrVgOJygfS6yF2YPufGx0bvVxEVZ0tU1Tazvethong9ziX/2sAD3nu8c7S099K45W6cs4oIqiiJLXFdVR1dj+xlY00T5eISoootF7HllVV+LiGM0+x86DnqWzqx5SIqilpXJqrYwNkf9jMzdoGmrfeujvpHnpb2Xu7qfRFbWsaWVqhr7qC4Yjl+8DVMGIF36Bpd7z3TZ74ku6WTVJzmmmuraLvvCbbv7CazuYOV5QWacz3MzYxTuDSHCWOc96sBzjnCqIKJkwOYVMjNm9rZsWsPS4V5fjp+lI6eZ6iuu43qhmbOfPcBiPzNR9cwmTAiPz/LxfFBOnqeYvPt3Zw49DZHPnqZyutv4J5HX6FweZ7Z6SFSUQXeuysCrkA+duxDaptu4teZMc6fPkT+91mGvnqPpq1Zpoa/YHHhN9SkWPsVIyJ+lYEjjCv4ZXqQ00eOMjn4GYktEUYVTA5+yo0NTUyeGsCkYrxzSBAgiDeJTUJry05FEVF8Yhl4aw/GhKTi9XgPhctz7H/jMUwqwpgYweMS65xLjNZns6dqMg1ayC94wCHiojjtNAidc85575yIumhd2qkGTgS3WMgnG6uqtTZTP6S726o/2ZbL9d+6o914RDUwKhqoaqBBYDQIjKoGKqKqgVHv0Ux2U9h6Z+f3fX13vCCrBQl48+PRZyfGfux2iTUgePw/t1pro8eDkGnMDu99MPe8iFz6E2PfRcd6KfwLAAAAAElFTkSuQmCC'))
    (root/'favicons/wpo-32x32.png').write_bytes(base64.b64decode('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'))
    icon = base64.b64decode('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')
    (root/"favicon.ico").write_bytes(icon)
    (root/"wpo-node-icon-v20.ico").write_bytes(icon)
    labels = (
        ("О сервисе", "Подключение", "Поддержка", "Сетевая инфраструктура", "Web Panel Online", "Единая точка управления сетевыми подключениями", "WPO объединяет управление нодами, пользователями и подписками в одной системе.", "Возможности сервиса", "Управление нодами", "Администрирование сетевых серверов из единой панели.", "Подписки", "Параметры доступа и сроки действия определяет администратор.", "Безопасность", "Доступ к сервису предоставляется авторизованным пользователям.", "Как получить доступ", "Обратитесь к администратору WPO за параметрами подключения и инструкциями.", "Помощь и поддержка", "По вопросам доступа и работы сервиса обращайтесь к администратору.", "Информация о сетевой ноде")
        if language == "ru" else
        ("About", "Access", "Support", "Network infrastructure", "Web Panel Online", "Centralized network connection management", "WPO brings node, user and subscription management into one system.", "Service features", "Node management", "Manage network servers from a central panel.", "Subscriptions", "Access settings and expiry are managed by your administrator.", "Security", "Service access is provided to authorized users.", "Get access", "Contact your WPO administrator for connection details and instructions.", "Help and support", "Contact your administrator with service and access questions.", "Network node information")
    )
    about, access, support, eyebrow, brand, headline, intro, features, f1, d1, f2, d2, f3, d3, access_title, access_text, support_title, support_text, footer = labels
    content = f"""<!doctype html>
<html lang="{language}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><link rel="icon" type="image/x-icon" href="/wpo-node-icon-v20.ico" sizes="16x16 32x32 48x48"><link rel="shortcut icon" href="/wpo-node-icon-v20.ico">
<style>
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:#0e1628;color:#edf3ff;font:16px system-ui,sans-serif}}a{{color:inherit;text-decoration:none}}.wrap{{max-width:1120px;margin:auto;padding:0 24px}}header{{border-bottom:1px solid #25334d}}nav{{display:flex;align-items:center;justify-content:space-between;gap:24px;min-height:76px;flex-wrap:wrap}}.brand{{display:flex;align-items:center;gap:12px;font-weight:750;font-size:22px}}.links{{display:flex;gap:24px;flex-wrap:wrap;color:#b9c8e0}}.hero{{padding:84px 0 70px;background:radial-gradient(ellipse at 85% 15%,#20396a 0,transparent 50%)}}.tag{{color:#86aeff;font-size:13px;letter-spacing:.1em;text-transform:uppercase}}h1{{font-size:clamp(32px,5vw,60px);line-height:1.12;max-width:820px;margin:18px 0}}p{{color:#b9c8e0;line-height:1.7;max-width:720px}}.cta{{display:inline-block;background:#3678d3;color:white;padding:14px 24px;border-radius:10px;margin-top:16px;font-weight:650}}section{{padding:42px 0}}h2{{font-size:28px;margin:0 0 20px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}}article,.panel{{background:#17243d;border:1px solid #2d4163;border-radius:18px;padding:26px}}article span{{color:#84abff;font-weight:700}}article h3{{font-size:20px;margin:16px 0 8px}}article p{{margin:0}}footer{{border-top:1px solid #25334d;margin-top:36px;padding:30px 0;color:#91a1bd}}@media(max-width:520px){{nav{{padding:16px 0}}.links{{gap:14px;font-size:14px}}.hero{{padding:48px 0}}section{{padding:28px 0}}}}
</style></head><body><header><nav class="wrap"><a class="brand" href="#top"><img src="/wpo-icon.png" width="36" height="36" alt="">WPO</a><div class="links"><a href="#about">{about}</a><a href="#access">{access}</a><a href="#support">{support}</a></div></nav></header>
<main id="top"><div class="hero"><div class="wrap"><div class="tag">{eyebrow}</div><h1>{brand}<br>{headline}</h1><p>{intro}</p><a class="cta" href="#access">{access_title}</a></div></div>
<section class="wrap" id="about"><h2>{features}</h2><div class="grid"><article><span>01</span><h3>{f1}</h3><p>{d1}</p></article><article><span>02</span><h3>{f2}</h3><p>{d2}</p></article><article><span>03</span><h3>{f3}</h3><p>{d3}</p></article></div></section>
<section class="wrap" id="access"><div class="panel"><h2>{access_title}</h2><p>{access_text}</p></div></section><section class="wrap" id="support"><h2>{support_title}</h2><p>{support_text}</p></section></main>
<footer><div class="wrap">Web Panel Online · {footer}</div></footer></body></html>"""

    if language == "ru":
        content = "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Сибирь — путевой журнал</title><link rel=\"icon\" href=\"/wpo-node-icon-v20.ico\"><style>\n*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#edf2ed;color:#203c32;font:16px system-ui,sans-serif}a{color:inherit}nav,main,footer{max-width:1180px;margin:auto;padding:24px}nav{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:15px}nav strong{letter-spacing:.14em;font-size:18px}nav a{margin-right:16px;text-decoration:none}.hero{position:relative;isolation:isolate;overflow:hidden;border-radius:24px;background:#c8ded4;min-height:460px;padding:clamp(25px,6vw,76px);display:flex;align-items:center}.hero svg{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:-2}.hero:after{content:\"\";position:absolute;inset:0;background:linear-gradient(90deg,#eff6ee 0%,#eff6eece 36%,transparent 83%);z-index:-1}.hero div{max-width:570px}.eyebrow,article small{font-weight:700;letter-spacing:.13em;font-size:12px;color:#497761}.hero h1{font-size:clamp(42px,7vw,78px);line-height:1.02;margin:18px 0;letter-spacing:-.045em}.hero p{line-height:1.7;max-width:430px}.button{display:inline-block;background:#214b3c;color:white;text-decoration:none;padding:14px 22px;border-radius:9px;font-weight:650}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px}section{margin:38px 0}article{background:#fff;border:1px solid #dae5dc;border-radius:18px;padding:24px}article h3{font-size:25px;margin:15px 0 8px}article p,section p{line-height:1.65;color:#496258}footer{font-size:13px;color:#63766c;border-top:1px solid #d6e2d9}@media(max-width:650px){.hero{min-height:420px}.hero:after{background:linear-gradient(90deg,#eff6eee8,#eff6ee70)}nav,main,footer{padding:16px}}\n</style></head><body><nav><strong>СИБИРЬ / ЖУРНАЛ</strong><div><a href=\"#places\">Места</a><a href=\"#nature\">Природа</a><a href=\"#travel\">Путешествия</a></div></nav><main><header class=\"hero\"><svg viewBox=\"0 0 1200 460\" preserveAspectRatio=\"xMidYMid slice\" aria-label=\"Иллюстрация сибирского хвойного леса и гор\" role=\"img\"><defs><linearGradient id=\"sky\" x2=\"0\" y2=\"1\"><stop stop-color=\"#a7c8d1\"/><stop offset=\"1\" stop-color=\"#f1e8ce\"/></linearGradient><linearGradient id=\"land\" x2=\"0\" y2=\"1\"><stop stop-color=\"#a8bba0\"/><stop offset=\"1\" stop-color=\"#375b4e\"/></linearGradient><g id=\"tree\"><path d=\"M-2 0V-95H2V0Z\" fill=\"#554d3f\"/><path d=\"M0-100L-13-69H-7L-20-44H-11L-28-15H28L11-44H20L7-69H13Z\"/></g></defs><rect width=\"1200\" height=\"460\" fill=\"url(#sky)\"/><circle cx=\"1000\" cy=\"100\" r=\"52\" fill=\"#fff2c9\" opacity=\".8\"/><path d=\"M0 270L160 120 310 205 470 85 640 235 805 70 970 180 1110 105 1200 190V460H0Z\" fill=\"#91adae\"/><path d=\"M0 290L205 210 390 270 590 165 805 255 1000 190 1200 245V460H0Z\" fill=\"#759b8d\"/><path d=\"M0 310Q180 250 400 310T800 280T1200 300V460H0Z\" fill=\"url(#land)\"/><use href=\"#tree\" transform=\"translate(0 250) scale(0.40)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(73 287) scale(0.69)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(146 324) scale(0.98)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(219 361) scale(1.27)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(292 398) scale(1.56)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(365 435) scale(0.60)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(438 282) scale(0.89)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(511 319) scale(1.18)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(584 356) scale(1.47)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(657 393) scale(0.51)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(730 430) scale(0.80)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(803 277) scale(1.09)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(876 314) scale(1.38)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(949 351) scale(0.42)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(1022 388) scale(0.71)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(1095 425) scale(1.00)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(1168 272) scale(1.29)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(41 309) scale(1.58)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(114 346) scale(0.62)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(187 383) scale(0.91)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(260 420) scale(1.20)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(333 267) scale(1.49)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(406 304) scale(0.53)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(479 341) scale(0.82)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(552 378) scale(1.11)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(625 415) scale(1.40)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(698 262) scale(0.44)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(771 299) scale(0.73)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(844 336) scale(1.02)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(917 373) scale(1.31)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(990 410) scale(1.60)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(1063 257) scale(0.64)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(1136 294) scale(0.93)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(9 331) scale(1.22)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(82 368) scale(1.51)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(155 405) scale(0.55)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(228 252) scale(0.84)\" fill=\"#244d43\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(301 289) scale(1.13)\" fill=\"#315f50\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(374 326) scale(1.42)\" fill=\"#426e59\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(447 363) scale(0.46)\" fill=\"#63836c\" opacity=\"0.48\"/><use href=\"#tree\" transform=\"translate(520 400) scale(0.75)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(593 437) scale(1.04)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(666 284) scale(1.33)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(739 321) scale(1.62)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(812 358) scale(0.66)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(885 395) scale(0.95)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(958 432) scale(1.24)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1031 279) scale(1.53)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1104 316) scale(0.57)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1177 353) scale(0.86)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(50 390) scale(1.15)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(123 427) scale(1.44)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(196 274) scale(0.48)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(269 311) scale(0.77)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(342 348) scale(1.06)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(415 385) scale(1.35)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(488 422) scale(1.64)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(561 269) scale(0.68)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(634 306) scale(0.97)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(707 343) scale(1.26)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(780 380) scale(1.55)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(853 417) scale(0.59)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(926 264) scale(0.88)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(999 301) scale(1.17)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1072 338) scale(1.46)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1145 375) scale(0.50)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(18 412) scale(0.79)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(91 259) scale(1.08)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(164 296) scale(1.37)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(237 333) scale(0.41)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(310 370) scale(0.70)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(383 407) scale(0.99)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(456 254) scale(1.28)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(529 291) scale(1.57)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(602 328) scale(0.61)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(675 365) scale(0.90)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(748 402) scale(1.19)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(821 439) scale(1.48)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(894 286) scale(0.52)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(967 323) scale(0.81)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1040 360) scale(1.10)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1113 397) scale(1.39)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1186 434) scale(0.43)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(59 281) scale(0.72)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(132 318) scale(1.01)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(205 355) scale(1.30)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(278 392) scale(1.59)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(351 429) scale(0.63)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(424 276) scale(0.92)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(497 313) scale(1.21)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(570 350) scale(1.50)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(643 387) scale(0.54)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(716 424) scale(0.83)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(789 271) scale(1.12)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(862 308) scale(1.41)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(935 345) scale(0.45)\" fill=\"#63836c\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1008 382) scale(0.74)\" fill=\"#244d43\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1081 419) scale(1.03)\" fill=\"#315f50\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(1154 266) scale(1.32)\" fill=\"#426e59\" opacity=\"0.95\"/><use href=\"#tree\" transform=\"translate(27 303) scale(1.61)\" fill=\"#63836c\" opacity=\"0.95\"/><path d=\"M0 430Q180 385 370 430T750 420T1200 410V460H0Z\" fill=\"#294f40\"/></svg><div><div class=\"eyebrow\">ПРИРОДА · ГОРОДА · ПУТЕШЕСТВИЯ</div><h1>Сибирь ближе, чем кажется.</h1><p>Путевой журнал о городах, хвойных лесах, реках и горных пейзажах Сибири.</p><a class=\"button\" href=\"#places\">Открыть журнал →</a></div></header><section id=\"places\"><div class=\"eyebrow\">ТРИ НАПРАВЛЕНИЯ</div><h2>Места, о которых стоит узнать</h2><div class=\"grid\"><article><small>01 / ГОРОД</small><h3>Новосибирск</h3><p>Город на Оби, известный Академгородком, театрами и архитектурой.</p></article><article><small>02 / ЕНИСЕЙ</small><h3>Красноярск</h3><p>Скальные массивы Красноярских Столбов и широкие берега Енисея.</p></article><article><small>03 / ГОРЫ</small><h3>Алтай</h3><p>Горные долины, бирюзовые реки и разнообразие природных ландшафтов.</p></article></div></section><section id=\"nature\"><h2>Природа Сибири</h2><p>Тайга, лиственницы, сосны и ели формируют обширные лесные ландшафты. Природные зоны региона различаются от степей до тундры.</p></section><section id=\"travel\"><h2>Путешествовать осознанно</h2><p>Выбирайте открытые маршруты, учитывайте сезон и погоду, берегите лес и не оставляйте мусор.</p></section></main><footer>Сибирь · Путевой журнал. Страница размещена на сервере сетевого сервиса WPO.</footer></body></html>"
    (root/"index.html").write_text(content, encoding="utf-8")


def ensure_node_site(domain, output, archive=None, language=None, *, replace=False):
    """Install a localized collection site; keep an existing site on routine updates."""
    domain=domain_name(domain)
    if language not in (None, "ru", "en"):
        raise ValueError("Unsupported site language")
    target=output/domain
    if target.is_symlink():
        raise ValueError("Недопустимая ссылка: " + domain)
    try:
        if complete_site(target) and not replace:
            return
        marker=json.loads((target/".wpo-template.json").read_text())
        if (replace and marker.get("source")=="collection" and marker.get("language")==language
                and archive is None and complete_site(target)):
            return
    except (OSError, ValueError, TypeError):
        pass
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        staging=Path(tmp)
        try:
            prepare([domain],staging,archive,language=language)
            if not complete_site(staging/domain):
                raise ValueError("Неполный шаблон")
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            # Never replace an existing site with a fallback after a failed download.
            # An explicitly requested archive must not silently be ignored either.
            if replace or archive is not None or target.exists():
                raise
            shutil.rmtree(staging/domain,ignore_errors=True)
            if language is not None:
                service_site(staging/domain, language)
            else:
                fallback_site(staging/domain)
            (staging/domain/".wpo-template.json").write_text(json.dumps({
                "source":"fallback","language":language,"template":"WPO"
            }))
            print("Коллекция недоступна: использован встроенный шаблон нужного языка",flush=True)
        if target.exists():
            target.rename(staging/"previous")
        try:
            (staging/domain).rename(target)
        except Exception:
            if (staging/"previous").exists():
                (staging/"previous").rename(target)
            raise

def localized_remote_choices(collections, language):
    """Build a bounded candidate pool from every pinned collection."""
    choices = []
    for collection in collections:
        dynamic = collection.get("language_detection") == "static-html"
        allowed = set(collection.get("languages", {}).get(language, []))
        if not dynamic and not allowed:
            continue
        repo = collection["repository"].removeprefix("https://github.com/")
        rev = collection["revision"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not re.fullmatch(r"[a-f0-9]{40}", rev):
            raise ValueError("Некорректный каталог шаблонов")
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/git/trees/{rev}?recursive=1",
            headers={"User-Agent":"WPO-installer"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read(16 * 1024 * 1024))
            if payload.get("truncated"):
                raise ValueError("Неполный каталог шаблонов")
            files = {}
            for entry in payload["tree"]:
                path = PurePosixPath(entry["path"])
                if path.is_absolute() or ".." in path.parts or "\\" in entry["path"]:
                    raise ValueError("Небезопасный путь шаблона")
                if entry.get("type") == "blob" and entry.get("mode") in ("100644", "100755"):
                    size = int(entry["size"])
                    if size < 0:
                        raise ValueError("Некорректный размер файла")
                    files[path] = size
        except (OSError, ValueError, KeyError) as error:
            print("Коллекция "+collection["name"]+" недоступна: "+str(error),flush=True)
            continue
        single = collection.get("layout") == "single-html"
        for path, size in files.items():
            if not size:
                continue
            if single:
                if str(path) not in allowed or len(path.parts) != 1:
                    continue
                name = str(path)
                group = [(path, PurePosixPath("index.html"), size)]
            else:
                if path.name != "index.html" or len(path.parts) != 2:
                    continue
                folder = path.parent
                name = str(folder)
                if not dynamic and name not in allowed:
                    continue
                group = [(p,p.relative_to(folder),n) for p,n in files.items() if p.is_relative_to(folder)]
            if len(group) > 800 or sum(n for _,_,n in group) > 8 * 1024 * 1024:
                continue
            choices.append((collection, repo, rev, name, group, dynamic, single))
    return choices

def static_template_language(raw):
    """Inspect actual visible text, including legacy pages without html lang."""
    class Visible(HTMLParser):
        def __init__(self):
            super().__init__()
            self.lang = ""
            self.parts = []
            self.ignored = 0
        def handle_starttag(self, tag, attrs):
            if tag == "html":
                self.lang = (dict(attrs).get("lang") or "").lower().split("-")[0]
            if tag in ("script", "style"):
                self.ignored += 1
        def handle_endtag(self, tag):
            if tag in ("script", "style") and self.ignored:
                self.ignored -= 1
        def handle_data(self, data):
            if not self.ignored:
                self.parts.append(data)
    page = Visible()
    page.feed(raw.decode("utf-8", errors="replace"))
    visible = " ".join(page.parts)
    ru = len(re.findall(r"[А-Яа-яЁё]{3,}", visible))
    latin = len(re.findall(r"[A-Za-z]{3,}", visible))
    if ru >= 3 and ru > latin / 3:
        return "ru"
    if ru or page.lang not in ("", "en"):
        return None
    english = len(re.findall(r"\b(?:the|and|you|your|our|with|for|home|about|contact|services|welcome|read|more|work|this|from|all|are|blog|portfolio|menu|design|website)\b", visible, re.I))
    if latin >= 5 and (page.lang == "en" or english >= 3):
        return "en"
    return None

def prepare_localized_remote(domains, output, work, collections, language):
    choices = localized_remote_choices(collections, language)
    rng = secrets.SystemRandom()
    rng.shuffle(choices)
    # Russian candidates in the large unclassified Simple collection are probed
    # in small batches; avoid making an installation wait on hundreds of files.
    if language == "ru":
        known = [c for c in choices if not c[5]]
        unknown = [c for c in choices if c[5]]
        choices = unknown[:8] + known + unknown[8:]
    if not choices:
        raise ValueError("Нет шаблонов нужного языка")
    staged = []
    used = set()
    def fetch(repo, rev, path, size):
        url = f"https://raw.githubusercontent.com/{repo}/{rev}/" + urllib.parse.quote(str(path))
        with urllib.request.urlopen(url, timeout=20) as response:
            data = response.read(size+1)
        if len(data) != size:
            raise ValueError("Повреждённый файл шаблона")
        return data
    for i,domain in enumerate(domains):
        target = work/("localized-"+str(i))
        for collection,repo,rev,name,group,dynamic,single in choices:
            key=(repo,name)
            if key in used:
                continue
            try:
                index = next((p,n) for p,relative,n in group if relative==PurePosixPath("index.html"))
                raw = fetch(repo,rev,*index)
                if dynamic and static_template_language(raw) != language:
                    continue
                target.mkdir()
                def download(item):
                    path,relative,size=item
                    dest=target.joinpath(*relative.parts)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    data=raw if relative==PurePosixPath("index.html") else fetch(repo,rev,path,size)
                    dest.write_bytes(data)
                with ThreadPoolExecutor(max_workers=8) as executor:
                    list(executor.map(download,group))
                script=collection.get("localized_scripts",{}).get(name)
                if script:
                    bundle=target/script
                    source=bundle.read_bytes()
                    marker=b'fallbackLng:"en"'
                    if source.count(marker)!=1:
                        raise ValueError("Не удалось зафиксировать язык шаблона")
                    bundle.write_bytes(source.replace(marker, b'lng:"'+language.encode()+b'",'+marker,1))
                if single:
                    index_file=target/"index.html"
                    index_file.write_text(index_file.read_text(encoding="utf-8").replace("CHANGEMEPLS",domain),encoding="utf-8")
                if not complete_site(target):
                    raise ValueError("Неполный шаблон")
                (target/".wpo-template.json").write_text(json.dumps({
                    "source":"collection","collection":collection["name"],"template":name,
                    "revision":rev,"language":language
                }))
                used.add(key)
                staged.append((domain,target))
                print("Шаблон: "+collection["name"]+"/"+name+" ("+language+")",flush=True)
                break
            except (OSError,ValueError,KeyError,StopIteration) as error:
                shutil.rmtree(target,ignore_errors=True)
                print("Пропущен шаблон "+name+": "+str(error),flush=True)
        else:
            raise ValueError("Не найден рабочий шаблон нужного языка")
    for domain,target in staged:
        if (output/domain).exists():
            raise ValueError("Каталог создан параллельно: "+domain)
        target.rename(output/domain)

def prepare_remote(domains, output, work, language=None):
    """Fetch only small complete sites from the pinned collection."""
    collections = json.loads(CATALOG.read_text())["collections"]
    if language is not None:
        return prepare_localized_remote(domains, output, work, collections, language)
    collection = collections[0] if language is None else next(
        (item for item in collections if item.get("languages", {}).get(language)), None)
    if collection is None:
        raise ValueError("Нет проверенной языковой группы шаблонов")
    allowed = None if language is None else set(collection["languages"][language])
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
        if allowed is not None and str(folder) not in allowed:
            continue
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
        (target / ".wpo-template.json").write_text(json.dumps({
            "source":"collection","collection":collection["name"],"template":str(folder),
            "revision":rev,"language":language
        }))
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

def archive_site_language(raw):
    """Conservative language detection for an authorized local archive."""
    class PageLanguage(HTMLParser):
        lang = ""
        text = []
        ignored = 0
        def __init__(self):
            super().__init__()
            self.text = []
        def handle_starttag(self, tag, attrs):
            if tag == "html":
                self.lang = (dict(attrs).get("lang") or "").lower().split("-")[0]
            if tag in ("script", "style"):
                self.ignored += 1
        def handle_endtag(self, tag):
            if tag in ("script", "style") and self.ignored:
                self.ignored -= 1
        def handle_data(self, data):
            if not self.ignored:
                self.text.append(data)
    page = PageLanguage()
    page.feed(raw.decode("utf-8", errors="replace"))
    visible = " ".join(page.text)
    if re.search(r"[А-Яа-яЁё]{3,}", visible):
        return "ru" if page.lang in ("", "ru", "en") else None
    if page.lang == "en" and re.search(r"[A-Za-z]{3,}", visible):
        return "en"
    return None

def prepare(domains, output, archive=None, language=None):
    if language not in (None, "ru", "en"):
        raise ValueError("Unsupported site language")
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
            prepare_remote(pending, output, work, language=language)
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
            if language is not None:
                matching=[]
                for folder in choices:
                    index=str(folder/"index.html")
                    if z.getinfo(index).file_size > 1024*1024:
                        continue
                    if archive_site_language(z.read(index)) == language:
                        matching.append(folder)
                choices=matching
                if not choices:
                    raise ValueError("В архиве нет подтверждённых шаблонов нужного языка")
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
                (target/".wpo-template.json").write_text(json.dumps({
                    "source":"collection","collection":"local archive","template":str(selected),"language":language
                }))
                staged.append((d,target))
        for d, target in staged:
            if (output / d).exists():
                raise ValueError("Каталог создан параллельно: " + d)
            target.rename(output / d)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("/var/www/wpo"))
    p.add_argument("--archive", type=Path, help="Local collection archive with permission to use")
    p.add_argument("--language", choices=["ru","en"])
    p.add_argument("domains", nargs="+")
    args = p.parse_args()
    try:
        prepare(args.domains, args.root, args.archive, language=args.language)
    except Exception as e:
        p.exit(1, "Установка шаблона сайта: ошибка: " + str(e) + "\n")
    print("Шаблон сайта установлен")

if __name__ == "__main__":
    main()
