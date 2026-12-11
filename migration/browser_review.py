"""Read-only browser review of the exact published WPO package, using synthetic data."""
from pathlib import Path
import json,sys,os,time,tarfile
sys.path.insert(0,str(Path(__file__).parent/"tests"))
from test_packaged_http import PackagedApplication as App,ENGINE,PANEL,SUB
from playwright.sync_api import sync_playwright
App.setUpClass()
scope=App.scope
root=Path(App.temp.name)
scope["LOGO"]=str(ENGINE/"panel-logo.png")
scope["FLAGS"]=str(root/"flags")
with tarfile.open(ENGINE/"wpp-panel/flags.tar.gz") as f:f.extractall(root,filter="data")
for key in ("SITE_SOURCE","SITE_INDEX","SITE_DRAFT","CUSTOM_PRESETS_FILE","SITE_CSS","SITE_JS"):
    scope[key]=str(root/key)
Path(scope["SITE_SOURCE"]).write_text("<html><body>WPO preview</body></html>")
scope["openflux"].profile_states=lambda:[]
scope["web_updates"].current_version=lambda:"1.0.0"
scope["web_updates"].get_status=lambda:{"current":"1.0.0","available":False,"auto_update":{"enabled":False}}
scope["components"].status=lambda:{"current":{"xray":"26.7.28","openflux":"0.13.0"}}
sample={"time":int(time.time()),"cpu":42,"cores":4,"ram_total":8589934592,"ram_used":2147483648,"swap_total":1073741824,"swap_used":0,"disk_total":50000000000,"disk_used":10000000000,"uptime":3600,"up":104857600,"down":314572800,"up_rate":100,"down_rate":200,"services":{"xray":{"state":"active","start_us":1000000},"panel":{"state":"active","memory":1000000,"tasks":2}}}
scope["server_metrics"].STATE.write_text(json.dumps({"latest":sample,"history":[sample]}))
origin="http://127.0.0.1:"+str(App.server.server_port)
out=Path("browser-review");out.mkdir(exist_ok=True)
report=[]
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        ctx=browser.new_context(viewport={"width":1440,"height":900},locale="ru-RU")
        page=ctx.new_page();errors=[];failed=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("response",lambda r:failed.append([r.status,r.url.split(origin)[-1]]) if r.status>=400 else None)
        def route(r):
            if not r.request.url.startswith(origin+"/"):r.abort();return
            if r.request.method!="GET" and r.request.url!=origin+PANEL+"/login":r.fulfill(status=403,body="Read-only preview");return
            r.continue_()
        ctx.route("**/*",route)
        page.goto(origin+PANEL+"/login")
        page.screenshot(path=str(out/"00-login.png"))
        page.locator("input[name=user]").fill("smoke")
        page.locator("input[name=password]").fill("smoke-only-password")
        page.locator("button[type=submit]").first.click()
        page.wait_for_url("**/dashboard",timeout=8000)
        for i,tab in enumerate(["dashboard","connections","users","monitoring","cascade","nodes","routing","cdn-doctor","updates","settings","sapphire"],1):
            errors.clear();failed.clear()
            try:
                res=page.goto(origin+(SUB if tab=="sapphire" else PANEL+"/"+tab),timeout=12000)
                page.wait_for_timeout(900)
                shot=f"{i:02d}-{tab}.png"
                page.screenshot(path=str(out/shot))
                entry={"tab":tab,"status":res.status if res else None,"title":page.title(),"sidebar":page.locator(".sider-brand").count(),"heading":page.locator("h1,h2").all_text_contents()[:9],"errors":errors[:8],"failed":failed[:8],"screenshot":shot}
            except Exception as e:entry={"tab":tab,"error":str(e),"errors":errors[:8]}
            report.append(entry)
            print(json.dumps(entry,ensure_ascii=False),flush=True)
        browser.close()
finally:
    (out/"review.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    App.doClassCleanups()
