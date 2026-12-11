#!/usr/bin/env python3
"""Mark source-owned static UI text, never credentials or user values."""
import argparse,json,re
from pathlib import Path
LABELS=json.loads(Path(__file__).with_name("native-label-map.json").read_text(encoding="utf-8"))
SUPPORTED=("ar-EG","en-US","fa-IR","zh-CN","zh-TW","ja-JP","ru-RU","vi-VN","es-ES","id-ID","uk-UA","tr-TR","pt-BR","sk-SK")
def lookup(catalog,key):
    for part in key.split("."):
        if not isinstance(catalog,dict) or part not in catalog:return None
        catalog=catalog[part]
    return catalog if isinstance(catalog,str) else None

def validate_label_catalog():
    directory=Path(__file__).resolve().parents[1]/"internal/web/translation"
    catalogs=[json.loads((directory/(locale+".json")).read_text(encoding="utf-8")) for locale in SUPPORTED]
    cascade=json.loads((directory.parents[2]/"frontend/src/i18n/nativeCascadeMessages.json").read_text(encoding="utf-8"))
    panel=json.loads((directory.parents[2]/"frontend/src/i18n/nativePanelMessages.json").read_text(encoding="utf-8"))
    for label,key in list(LABELS.items()):
        if key.startswith("nativePanel."):
            name=key.split(".",1)[1]
            if any(not panel.get(locale,{}).get(name) for locale in SUPPORTED):
                del LABELS[label]
            continue
        if key.startswith("nativeCascade."):
            name=key.split(".",1)[1]
            if any(not cascade.get(locale,{}).get(name) for locale in SUPPORTED):
                del LABELS[label]
            continue
        if key.startswith("engine."):continue
        values=[lookup(catalog,key) for catalog in catalogs]
        if any(not value or re.search(r"[{}<>]",value) for value in values):
            del LABELS[label]
validate_label_catalog()
CYRILLIC=re.compile(r"[А-Яа-яЁё]")
TAG=re.compile(r'(?P<open><(?P<tag>h[1-4]|button|summary|label|th|option|span|a|p|b|small|strong)(?:\s[^<>]*?)?>)(?P<text>[^<>{}\n]{1,300})(?P<close></(?P=tag)>)')
ATTR=re.compile(r'(?<![\w-])(?P<name>placeholder|aria-label|title)=(?P<quote>["\x27])(?P<text>[^<>{}\n"\x27]{1,200})(?P=quote)')
START=re.compile(r'<[a-zA-Z][a-zA-Z0-9:-]*(?:\s[^<>]*?)?>')

def literal(text):
    return bool(CYRILLIC.search(text) and not any(c in text for c in ("'",'"',"\\","&",chr(96))))

def annotate(source):
    translated=set()
    missing=set()
    def tag(m):
        original=m.group("text").strip()
        if not literal(original):
            return m.group(0)
        if m.group("tag")=="option" and not re.search(r"\bvalue\s*=",m.group("open")):
            missing.add(original)
            return m.group(0)
        if original not in LABELS:
            missing.add(original)
            return m.group(0)
        translated.add(original)
        return m.group("open")[:-1]+" data-wpo-msg="+LABELS[original]+">"+m.group("text")+m.group("close")
    source=TAG.sub(tag,source)
    def attrs(m):
        tag=m.group()
        additions=[]
        for item in ATTR.finditer(tag):
            original=item.group("text").strip()
            if not literal(original):continue
            if original not in LABELS:
                missing.add(original)
                continue
            translated.add(original)
            additions.append(" data-wpo-"+item.group("name")+"="+LABELS[original])
        if not additions:return tag
        if tag.endswith("/>"):return tag[:-2]+"".join(additions)+"/>"
        return tag[:-1]+"".join(additions)+">"
    return START.sub(attrs,source),translated,missing

def run(root,report,strict=False):
    root=Path(root)
    all_missing={}
    all_translated={}
    for name in ("wpp_ui.py","wpp_cascade_ui.py","wpp_cascade_ops_ui.py","wpp_ssh_cascade_ui.py","frontend/cascade/editor.html","frontend/cascade/methods.html","frontend/cascade/production.js","frontend/cascade/methods.js"):
        path=root/name
        if not path.is_file():raise ValueError("Missing native UI source "+name)
        raw=path.read_text(encoding="utf-8")
        if name=="frontend/cascade/editor.html":
            # Apply the same static text replacements as render() before marking.
            # Do not mark the preview span: render() removes it by exact match.
            raw=raw.replace("Сохранить черновик","Применить цепочку").replace("Проверить выбор","Проверить цепочку").replace("Макет интерфейса · серверы не изменяются","Настройки только для выбранного подключения")
        source,translated,missing=annotate(raw)
        if name=="frontend/cascade/editor.html":
            source=source.replace("<span data-wpo-msg=nativeCascade.preview>ПРЕДПРОСМОТР</span>","<span>ПРЕДПРОСМОТР</span>")
        path.write_text(source,encoding="utf-8")
        all_missing[name]=sorted(missing)
        all_translated[name]=sorted(translated)
    result={"scope":"static source-owned text and attributes only","translated":all_translated,
            "untranslated":all_missing,"dynamic_ui_review_complete":False}
    Path(report).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Native UI: "+str(sum(map(len,all_translated.values())))+" localized static labels, "+
          str(sum(map(len,all_missing.values())))+" uncovered static labels; dynamic audit incomplete")
    if strict and (any(all_missing.values()) or not result["dynamic_ui_review_complete"]):
        raise SystemExit("Full native localization gate is not satisfied.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root")
    p.add_argument("--report",required=True)
    p.add_argument("--strict",action="store_true")
    args=p.parse_args()
    run(args.root,args.report,args.strict)
