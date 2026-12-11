import {useEffect,useRef,useState} from 'react';
import {QRCode} from 'antd';
import {CopyOutlined,DownloadOutlined,QrcodeOutlined,LinkOutlined,CheckOutlined} from '@ant-design/icons';
import {ClipboardManager} from '@/utils';
type Profile=NonNullable<SubPageData['manualProfiles']>[number];
type Tr=(ru:string,en:string)=>string;
type Credential={id:string;protocol:string;link:string;nativeLink?:string};
const names:Record<string,string>={awg20:'AmneziaWG 2.0',awg31:'AmneziaWG 3.1',mieru:'Mieru',naive:'NaiveProxy',mtproto:'MTProto',web:'Telegram Web Proxy',vless:'VLESS Reality',hysteria:'Hysteria2'};
export const protocolName=(p:string)=>names[p]||p;
const clients:Record<string,{name:string;url:string;detail:string}[]>={
 awg20:[{name:'AmneziaWG',url:'https://amnezia.org/downloads',detail:'2.0+'}],
 awg31:[{name:'AmneziaWG',url:'https://github.com/amnezia-vpn/amnezia-client/releases',detail:'3.1 compatible'},{name:'WG Tunnel',url:'https://github.com/wgtunnel/android/releases',detail:'Android'}],
 mieru:[{name:'Shadowrocket',url:'https://apps.apple.com/app/shadowrocket/id932747118',detail:'iOS'},{name:'Mieru CLI',url:'https://github.com/enfein/mieru/releases',detail:'Windows / macOS / Linux'}],
 naive:[{name:'NaiveProxy',url:'https://github.com/klzgrad/naiveproxy/releases',detail:'CLI'}],
 mtproto:[{name:'Telegram',url:'https://telegram.org/apps',detail:''}],
 web:[{name:'Telegram',url:'https://telegram.org/apps',detail:''}],
};
export default function ManualProtocolCard({profile,endpoint,tr,active}:{profile:Profile;endpoint:string;tr:Tr;active:boolean}){
 const [credential,setCredential]=useState<Credential|null>(null);
 const [mode,setMode]=useState<'standard'|'native'>('standard');
 const [qr,setQR]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState(false);
 const [copied,setCopied]=useState(false);
 const request=useRef<AbortController|null>(null);
 useEffect(()=>()=>request.current?.abort(),[]);
 useEffect(()=>{setCredential(null);setQR(false);setMode('standard');setCopied(false);setBusy(false);setError(false);request.current?.abort()},[profile.id,profile.deviceBound,active,endpoint]);
 const awg=profile.protocol==='awg20'||profile.protocol==='awg31';
 const telegram=profile.protocol==='mtproto'||profile.protocol==='web';
 const available=active&&!profile.deviceBound&&!!endpoint;
 const link=available?(mode==='native'?credential?.nativeLink:credential?.link)||'':'';
 const load=async(action:'copy'|'qr'|'file'|'open')=>{
   if(!available||busy)return;
   setBusy(true);setError(false);setCopied(false);
   const controller=new AbortController();request.current?.abort();request.current=controller;
   try{
    const url=new URL(endpoint,location.href);
    if(url.origin!==location.origin||url.pathname!==location.pathname)throw Error('origin');
    url.searchParams.set('connection',profile.id);
    const response=await fetch(url,{headers:{Accept:'application/json'},cache:'no-store',credentials:'same-origin',referrerPolicy:'no-referrer',signal:controller.signal});
    if(!response.ok||!response.headers.get('content-type')?.includes('application/json'))throw Error('request');
    const data:Credential=await response.json();
    if(data.id!==profile.id||data.protocol!==profile.protocol||typeof data.link!=='string'||!data.link)throw Error('config');
    if(controller.signal.aborted)return;
    const value=mode==='native'?(data.nativeLink||''):data.link;
    if(!value)throw Error('format');
    setCredential(data);
    if(action==='copy'){setQR(false);setCopied(await ClipboardManager.copyText(value))}
    if(action==='qr')setQR(v=>!v);
    if(action==='file'){
      const object=URL.createObjectURL(new Blob([value],{type:'text/plain;charset=utf-8'}));
      const a=document.createElement('a');a.href=object;a.download='wpo-'+profile.id+'.conf';a.click();URL.revokeObjectURL(object);
    }
    if(action==='open'){
      const target=new URL(value);
      if(target.protocol!=='https:'||target.hostname!=='t.me')throw Error('telegram');
      location.assign(target.href);
    }
   }catch{if(!controller.signal.aborted)setError(true)}
   finally{if(!controller.signal.aborted)setBusy(false)}
 };
 const appList=clients[profile.protocol]||[];
 return <article className="sapphire-manual-card" data-protocol={profile.protocol}>
  <header><span className="sapphire-protocol-dot"/><strong>{protocolName(profile.protocol)}</strong><span className="sapphire-protocol-kind">{tr('Личный ключ','Personal key')}</span></header>
  {profile.name&&profile.name!==protocolName(profile.protocol)&&<p className="sapphire-profile-name" dir="auto">{profile.name}</p>}
  <p>{tr('Подходящие приложения','Compatible applications')}</p>
  <div className="sapphire-downloads sapphire-manual-downloads">{appList.map(app=><a key={app.name} href={app.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer"><DownloadOutlined/> {app.name}{app.detail&&<small> · {app.detail}</small>}</a>)}</div>
  {profile.protocol==='mieru'&&<div className="sapphire-segment sapphire-manual-formats"><button type="button" className={mode==='standard'?'is-selected':''} onClick={()=>{setMode('standard');setQR(false)}}>Shadowrocket</button><button type="button" className={mode==='native'?'is-selected':''} onClick={()=>{setMode('native');setQR(false)}}>Mieru CLI</button></div>}
  {available?<><div className="sapphire-manual-actions">
    <button type="button" disabled={busy} onClick={()=>void load('copy')}>{copied?<CheckOutlined/>:<CopyOutlined/>} {copied?tr('Скопировано','Copied'):tr(awg?'Копировать конфиг':'Копировать ключ',awg?'Copy config':'Copy key')}</button>
    <button type="button" disabled={busy} aria-expanded={qr} onClick={()=>qr?setQR(false):void load('qr')}><QrcodeOutlined/> QR</button>
    {awg&&<button type="button" disabled={busy} onClick={()=>void load('file')}><DownloadOutlined/> .conf</button>}
    {telegram&&<button type="button" disabled={busy} onClick={()=>void load('open')}><LinkOutlined/> Telegram</button>}
   </div>
   {profile.protocol==='naive'&&<p>{tr('Используйте ключ в настройках совместимого клиента.','Use the key in your compatible client configuration.')}</p>}
   {error&&<p role="alert">{tr('Ключ недоступен. Обновите страницу или обратитесь к администратору.','Key unavailable. Refresh or contact your administrator.')}</p>}
   {qr&&link&&<div className="sapphire-qr"><div className="sapphire-qr-frame"><QRCode value={link} size={192} marginSize={4} bordered={false} color="#101a30" bgColor="#ffffff" type="svg"/></div><p>{tr('QR персонального ключа','Personal key QR code')}</p></div>}
  </>:<p>{tr('Получите персональный ключ у администратора.','Request your personal key from the administrator.')}</p>}
 </article>
}
