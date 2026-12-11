import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { QRCode } from 'antd';
import { useTranslation } from 'react-i18next';
import {
  AppleOutlined, AndroidOutlined, DesktopOutlined, LaptopOutlined, MobileOutlined,
  DownloadOutlined, LinkOutlined, CheckOutlined, CopyOutlined, QrcodeOutlined,
  CustomerServiceOutlined, ClockCircleOutlined,
} from '@ant-design/icons';
import { ClipboardManager, LanguageManager } from '@/utils';
import { subscriptionImportURL } from '@/lib/subscription-import';
import {
  daysUntil, resolveSubStatus, sapphireGauge, sapphireDownloads, sapphireImport,
  sapphirePlatform, sapphirePlatforms,
} from './subPageModel';
import type { SapphireApp, SapphirePlatform, SubStatus } from './subPageModel';
import ManualProtocolCard,{protocolName,protocolClients} from './ManualProtocolCard';
import './SubPage.css';

const initial = window.__SUB_PAGE_DATA__ || {};
const statusKeys: Record<SubStatus, string> = {
  active: 'subscription.active', unlimited: 'subscription.active',
  disabled: 'subscription.inactive', expired: 'subscription.expired', depleted: 'subscription.depleted',
};
const platformIcons = {
  Windows: DesktopOutlined, Android: AndroidOutlined, iOS: AppleOutlined, macOS: LaptopOutlined,
  'Apple TV': DesktopOutlined, 'Android TV': DesktopOutlined,
};

function formatBytes(bytes: number, lang: string) {
  const size = Math.max(0, Number.isFinite(bytes) ? bytes : 0);
  const unit = Math.min(4, Math.floor(Math.log(Math.max(1, size)) / Math.log(1024)));
  return new Intl.NumberFormat(lang, { maximumFractionDigits: unit === 0 ? 0 : 1 }).format(size / 1024 ** unit)
    + ' ' + ['B', 'KB', 'MB', 'GB', 'TB'][unit];
}

function compactTransfer(download: number, upload: number, lang: string) {
  const down = formatBytes(download, lang);
  const up = formatBytes(upload, lang);
  const unit = up.slice(up.lastIndexOf(' ') + 1);
  return down.endsWith(' ' + unit)
    ? down.slice(0, -(unit.length + 1)) + ' / ' + up
    : down + ' / ' + up;
}

function Stat({ label, value, color }: { label: string; value: string; color: string }) {
  return <div className="sapphire-stat" style={{ '--stat-stripe': color } as CSSProperties}>
    <span>{label}</span><strong dir="auto">{value}</strong>
  </div>;
}

function Gauge({ used, quota, label, lang }: { used: number; quota: number; label: string; lang: string }) {
  const { percent, scale, limited } = sapphireGauge(used, quota);
  const p = (r: number, n: number) => [160 + r * Math.cos(Math.PI + Math.PI * n), 142 + r * Math.sin(Math.PI + Math.PI * n)];
  const amount = formatBytes(used, lang);
  const arc = 'M30 142 A130 130 0 0 1 290 142';
  return <div className="sapphire-meter">
    <svg viewBox="0 0 320 158" role="img" aria-label={label + ': ' + amount}>
      <title>{label + ': ' + amount + (limited ? ' / ' : ' · ') + formatBytes(scale, lang)}</title>
      <defs>
        <linearGradient id="sapphire-arc" gradientUnits="userSpaceOnUse" x1="30" y1="0" x2="290" y2="0">
          <stop stopColor="#527eff"/><stop offset=".44" stopColor="#898bff"/><stop offset="1" stopColor="#8cf2f5"/>
        </linearGradient>
        <filter id="sapphire-glow" x="-30%" y="-70%" width="160%" height="240%"><feGaussianBlur stdDeviation="3"/></filter>
      </defs>
      <path d={arc} stroke="#304462" strokeWidth="16" strokeLinecap="round" fill="none"/>
      <path className="sapphire-progress" d={arc} pathLength="100" stroke="url(#sapphire-arc)" strokeWidth="19" strokeDasharray={percent + ' 100'} strokeLinecap="round" fill="none" filter="url(#sapphire-glow)" opacity={percent > 0 ? .55 : 0}/>
      <path className="sapphire-progress" d={arc} pathLength="100" stroke="url(#sapphire-arc)" strokeWidth="15" strokeDasharray={percent + ' 100'} strokeLinecap="round" fill="none" opacity={percent > 0 ? 1 : 0}/>
      {Array.from({ length: 33 }, (_, i) => {
        const a = p(i % 4 === 0 ? 90 : 96, i / 32), b = p(103, i / 32);
        return <line key={i} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke={i / 32 <= percent / 100 ? '#a1c6f0' : '#415b7e'} strokeWidth={i % 4 === 0 ? 2 : 1.2} strokeLinecap="round"/>;
      })}
      <text x="160" y="119" fontSize={amount.length > 10 ? 23 : 30} fontWeight="750" textAnchor="middle" fill="#ffffff">{amount}</text>
      <text x="160" y="140" fontSize="11" fontWeight="600" letterSpacing=".5" textAnchor="middle" fill="#a2b9dc">{label.toUpperCase()}</text>
    </svg>
  </div>;
}

