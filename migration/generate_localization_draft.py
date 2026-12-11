#!/usr/bin/env python3
"""Offline draft translation of source-owned UI labels only.
No user data, account keys, runtime traffic, or external translation API.
The generated catalog is for review and is not an approval to publish.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

MODEL="facebook/m2m100_418M"
REVISION="55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636"
LOCALES=("ar-EG","en-US","fa-IR","zh-CN","zh-TW","ja-JP","ru-RU","vi-VN","es-ES","id-ID","uk-UA","tr-TR","pt-BR","sk-SK")
TECH=re.compile(r"https?://[^\s]+|\b(?:VLESS|Reality|REALITY|Hysteria2|AmneziaWG|AmneziaVPN|AWG|Xray|XHTTP|OpenFlux|MTProto|NaiveProxy|Mieru|Telegram|Happ|INCY|HWID|UUID|SSH|DNS|GeoSite|GeoIP|TCP|UDP|TLS|HTTPS|JSON|HTML|API|VPS|CDN|USDT|TRC20|Caddy|GitHub|Android|iPhone|iPad|Apple TV|Windows|Firefox|Cloudflare|Google|MAX|WPP|WPO|AES-256-GCM|Node API token|root|addEventListener)\b")
CYRILLIC=re.compile(r"[А-Яа-яЁё]")
def source_labels(report):
    labels=set()
    for field in ("untranslated","dynamic_untranslated"):
        for values in report[field].values():
            labels.update(values)
    return sorted(labels)

def validate(source,target,locale):
    flags=[]
    if not target.strip():flags.append("empty")
    if len(target)>max(80,4*len(source)):flags.append("long")
    if locale not in ("ru-RU","uk-UA") and CYRILLIC.search(target):flags.append("cyrillic")
    if locale!="ru-RU" and target==source and CYRILLIC.search(source):flags.append("unchanged")
    if "\ufffd" in target:flags.append("invalid character")
    for term in set(TECH.findall(source)):
        if term.casefold() not in target.casefold():flags.append("technical term: "+term)
    for token in re.findall(r"\b\d+(?:[.-]\d+)*\b",source):
        if token not in target:flags.append("number: "+token)
    return flags

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--inventory",required=True)
    p.add_argument("--model",required=True)
    p.add_argument("--converted",required=True)
    p.add_argument("--out",required=True)
    args=p.parse_args()
    import ctranslate2
    from transformers import M2M100Tokenizer
    from opencc import OpenCC
    report=json.loads(Path(args.inventory).read_text(encoding="utf-8"))
    labels=source_labels(report)
    if not 0<len(labels)<10000:raise ValueError("Unexpected source inventory")
    tokenizer=M2M100Tokenizer.from_pretrained(args.model,src_lang="ru",local_files_only=True)
    translator=ctranslate2.Translator(args.converted,device="cpu",compute_type="int8",intra_threads=4)
    converter=OpenCC("s2t")
    tokens=[tokenizer.convert_ids_to_tokens(tokenizer.encode(text)) for text in labels]
    catalog={}
    reviews=[]
    for locale in LOCALES:
        lang=locale[:2]
        if locale=="ru-RU":values=labels
        elif locale=="zh-TW":values=[converter.convert(catalog["zh-CN"][x]) for x in labels]
        else:
            prefix=tokenizer.get_lang_token(lang)
            results=translator.translate_batch(tokens,target_prefix=[[prefix] for _ in tokens],batch_type="tokens",max_batch_size=512,beam_size=3,max_decoding_length=320)
            values=[tokenizer.decode(tokenizer.convert_tokens_to_ids(res.hypotheses[0]),skip_special_tokens=True).strip() for res in results]
        if len(values)!=len(labels):raise ValueError(locale+" incomplete")
        catalog[locale]=dict(zip(labels,values))
        for source,target in zip(labels,values):
            flags=validate(source,target,locale)
            if flags:reviews.append({"locale":locale,"source":source,"translation":target,"flags":flags})
        print(locale,len(values),"labels generated",flush=True)
    output=Path(args.out)
    output.mkdir(parents=True,exist_ok=True)
    data={"model":MODEL,"revision":REVISION,"inventory_sha256":hashlib.sha256(Path(args.inventory).read_bytes()).hexdigest(),"status":"machine-translated draft; review required","catalog":catalog}
    (output/"native-localization-draft.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (output/"translation-review.json").write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Draft:",len(labels),"source labels,",len(LOCALES),"locales;",len(reviews),"entries flagged for review.",flush=True)
if __name__=="__main__":main()
