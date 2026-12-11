#!/usr/bin/env python3
"""Mark source-owned static UI text, never credentials or user values."""
import argparse,hashlib,json,re
from pathlib import Path
LABELS=json.loads(Path(__file__).with_name("native-label-map.json").read_text(encoding="utf-8"))
SUPPORTED=("ru-RU","en-US")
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
    runtime=json.loads((directory.parents[2]/"frontend/src/i18n/nativeCascadeRuntimeMessages.json").read_text(encoding="utf-8"))
    english=json.loads((directory.parents[2]/"frontend/src/i18n/nativeEnglishMessages.json").read_text(encoding="utf-8"))
    for label,key in list(LABELS.items()):
        if key.startswith("nativeEnglish."):
            name=key.split(".",1)[1]
            if any(not english.get(locale,{}).get(name) for locale in SUPPORTED):del LABELS[label]
            continue
        if key.startswith("nativeCascadeRuntime."):
            name=key.split(".",1)[1]
            if any(not runtime.get(locale,{}).get(name) for locale in SUPPORTED):
                del LABELS[label]
            continue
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
TAG=re.compile(r'(?P<open><(?P<tag>h[1-4]|button|summary|label|th|option|span|a|p|b|small|strong|legend|em)(?:\s[^<>]*?)?>)(?P<text>[^<>{}\n]{1,300})(?P<close></(?P=tag)>)')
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
            if original not in ("Загружаем версии…","Сначала загрузите список","VLESS Reality · порт 443"):
                missing.add(original)
                return m.group(0)
            # Preserve the implicit technical option value exactly when changing the display label.
            if original in LABELS:
                translated.add(original)
                return m.group("open")[:-1]+' value="'+original+'" data-wpo-msg='+LABELS[original]+">"+m.group("text")+m.group("close")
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


# Match only literal assignments to user-visible JS text properties.
# No rewriting of form values, configuration, node names, or server data.
DYNAMIC_TEXT=re.compile(r'(?P<lhs>\.(?:textContent|innerText)\s*=(?!=)\s*)(?P<quote>["\x27])(?P<text>[^"\'\\{}\n]{1,400})(?P=quote)')
def annotate_dynamic(source):
    translated=set()
    missing=set()
    def replace(m):
        original=m.group("text")
        text=original.strip()
        if not literal(text):return m.group(0)
        if text not in LABELS:
            missing.add(text)
            return m.group(0)
        translated.add(text)
        q=m.group("quote")
        arg=q+original+q
        key=q+LABELS[text]+q
        return m.group("lhs")+"(globalThis.wpoNativeText?.("+key+","+arg+")??"+arg+")"
    return DYNAMIC_TEXT.sub(replace,source),translated,missing


# These two small, pinned JS files were inspected: their Cyrillic literal
# strings are UI text, not protocol values, request arguments or selectors.
# Localize complete literals in ternaries, errors, toasts and text assignments.
# Do not apply this transform to the much larger mixed Python/JS UI module.
CASCADE_LITERAL=re.compile(r'(?P<quote>["\x27])(?P<text>[^"\'\\\n]*[А-Яа-яЁё][^"\'\\\n]*)(?P=quote)')
def annotate_cascade_script(source):
    translated=set()
    missing=set()
    source=source.replace("active.length===1?'1 сервер':active.length+' сервера'",
                          "active.length===1?'1 сервер':active.length===2?'2 сервера':'3 сервера'")
    def replace(m):
        original=m.group("text")
        text=original.strip()
        key=LABELS.get(text)
        if not key:
            missing.add(text)
            return m.group(0)
        translated.add(text)
        q=m.group("quote")
        arg=q+original+q
        return "(globalThis.wpoNativeText?.("+q+key+q+","+arg+")??"+arg+")"
    return CASCADE_LITERAL.sub(replace,source),translated,missing