function relativeActivity(ms: number, now: number, lang: string) {
  if (!Number.isFinite(ms) || ms <= 0) return '—';
  const elapsed = Math.max(0, Math.floor((now - ms) / 1000));
  const relative = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' });
  if (elapsed < 60) return relative.format(-elapsed, 'second');
  if (elapsed < 3600) return relative.format(-Math.floor(elapsed / 60), 'minute');
  if (elapsed < 86400) return relative.format(-Math.floor(elapsed / 3600), 'hour');
  return relative.format(-Math.floor(elapsed / 86400), 'day');
}

export default function SubPage() {
  const { t } = useTranslation();
  const [lang, setLang] = useState(() => LanguageManager.getLanguage('subscription'));
  const [data, setData] = useState<SubPageData>(initial);
  const [now, setNow] = useState(Date.now);
  const [app, setApp] = useState<string>('Happ');
  const [profileId,setProfileId]=useState('');
  const [platform, setPlatform] = useState<SapphirePlatform>(() => sapphirePlatform(navigator.userAgent));
  const [qr, setQr] = useState(false);
  const [format,setFormat]=useState<'auto'|'links'|'json'>('auto');
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'error'>('idle');
  const [expanded, setExpanded] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const ru = lang.toLowerCase().startsWith('ru');
  const tr = (r: string, en: string) => ru ? r : en;

  // Read only the existing subscription info endpoint; no new public device API.
  // Refresh while the page is visible, without re-registering devices.
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    const refresh = async () => {
      if (document.hidden || pending || !initial.sId) return;
      pending = true;
      try {
        const url = new URL(window.location.href);
        url.search = '?format=info';
        url.hash = '';
        const response = await fetch(url, { signal: controller.signal, cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'application/json' }, referrerPolicy: 'no-referrer' });
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return;
        const next: SubPageData = await response.json();
        if (next.sId !== initial.sId || typeof next.enabled !== 'boolean') return;
        setData(old => ({ ...old, ...next, ...(next.manualProfiles ? {manualProfiles:next.manualProfiles,manualProfilesUrl:next.manualProfilesUrl,subLinksUrl:next.subLinksUrl,subJsonUrl:next.subJsonUrl} : {}), deviceSummary: next.enabled ? (next.deviceSummary ?? old.deviceSummary) : undefined }));
      } catch {
        // Keep the last confirmed snapshot on transient errors.
      } finally { pending = false; }
    };
    const interval = setInterval(() => { setNow(Date.now()); void refresh(); }, 30_000);
    const visible = () => { if (!document.hidden) { setNow(Date.now()); void refresh(); } };
    document.addEventListener('visibilitychange', visible);
    return () => { controller.abort(); clearInterval(interval); document.removeEventListener('visibilitychange', visible); if (timer.current) clearTimeout(timer.current); };
  }, []);

  const requestedUrl=format==='json' ? data.subJsonUrl : format==='links' ? data.subLinksUrl : data.subUrl;
  const url = subscriptionImportURL(requestedUrl || data.subUrl || '');
  const manualProfiles=data.manualProfiles||[];
  const apps=Array.from(new Set([...(url?['Happ','INCY']:[]),...manualProfiles.flatMap(p=>(protocolClients[p.protocol]||[]).map(c=>c.name))]));
  const selectedApp=apps.includes(app)?app:apps[0]||'';
  const mainApp=selectedApp==='Happ'||selectedApp==='INCY';
  const selectedProfiles=manualProfiles.filter(p=>(protocolClients[p.protocol]||[]).some(c=>c.name===selectedApp));
  const selectedProfile=selectedProfiles.find(p=>p.id===profileId)||selectedProfiles[0];
  const importUrl = mainApp?sapphireImport(selectedApp as SapphireApp, url):'';
  const title = data.subTitle || 'VPN';
  const download = Number(data.downloadByte || 0);
  const upload = Number(data.uploadByte || 0);
  const used = Math.max(0, Number(data.usedByte || 0) || download + upload || 0);
  const quota = Math.max(0, Number(data.totalByte || 0) || 0);
  const expiry = Number(data.expire || 0) * 1000;
  const days = daysUntil(expiry, now);
  const status = resolveSubStatus({ enabled: !!data.enabled, usedByte: used, totalByte: quota, expireMs: expiry }, now);
  const healthy = status === 'active' || status === 'unlimited';
  const summary = data.deviceSummary;
  const devices = Array.isArray(summary?.devices) ? summary.devices : [];
  const copy = async () => {
    if (!url) return;
    let ok = false;
    try { ok = await ClipboardManager.copyText(url); } catch { /* show error */ }
    setCopyState(ok ? 'copied' : 'error');
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopyState('idle'), 3000);
  };
  const importSubscription = () => {
    if (importUrl) window.location.href = importUrl;
  };
  const tv = platform === 'Apple TV' || platform === 'Android TV';
  return <main className="sapphire-page" dir={['fa-IR', 'ar-EG'].includes(lang) ? 'rtl' : 'ltr'}>
    <div className="sapphire-shell">
      <header className="sapphire-header">
        <h1 dir="auto">{title}</h1>
        <span className={'sapphire-status ' + (healthy ? '' : 'sapphire-danger')}>{t(statusKeys[status])}</span>
      </header>
      {data.announce && <div className="sapphire-panel sapphire-announcement">{data.announce}</div>}
      <section className="sapphire-panel sapphire-traffic">
        <Gauge used={used} quota={quota} lang={lang} label={tr('Общий трафик', 'Total traffic')}/>
        <div className="sapphire-stats sapphire-traffic-stats">
          <Stat label={tr('Осталось трафика', 'Traffic remaining')} value={quota > 0 ? formatBytes(Math.max(0, quota - used), lang) : tr('∞ Безлимит', '∞ Unlimited')} color="#72c6ff"/>
          <Stat label={t('subscription.daysLeft')} value={days === null ? '∞' : new Intl.NumberFormat(lang).format(days)} color="#6692ff"/>
          <Stat label={t('subscription.expiry')} value={expiry > 0 ? new Intl.DateTimeFormat(data.datepicker === 'jalalian' ? 'fa-IR' : lang, { year: 'numeric', month: '2-digit', day: '2-digit' }).format(expiry) : t('subscription.noExpiry')} color="#aa8dff"/>
          <Stat label={tr('Загрузка / Отдача', 'Download / Upload')} value={compactTransfer(download, upload, lang)} color="#71deed"/>
        </div>
        {url && mainApp && <>
          {(data.subLinksUrl || data.subJsonUrl) && <div className="sapphire-segment sapphire-format-segment" role="group" aria-label={tr('Формат подписки','Subscription format')}>
            <button type="button" className={format==='auto'?'is-selected':''} aria-pressed={format==='auto'} onClick={()=>{setFormat('auto');setCopyState('idle')}}>{tr('Авто','Auto')}</button>
            {data.subLinksUrl && <button type="button" className={format==='links'?'is-selected':''} aria-pressed={format==='links'} onClick={()=>{setFormat('links');setCopyState('idle')}}>{tr('Обычная','Standard')}</button>}
            {data.subJsonUrl && <button type="button" className={format==='json'?'is-selected':''} aria-pressed={format==='json'} onClick={()=>{setFormat('json');setCopyState('idle')}}>JSON</button>}
          </div>}
          <div className="sapphire-actions">
            <button type="button" className={copyState === 'copied' ? 'is-selected' : ''} onClick={() => void copy()}>
              <span className="sapphire-action-icon">{copyState === 'copied' ? <CheckOutlined/> : <CopyOutlined/>}</span>
              <span role="status">{copyState === 'copied' ? tr('Ссылка скопирована', 'Link copied') : copyState === 'error' ? tr('Ошибка копирования', 'Copy failed') : tr('Копировать ссылку', 'Copy link')}</span>
            </button>
            <button type="button" className={qr ? 'is-selected' : ''} aria-expanded={qr} aria-controls="sapphire-qr-panel" onClick={() => setQr(!qr)}>
              <span className="sapphire-action-icon"><QrcodeOutlined/></span><span>{qr ? tr('Скрыть QR-код', 'Hide QR code') : tr('QR-код', 'QR code')}</span>
            </button>
          </div>
          <div className={'sapphire-reveal ' + (qr ? 'is-open' : '')} id="sapphire-qr-panel" aria-hidden={!qr}>
            <div className="sapphire-reveal-inner">
              {qr && <div className="sapphire-qr">
                <h3>{tr('QR-код подписки', 'Subscription QR code')}</h3>
                <p>{tr('Отсканируйте код в Happ или INCY', 'Scan the code in Happ or INCY')}</p>
                <div className="sapphire-qr-frame"><QRCode value={url} size={192} marginSize={4} bordered={false} color="#101a30" bgColor="#ffffff" type="svg"/></div>
                <strong dir="auto">{title}</strong>
                <p>{tr('Персональная ссылка для подключения', 'Your personal connection link')}</p>
                <button type="button" onClick={() => setQr(false)}>{tr('Свернуть', 'Collapse')} ⌃</button>
              </div>}
            </div>
          </div>
        </>}
      </section>
      {apps.length>0&&<section className="sapphire-panel sapphire-app-guide" aria-label={t('subscription.tabApps')}>
        <h2>{tr('Инструкция по установке','Installation guide')}</h2>
        <div className="sapphire-app-picker" role="group" aria-label={tr('Выбор приложения','Choose an app')}>
          {apps.map(a=><button key={a} type="button" aria-pressed={a===selectedApp} className={a===selectedApp?'is-selected':''} onClick={()=>{setApp(a);setProfileId('');setQr(false);setCopyState('idle')}}>{a}</button>)}
        </div>
        {mainApp?<div className="sapphire-app-content">
          {data.importProtocols?.length ? <div className="sapphire-protocol-tags">{data.importProtocols.map(p=><span key={p}>{protocolName(p)}</span>)}</div> : null}
        <div className="sapphire-platforms">
          {sapphirePlatforms.map(p => { const Icon = platformIcons[p]; return <button type="button" key={p} aria-pressed={p === platform} className={p === platform ? 'is-selected' : ''} onClick={() => setPlatform(p)}><Icon aria-hidden/>{p}</button>; })}
        </div>
        <div className="sapphire-step"><div className="sapphire-glyph"><DownloadOutlined/></div><div>
          <strong>{tr('Установка приложения', 'Install the app')}</strong>
          <p>{tr('Скачайте и установите', 'Download and install')} {selectedApp} {tr('для', 'for')} {platform}.</p>
          <div className="sapphire-downloads">{sapphireDownloads[selectedApp as SapphireApp][platform].map(d => <a key={d.url} href={d.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">↗ {d.label}</a>)}</div>
        </div></div>
        <div className="sapphire-step"><div className="sapphire-glyph"><LinkOutlined/></div><div>
          <strong>{tr('Добавление подписки', 'Add subscription')}</strong>
          <p>{tv ? tr('Используйте QR-код или перенос подписки из приложения на телефоне.', 'Use the QR code or transfer the subscription from the mobile app.') : tr('Нажмите кнопку, чтобы открыть подписку в', 'Open your subscription in') + ' ' + selectedApp + '.'}</p>
          <button type="button" className="is-selected" disabled={!importUrl} onClick={tv ? () => {setQr(true); document.getElementById('sapphire-qr-panel')?.scrollIntoView({ block: 'center', behavior: 'smooth' });} : importSubscription}>＋ {tv ? tr('Показать QR-код', 'Show QR code') : tr('Добавить подписку', 'Add subscription')}</button>
        </div></div>
        <div className="sapphire-step"><div className="sapphire-glyph"><CheckOutlined/></div><div>
          <strong>{tr('Подключение и использование', 'Connect and use')}</strong>
          <p>{tr('Выберите сервер и включите VPN.', 'Choose a server and turn on the VPN.')}</p>
        </div></div>
        </div>:selectedProfile?<div className="sapphire-app-content">
          {selectedProfiles.length>1&&<label className="sapphire-connection-select">{tr('Подключение','Connection')}<select value={selectedProfile.id} onChange={e=>setProfileId(e.target.value)}>{selectedProfiles.map(p=><option key={p.id} value={p.id}>{protocolName(p.protocol)}{p.name?' · '+p.name:''}</option>)}</select></label>}
          <ManualProtocolCard key={selectedApp+':'+selectedProfile.id} app={selectedApp} profile={selectedProfile} endpoint={data.manualProfilesUrl||''} tr={tr} active={healthy}/>
        </div>:null}
      </section>}
      <section className="sapphire-panel">
        <h2>{tr('Подключённые устройства', 'Registered devices')}</h2>
        {summary ? <>
          <div className="sapphire-stats">
            <Stat label={tr('Подключено', 'Registered')} value={String(summary.registered)} color="#72c6ff"/>
            <Stat label={tr('Лимит устройств', 'Device limit')} value={summary.limit > 0 ? String(summary.limit) : '∞'} color="#aa8dff"/>
          </div>
          {devices.slice(0, expanded ? devices.length : 3).map((device, i) => <div className="sapphire-step sapphire-device" key={i}>
            <div className="sapphire-glyph">{/mac|windows|linux/i.test(device.os || '') ? <LaptopOutlined/> : <MobileOutlined/>}</div>
            <div>
              <strong dir="auto">{device.model || tr('Устройство', 'Device')}</strong>
              <p>{[device.os, device.app, device.appVersion].filter(Boolean).join(' · ') || '—'}</p>
              <small>{tr('Последняя активность', 'Last subscription request')}: {relativeActivity(device.lastSeen, now, lang)}</small>
            </div>
          </div>)}
          {!devices.length && <p className="sapphire-empty">{tr('Нет зарегистрированных устройств.', 'No registered devices yet.')}</p>}
          {devices.length > 3 && <button className="sapphire-expand" type="button" onClick={() => setExpanded(!expanded)}>{expanded ? tr('Свернуть список', 'Collapse list') + ' ⌃' : tr('Все устройства', 'All devices') + ' (' + devices.length + ') ﹀'}</button>}
        </> : <p className="sapphire-empty">{tr('Данные об устройствах недоступны.', 'Device details are unavailable.')}</p>}
      </section>
      {data.manualConfigsUrl && !data.manualProfiles?.length && <section className="sapphire-panel"><a href={data.manualConfigsUrl}>{tr('Отдельные конфигурации протоколов', 'Individual protocol configurations')}</a></section>}
      <footer className="sapphire-footer">
        {Number(data.subUpdates) > 0 && <span><ClockCircleOutlined/> {t('subscription.updateInterval', { hours: data.subUpdates })}</span>}
        {data.subSupportUrl && /^https?:\/\//i.test(data.subSupportUrl) && <a href={data.subSupportUrl} target="_blank" rel="noopener noreferrer"><CustomerServiceOutlined/> {t('subscription.support')}</a>}
        <select aria-label={t('pages.settings.language')} value={lang} onChange={e => { setLang(e.target.value); LanguageManager.setLanguage(e.target.value, 'subscription'); }}>
          {LanguageManager.supportedLanguages.map(l => <option value={l.value} key={l.value}>{l.name}</option>)}
        </select>
      </footer>
    </div>
  </main>;
}
