import { useState } from 'react';
import { Alert, Button, Card, Input, Modal, Select, Space, Switch, Typography, message } from 'antd';
import { CopyOutlined, DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import type { AllSetting } from '@/models/setting';
import { listWpoProfiles, builtInWpoProfiles, type WpoProfile } from './wpoProfiles';
import { loadHappRouting, buildHappRoutingDeeplink, parseHappRoutingJson } from './happRoutingEditor';
import HappRoutingEditorModal from './HappRoutingEditorModal';
import { buildHappPresetDeeplink } from './happPresets';
type Props={allSetting:AllSetting;updateSetting:(patch:Partial<AllSetting>)=>void};
const icon=(p:WpoProfile)=>p.id==='ru-fin'?'🇷🇺 ':p.warp?'☁️ ':'⚙️ ';
const ads='geosite:category-ads-all';
function nativeRules(raw:string):boolean {
 try {const r=JSON.parse(raw);return !!r&&typeof r==='object'&&!Array.isArray(r)&&(Array.isArray(r.rules)||Array.isArray(r.routing?.rules));} catch{return false}
}
function safeRules(p:WpoProfile):string {
 if(nativeRules(p.rules))return p.rules;
 const r=JSON.parse(p.rules) as Record<string,unknown>;
 if(p.warp){r.ProxySites=[...(Array.isArray(r.ProxySites)?r.ProxySites:[]),...(Array.isArray(r.DirectSites)?r.DirectSites:[])];r.ProxyIp=[...(Array.isArray(r.ProxyIp)?r.ProxyIp:[]),...(Array.isArray(r.DirectIp)?r.DirectIp:[])];r.DirectSites=[];r.DirectIp=[];r.GlobalProxy='true';r.RouteOrder='block-proxy-direct';r.DomainStrategy='AsIs';r.RemoteDNSDomain='https://1.1.1.1/dns-query';r.RemoteDNSIP='1.1.1.1';delete r.DnsHosts;delete r.DomesticDNSDomain;delete r.DomesticDNSIP;}
 return JSON.stringify(r);
}
function profileLink(p:WpoProfile):string {
 const r=parseHappRoutingJson(safeRules(p));
 return r?buildHappRoutingDeeplink(r):'';
}
export function WpoProfileSelector({allSetting,updateSetting,format}:Props&{format:'happ'|'json'}) {
 // Protected profiles must be attached to a specific host and checked against its node.
 const profiles=listWpoProfiles(allSetting.subWpoProfiles).filter(p=>!p.warp&&!nativeRules(p.rules));
 const raw=format==='happ'?allSetting.subRoutingRules:allSetting.subJsonRoutingRules;
 const active=profiles.find(p=>{try{return profileLink(p)===raw||safeRules(p)===raw}catch{return false}});
 const value=raw?active?.id??'legacy':'';
 return <Select style={{width:'100%'}} value={value} options={[{value:'',label:'Не выбрана'},...profiles.map(p=>({value:p.id,label:icon(p)+p.name})),...(value==='legacy'?[{value:'legacy',label:'Сохранённые правила',disabled:true}]:[])]} onChange={id=>{
  const p=profiles.find(p=>p.id===id);const rules=p?profileLink(p):'';
  if(format==='happ')updateSetting({subRoutingRules:rules,subEnableRouting:!!rules});
  else updateSetting({subJsonRoutingRules:rules,subJsonRules:'',subJsonDns:''});
 }}/>;
}
export default function WpoConfigurations({allSetting,updateSetting}:Props){
 const profiles=listWpoProfiles(allSetting.subWpoProfiles);
 const [draft,setDraft]=useState<WpoProfile|null>(null);
 const [builder,setBuilder]=useState(false);
 const [api,ctx]=message.useMessage();
 const persist=(all:WpoProfile[])=>{
  const patch:Partial<AllSetting>={subWpoProfiles:JSON.stringify(all)};
  for(const [key,raw] of [['subRoutingRules',allSetting.subRoutingRules],['subJsonRoutingRules',allSetting.subJsonRoutingRules]] as const){
   const before=profiles.find(p=>{try{return !p.warp&&!nativeRules(p.rules)&&(profileLink(p)===raw||safeRules(p)===raw)}catch{return false}});
   if(!before)continue;
   const after=all.find(p=>p.id===before.id&&!p.warp&&!nativeRules(p.rules));
   patch[key]=after?profileLink(after):'';
   if(key==='subRoutingRules'&&!after)patch.subEnableRouting=false;
  }
  updateSetting(patch);
 };
 const update=(patch:Partial<WpoProfile>)=>setDraft(d=>d?{...d,...patch}:d);
 const start=(p?:WpoProfile,copy=false)=>{
   if(p){setDraft(copy?{...p,id:'custom-'+crypto.randomUUID(),name:p.name+' — копия'}:{...p,rules:JSON.stringify(JSON.parse(p.rules),null,2)});return}
   const r=loadHappRouting('');setDraft({id:'custom-'+crypto.randomUUID(),name:'',warp:false,rules:JSON.stringify(r.success?r.profile:{},null,2)});
 };
 const validate=()=>{if(!draft?.name.trim()||!parseHappRoutingJson(draft.rules)){api.error('Укажите название и корректный JSON правил');return false;}return true};
 const save=()=>{if(!draft||!validate())return;const p={...draft,name:draft.name.trim(),rules:safeRules(draft)};persist(profiles.some(x=>x.id===p.id)?profiles.map(x=>x.id===p.id?p:x):[...profiles,p]);setDraft(null);api.success('Конфигурация изменена. Сохраните настройки панели.');};
 const blockSites=(()=>{try{const r=JSON.parse(draft?.rules||'{}');return Array.isArray(r.BlockSites)?r.BlockSites:[]}catch{return []}})();
 return <Space orientation="vertical" size="middle" style={{width:'100%'}}>
 {ctx}
 <Space style={{width:'100%',justifyContent:'space-between'}}><Typography.Text strong>Конфигурации JSON</Typography.Text><Button type="primary" icon={<PlusOutlined/>} onClick={()=>start()}>Добавить</Button></Space>
 <Card size="small">
 {profiles.map((p,i)=><div key={p.id} style={{display:'flex',alignItems:'center',justifyContent:'space-between',gap:12,padding:'10px 0',borderTop:i?'1px solid rgba(128,128,128,.18)':undefined}}>
 <div><Typography.Text strong>{icon(p)}{p.name}</Typography.Text><br/><Typography.Text type="secondary">{p.warp?'Требует WARP на ноде':p.id==='ru-fin'?'Российские ресурсы напрямую':'Правила маршрутизации'}</Typography.Text></div>
 <Space><Button type="text" aria-label="Изменить" icon={<EditOutlined/>} onClick={()=>start(p)}/><Button type="text" aria-label="Копировать" icon={<CopyOutlined/>} onClick={()=>start(p,true)}/>{!builtInWpoProfiles.some(b=>b.id===p.id)&&<Button type="text" danger aria-label="Удалить" icon={<DeleteOutlined/>} onClick={()=>Modal.confirm({title:'Удалить конфигурацию?',content:'Используемые хостами конфигурации нельзя удалить.',onOk:()=>persist(profiles.filter(x=>x.id!==p.id))})}/>}</Space>
 </div>)}
 </Card>
 <Typography.Text type="secondary">Сохраните настройки панели после редактирования. Назначайте WARP-профили в хостах.</Typography.Text>
 <Button onClick={()=>{const r=loadHappRouting(allSetting.subRoutingRules||allSetting.subJsonRoutingRules);if(!r.success){api.error('Сохранённые правила не являются локальным JSON');return;}setDraft({id:'custom-'+crypto.randomUUID(),name:String(r.profile.Name||'Сохранённые правила'),warp:false,rules:JSON.stringify(r.profile,null,2)})}}>Импорт сохранённых правил</Button>
 <Space wrap>{[['iran-bypass','Iran Bypass'],['china-direct','China Direct'],['global','Global Proxy'],['lan-bypass','LAN Bypass']].map(([id,name])=><Button key={id} size="small" onClick={()=>{const r=loadHappRouting(buildHappPresetDeeplink(id));if(r.success)setDraft({id:'custom-'+crypto.randomUUID(),name,warp:false,rules:JSON.stringify(r.profile,null,2)})}}>{name}</Button>)}</Space>
 <Modal open={!!draft&&!builder} title={draft&&profiles.some(p=>p.id===draft.id)?'Изменить конфигурацию':'Добавить конфигурацию'} onCancel={()=>setDraft(null)} onOk={save} okText="Сохранить" cancelText="Отмена" destroyOnHidden>
 {draft&&<Space orientation="vertical" style={{width:'100%'}}>
 <Typography.Text>Название</Typography.Text><Input value={draft.name} onChange={e=>update({name:e.target.value})}/>
 {draft.warp&&<Alert type="info" title="WARP: прямые правила будут переведены в proxy."/>}
 <Input.TextArea rows={12} value={draft.rules} onChange={e=>update({rules:e.target.value})}/>
 {nativeRules(draft.rules)&&<Alert type="info" title="Xray JSON: импортируются только совместимые правила маршрутизации. Серверные ключи, исходящие и DNS не импортируются. Назначьте профиль в хосте."/>}
 <Space wrap><Button onClick={()=>{if(validate())api.success('Синтаксис JSON корректен')}}>Проверить JSON</Button><Button disabled={nativeRules(draft.rules)} onClick={()=>setBuilder(true)}>Конструктор правил</Button><Switch disabled={nativeRules(draft.rules)} checked={blockSites.includes(ads)} onChange={v=>{try{const r=JSON.parse(draft.rules);r.BlockSites=v?[...new Set([...blockSites,ads])]:blockSites.filter((x:unknown)=>x!==ads);update({rules:JSON.stringify(r,null,2)})}catch{api.error('Исправьте JSON')}}}/> AdBlock</Space>
 </Space>}
 </Modal>
 {builder&&draft&&<HappRoutingEditorModal input={draft.rules} onCancel={()=>setBuilder(false)} onGenerate={link=>{const r=loadHappRouting(link);if(r.success)update({rules:JSON.stringify(r.profile,null,2)});setBuilder(false)}}/>}
 </Space>;
}