def build_native_messages(root):
    project=Path(__file__).resolve().parents[1]
    sources=project/"frontend/src/i18n"
    extras={
        "nativeCascade":json.loads((sources/"nativeCascadeMessages.json").read_text(encoding="utf-8")),
        "nativePanel":json.loads((sources/"nativePanelMessages.json").read_text(encoding="utf-8")),
        "nativeEnglish":json.loads((sources/"nativeEnglishMessages.json").read_text(encoding="utf-8")),
        "nativeCascadeRuntime":json.loads((sources/"nativeCascadeRuntimeMessages.json").read_text(encoding="utf-8")),
    }
    engine=(sources/"engineMessages.ts").read_text(encoding="utf-8")
    extras["engine"]=json.JSONDecoder().raw_decode(engine[engine.index("= {")+2:])[0]
    keys=set(LABELS.values())
    data={}
    for locale in SUPPORTED:
        catalog=json.loads((project/"internal/web/translation"/(locale+".json")).read_text(encoding="utf-8"))
        for namespace,table in extras.items():catalog[namespace]=table[locale]
        data[locale]={key:lookup(catalog,key) for key in sorted(keys) if lookup(catalog,key)}
    # This is static data, generated from committed dictionaries, not user input.
    # It runs before the donor's classic scripts; no runtime network translator.
    js="(()=>{'use strict';const messages="+json.dumps(data,ensure_ascii=True,separators=(",",":"))+";"
    js+=r"""const raw=(document.cookie.split(';').map(x=>x.trim()).find(x=>x.startsWith('lang='))||'').slice(5);
let lang;try{lang=decodeURIComponent(raw)}catch{lang=''}
if(!Object.hasOwn(messages,lang)){
 const nav=navigator.language||'en-US';
 lang=/^ru(?:-|$)/i.test(nav)?'ru-RU':'en-US';
}
globalThis.wpoNativeText=(key,original)=>{
 if(typeof original!=='string'||lang==='ru-RU')return original;
 const value=Object.hasOwn(messages[lang],key)?messages[lang][key]:null;
 if(typeof value!=='string')return original;
 return (original.match(/^\s*/)||[''])[0]+value+(original.match(/\s*$/)||[''])[0];
};
})();"""
    assets=root/"wpo-sapphire/assets"
    if assets.is_dir():(assets/"wpo-native-messages.js").write_text(js,encoding="utf-8")

def run(root,report,strict=False):
    root=Path(root)
    all_missing={}
    all_translated={}
    dynamic_missing={}
    dynamic_translated={}
    review_file=Path(__file__).with_name("native-reviewed-sources.json")
    reviewed=json.loads(review_file.read_text(encoding="utf-8"))
    unreviewed={}
    for name in ("wpp_ui.py","wpp_cascade_ui.py","wpp_cascade_ops_ui.py","wpp_ssh_cascade_ui.py","frontend/cascade/editor.html","frontend/cascade/methods.html","frontend/cascade/production.js","frontend/cascade/methods.js"):
        path=root/name
        if not path.is_file():raise ValueError("Missing native UI source "+name)
        raw=path.read_text(encoding="utf-8")
        digest=hashlib.sha256(raw.encode()).hexdigest()
        if reviewed.get(name)!=digest:unreviewed[name]=digest
        if name=="frontend/cascade/editor.html":
            # Apply the same static text replacements as render() before marking.
            # Do not mark the preview span: render() removes it by exact match.
            raw=raw.replace("Сохранить черновик","Применить цепочку").replace("Проверить выбор","Проверить цепочку").replace("Макет интерфейса · серверы не изменяются","Настройки только для выбранного подключения")
        source,translated,missing=annotate(raw)
        if name=="frontend/cascade/editor.html":
            source=source.replace("<span data-wpo-msg=nativeCascade.preview>ПРЕДПРОСМОТР</span>","<span>ПРЕДПРОСМОТР</span>")
        if name in ('frontend/cascade/production.js','frontend/cascade/methods.js'):
            source,dyn_done,dyn_missing=annotate_cascade_script(source)
        else:
            source,dyn_done,dyn_missing=annotate_dynamic(source)
        dynamic_missing[name]=sorted(dyn_missing)
        dynamic_translated[name]=sorted(dyn_done)
        path.write_text(source,encoding="utf-8")
        all_missing[name]=sorted(missing)
        all_translated[name]=sorted(translated)
    build_native_messages(root)
    # A missing dynamic message or an unaudited source blocks publication.
    # Review hashes pin the exact source revision; no unconditional pass flag.
    result={"scope":"literal HTML text, attributes and direct JS text assignments",
            "translated":all_translated,"untranslated":all_missing,
            "dynamic_translated":dynamic_translated,"dynamic_untranslated":dynamic_missing,
            "unreviewed_sources":unreviewed,
            "dynamic_ui_review_complete":not unreviewed and not any(dynamic_missing.values())}
    Path(report).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Native UI: "+str(sum(map(len,all_translated.values())))+" localized static labels, "+
          str(sum(map(len,all_missing.values())))+" uncovered static labels; "+str(sum(map(len,dynamic_missing.values())))+" uncovered dynamic labels; "+str(len(unreviewed))+" sources require review")
    if strict and (any(all_missing.values()) or not result["dynamic_ui_review_complete"]):
        raise SystemExit("Full native localization gate is not satisfied.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root")
    p.add_argument("--report",required=True)
    p.add_argument("--strict",action="store_true")
    args=p.parse_args()
    run(args.root,args.report,args.strict)
