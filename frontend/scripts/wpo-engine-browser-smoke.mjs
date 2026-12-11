import { chromium } from 'playwright';
import { createServer } from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';

const root=path.resolve(process.env.WPO_ENGINE_ROOT,'wpo-sapphire');
const prefix='/wpp-sub/_sapphire/assets/';
const panel='/panel-wpotest';
const assetTypes={'.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.json':'application/json','.png':'image/png','.webp':'image/webp','.woff2':'font/woff2'};
const sample={time:Math.floor(Date.now()/1000),cpu:42,cores:4,ram_total:8589934592,ram_used:2147483648,swap_total:1073741824,swap_used:0,disk_total:50000000000,disk_used:10000000000,uptime:3600,up:4096,down:8192,up_rate:100,down_rate:200,tcp_count:5,udp_count:3,services:{xray:{state:'active',start_us:1000000},panel:{state:'active',memory:1000000,tasks:2}}};
let overviewRequests=0,unexpected=[];
const screenshots=path.resolve('wpo-ui-review');await fs.mkdir(screenshots,{recursive:true});
const server=createServer(async(req,res)=>{
  try{
    const url=new URL(req.url,'http://127.0.0.1');
    const send=(status,mime,body)=>{res.writeHead(status,{'Content-Type':mime,'Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'"});res.end(body)};
    if(url.pathname.startsWith(prefix)){
      const name=url.pathname.slice(prefix.length);
      if(!/^[A-Za-z0-9_.-]+$/.test(name))return send(404,'text/plain','bad');
      return send(200,assetTypes[path.extname(name)]||'application/octet-stream',await fs.readFile(path.join(root,'assets',name)));
    }
    if(url.pathname===panel+'/wpo-overview'){
      overviewRequests++;
      return send(200,'application/json',JSON.stringify({latest:sample,history:[sample],panel_version:'1.0.0',xray_version:'26.7.28'}));
    }
    if(url.pathname===panel+'/login'){
      if(req.method==='POST'){
        let data='';for await(const chunk of req)data+=chunk;
        const body=new URLSearchParams(data);
        if(body.get('user')==='smoke'&&body.get('password')==='smoke-only-password'){
          res.writeHead(303,{'Location':panel+'/dashboard'});res.end();return;
        }
        return send(401,'text/plain','Wrong password');
      }
      return send(200,'text/html',await fs.readFile(path.join(root,'engine-login.html'),'utf8'));
    }
    if(url.pathname===panel+'/dashboard'||url.pathname===panel+'/users'){
      const template=await fs.readFile(path.join(root,'engine-panel.html'),'utf8');
      const body='<div class="app"><div id="wpo-engine-sidebar"></div><div class="workspace"><header class="appbar">fallback</header><main>'+ (url.pathname.endsWith('dashboard')?'<div id="wpo-engine-dashboard"></div>':'<h2 data-wpo-msg=menu.clients>Клиенты</h2><p data-user-name>Клиенты</p><input data-wpo-placeholder=password placeholder="Пароль" value="Пароль">')+'</main></div></div>';
      return send(200,'text/html',template.replace('</body>',body+'</body>'));
    }
    if(url.pathname==='/wpp-sub/example'){
      const template=await fs.readFile(path.join(root,'subpage.html'),'utf8');
      if(url.searchParams.get('format')==='manual'){
        const cid=url.searchParams.get('connection');
        return send(200,'application/json',JSON.stringify({id:cid,protocol:'mieru',link:'mierus://demo:example@vpn.example:12345?protocol=TCP',nativeLink:'mieru://demo-only'}));
      }
      const sub=origin+'/wpp-sub/example';
      const data={sId:'test',enabled:true,subTitle:'WPO · Finland',subUrl:sub,subLinksUrl:sub+'?format=links',subJsonUrl:sub+'?format=json',downloadByte:24*1024**3,uploadByte:6*1024**3,usedByte:30*1024**3,totalByte:100*1024**3,expire:Math.floor(Date.now()/1000)+30*86400,deviceSummary:{limit:0,registered:0,devices:[]},importProtocols:['vless','hysteria'],manualProfilesUrl:sub+'?format=manual',manualProfiles:[{id:'mieru-primary',protocol:'mieru',name:'Finland',deviceBound:false},{id:'awg20-primary',protocol:'awg20',name:'Finland',deviceBound:false},{id:'naive-primary',protocol:'naive',name:'Finland',deviceBound:false},{id:'mtproto-primary',protocol:'mtproto',name:'Finland',deviceBound:false}]};
      return send(200,'text/html',template.replace('</head>','<script>window.__SUB_PAGE_DATA__='+JSON.stringify(data)+'</script></head>'));
    }
    if(url.pathname==='/favicon.ico')return send(404,'text/plain','not found');
    unexpected.push(url.pathname);send(404,'text/plain','not found');
  }catch(e){res.writeHead(500);res.end(String(e));}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({headless:true});
try{
  const page=await browser.newPage({viewport:{width:1440,height:900},locale:'ru-RU',colorScheme:'dark'});
  const errors=[];
  page.on('pageerror',e=>errors.push(String(e)));
  await page.goto(origin+panel+'/login');
  await page.locator('.login-stars circle').first().waitFor({state:'attached'});
  assert.equal(await page.locator('.login-stars circle').count(),180);
  await page.locator('.login-card').waitFor();
  await page.waitForTimeout(600);
  await page.screenshot({path:path.join(screenshots,'01-login.png')});
  await page.locator('input[autocomplete=username]').fill('smoke');
  await page.locator('input[autocomplete=current-password]').fill('smoke-only-password');
  await page.locator('button[type=submit]').click();
  await page.waitForURL('**/dashboard',{timeout:15000});
  await page.locator('.ov-vitals .ov-tile').first().waitFor({timeout:30000});
  assert.equal(await page.locator('.ov-vitals .ov-tile').count(),4);
  assert.match(await page.locator('.ov-vitals .ov-tile').first().innerText(),/42[.,]0/);
  assert.equal(await page.locator('.sider-brand .brand-text').innerText(),'WPO');
  assert.ok(overviewRequests>=1);
  assert.equal(await page.locator('.wpo-version-pill').count(),2);
  assert.match(await page.locator('.wpo-version-pill').first().innerText(),/26\.7\.28/);
  assert.match(await page.locator('.ov-wpo-version').innerText(),/1\.0\.0/);
  assert.ok(!(await page.locator('.ov-wpo-version').innerText()).includes('#91'));
  assert.equal(await page.locator('.ov-bar-actions a[href$="/updates"]').count(),0);
  await page.screenshot({path:path.join(screenshots,'02-dashboard.png')});
  await page.goto(origin+panel+'/users');
  await page.locator('.sider-brand .brand-text').waitFor();
  assert.equal(await page.locator('h2').innerText(),'Клиенты');
  await page.goto(origin+'/wpp-sub/example');
  await page.locator('.sapphire-header h1').waitFor({timeout:30000});
  assert.equal(await page.locator('.sapphire-header h1').innerText(),'WPO · Finland');
  assert.equal(await page.locator('.sapphire-meter svg').count(),1);
  const picker=page.locator('.sapphire-app-picker');
  await picker.waitFor();
  assert.equal(await picker.locator('button').count(),7);
  assert.equal(await page.locator('.sapphire-manual-card').count(),0);
  assert.match(await page.locator('.sapphire-protocol-tags').innerText(),/VLESS Reality/);
  assert.match(await page.locator('.sapphire-protocol-tags').innerText(),/Hysteria2/);
  await page.setViewportSize({width:480,height:950});
  await page.screenshot({path:path.join(screenshots,'03-sapphire.png'),fullPage:true});
  await picker.getByRole('button',{name:'Shadowrocket',exact:true}).click();
  await page.locator('[data-protocol="mieru"]').waitFor();
  assert.equal(await page.locator('.sapphire-manual-card').count(),1);
  assert.equal(await page.locator('.sapphire-manual-downloads a').count(),1);
  assert.equal(await page.locator('.sapphire-format-segment').count(),0);
  await page.screenshot({path:path.join(screenshots,'04-mieru.png'),fullPage:true});
  await page.locator('[data-protocol="mieru"] button').filter({hasText:'QR'}).click();
  await page.locator('[data-protocol="mieru"] .sapphire-qr-frame svg').waitFor();
  await page.locator('.sapphire-app-guide').screenshot({path:path.join(screenshots,'05-mieru-qr.png')});
  await picker.getByRole('button',{name:'Mieru CLI',exact:true}).click();
  assert.equal(await page.locator('.sapphire-qr-frame').count(),0);
  await picker.getByRole('button',{name:'AmneziaWG',exact:true}).click();
  await page.locator('[data-protocol="awg20"]').waitFor();
  assert.equal(await page.locator('.sapphire-manual-card').count(),1);
  await picker.getByRole('button',{name:'INCY',exact:true}).click();
  assert.equal(await page.locator('.sapphire-manual-card').count(),0);
  assert.equal(await page.locator('.sapphire-format-segment').count(),1);
  // Real browser selection, cookie persistence, translations across every
  // supported locale. The native fixture checks only explicitly marked text;
  // the separate native-source audit remains a required publication gate.
  await page.setViewportSize({width:1440,height:900});
  await page.goto(origin+panel+'/login');
  await page.locator('.login-card').waitFor();
  await page.locator('.login-toolbar button').nth(1).click();
  await Promise.all([page.waitForNavigation(),page.getByText('English',{exact:true}).click()]);
  await page.waitForFunction(()=>document.documentElement.lang==='en-US');
  await page.locator('input[autocomplete=username]').waitFor();
  const en=JSON.parse(await fs.readFile('../internal/web/translation/en-US.json','utf8'));
  assert.equal(await page.locator('input[autocomplete=username]').getAttribute('placeholder'),en.username);
  await page.locator('input[autocomplete=username]').fill('smoke');
  await page.locator('input[autocomplete=current-password]').fill('smoke-only-password');
  await page.locator('button[type=submit]').click();
  await page.waitForURL('**/dashboard');
  await page.waitForFunction(()=>document.documentElement.lang==='en-US');
  const source=await fs.readFile('src/i18n/sapphireMessages.ts','utf8');
  const messages=JSON.parse(source.slice(source.indexOf('= {')+2,source.indexOf(';\nexport function')));
  assert.deepEqual(Object.keys(messages).sort(),['en-US','ru-RU']);
  for(const locale of Object.keys(messages)){
    await page.goto(origin+panel+'/users');
    const select=page.locator('.wpo-engine-language').first();
    await select.waitFor();
    assert.deepEqual(await select.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value)),['ru-RU','en-US']);
    if(await select.inputValue()!==locale){
      await Promise.all([page.waitForNavigation(),select.selectOption(locale)]);
    }
    await page.waitForFunction(lang=>document.documentElement.lang===lang,locale);
    const catalog=JSON.parse(await fs.readFile('../internal/web/translation/'+locale+'.json','utf8'));
    await page.waitForFunction(label=>document.querySelector('h2[data-wpo-msg]')?.textContent===label,catalog.menu.clients);
    assert.equal(await page.locator('[data-user-name]').textContent(),'Клиенты');
    assert.equal(await page.locator('input[data-wpo-placeholder]').inputValue(),'Пароль');
    assert.equal(await page.locator('input[data-wpo-placeholder]').getAttribute('placeholder'),catalog.password);
    await page.goto(origin+panel+'/dashboard');
    await page.locator('.wpo-version-pill').first().waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'),locale);
    await page.goto(origin+'/wpp-sub/example');
    await page.locator('.sapphire-app-guide h2').waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'),locale);
    assert.equal(await page.locator('.sapphire-app-guide h2').innerText(),messages[locale]['Installation guide']);
    await page.locator('.sapphire-app-picker').getByRole('button',{name:'Shadowrocket',exact:true}).click();
    assert.equal(await page.locator('.sapphire-protocol-kind').innerText(),messages[locale]['Personal key']);
    console.log('Language '+locale+': login persistence, shell and Sapphire browser checks OK');
  }
  assert.deepEqual(errors,[]);
  assert.deepEqual(unexpected,[]);
  console.log('Compiled WPO sidebar, dashboard and Sapphire browser smoke passed (simulated engine response).');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
