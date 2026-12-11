import { useEffect,useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button,Card,Result,Spin } from 'antd';
import { SwapOutlined } from '@ant-design/icons';
import { SizeFormatter } from '@/utils';
import { useMediaQuery } from '@/hooks/useMediaQuery';
import { useTheme } from '@/hooks/useTheme';
import VitalTile from '@/pages/index/VitalTile';
import ThroughputCard from '@/pages/index/ThroughputCard';
import ConnectionsCard from '@/pages/index/ConnectionsCard';
import SystemStrip from '@/pages/index/SystemStrip';
import { mean,peak,type OverviewHistory } from '@/pages/index/useOverviewHistory';
import { panelPath,statusFromEngine,type EngineSample } from './engine';
import '@/pages/index/IndexPage.css';

type Feed={latest:EngineSample;history:EngineSample[];panel_version?:string;xray_version?:string};
const initialHistory:OverviewHistory={series:{cpu:[],mem:[],swap:[],diskUsage:[],netUp:[],netDown:[],tcpCount:[],udpCount:[]},labels:[]};
export default function EngineDashboard(){
  const {t}=useTranslation();
  const {isMobile}=useMediaQuery();
  const {isDark,isUltra}=useTheme();
  const [feed,setFeed]=useState<Feed|null>(null);
  const [error,setError]=useState('');
  const [history,setHistory]=useState(initialHistory);
  const [socketLabels,setSocketLabels]=useState<string[]>([]);
  useEffect(()=>{
    const controller=new AbortController();
    let pending=false;
    const poll=async()=>{
      if(pending||document.hidden)return;
      pending=true;
      try{
        const res=await fetch(panelPath()+'/wpo-overview',{credentials:'same-origin',cache:'no-store',signal:controller.signal});
        if(!res.ok||!res.headers.get('content-type')?.includes('application/json'))throw Error('engine.engineUnavailable');
        const next:Feed=await res.json();
        if(!next.latest?.time||!Array.isArray(next.history))throw Error('engine.waitingSample');
        setFeed(next);setError('');
        const status=statusFromEngine(next.latest);
        setSocketLabels(old=>[...old,new Date().toLocaleTimeString()].slice(-72));
        setHistory(old=>{
          const rows=next.history.filter(p=>typeof p.up_rate==='number'&&typeof p.down_rate==='number').slice(-72);
          return {labels:rows.map(p=>new Date(p.time*1000).toLocaleTimeString()),series:{
            cpu:next.history.map(p=>p.cpu).filter((v):v is number=>typeof v==='number').slice(-72),
            mem:[...old.series.mem,status.mem.percent].slice(-72),swap:[...old.series.swap,status.swap.percent].slice(-72),
            diskUsage:[...old.series.diskUsage,status.disk.percent].slice(-72),
            netUp:rows.map(p=>p.up_rate!),netDown:rows.map(p=>p.down_rate!),
            tcpCount:[...old.series.tcpCount,status.tcpCount].slice(-72),udpCount:[...old.series.udpCount,status.udpCount].slice(-72)}};
        });
      }catch(e){if(!controller.signal.aborted)setError(e instanceof Error&&e.message.startsWith('engine.')?e.message:'engine.readFailed');}
      finally{pending=false}
    };
    void poll();const timer=setInterval(poll,15000);
    return()=>{clearInterval(timer);controller.abort()};
  },[]);
  if(error)return <Result status="warning" title={t(error)} extra={<Button onClick={()=>location.reload()}>{t('refresh')}</Button>}/>;
  if(!feed)return <Spin/>;
  const status=statusFromEngine(feed.latest);
  const totalDisk=status.disk.total,freeDisk=Math.max(0,totalDisk-status.disk.current);
  return <div className={`index-page ${isDark?'is-dark':''} ${isUltra?'is-ultra':''}`}><div className="ov-page">
    <div className="ov-bar"><span className="ov-state wpo-version-pill" data-state={status.xray.state}><span className="ov-state-dot" style={{color:status.xray.color}}/><span>Xray · {t(status.xray.state==='running'?'pages.index.xrayStatusRunning':status.xray.state==='stop'?'pages.index.xrayStatusStop':status.xray.state==='error'?'pages.index.xrayStatusError':'pages.index.xrayStatusUnknown')}</span><span className="ov-state-version">{feed.xray_version ? 'v'+feed.xray_version.replace(/^v/,'') : '—'}</span></span><span className="ov-state ov-wpo-version wpo-version-pill">{t('engine.version')} {feed.panel_version || '—'}</span><div className="ov-bar-actions"><Button href={panelPath()+'/settings'}>{t('engine.settingsBackup')}</Button><Button href={panelPath()+'/monitoring'}>{t('engine.monitoring')}</Button></div></div>
    <hr className="ov-rule"/>
                  <div className="ov-vitals">
                    <VitalTile
                      icon={
                        <svg className="ov-cpu-chip" viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor"
                          strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <rect x="5" y="5" width="14" height="14" rx="2" />
                          <rect x="9" y="9" width="6" height="6" rx="1" />
                          <path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3" />
                        </svg>
                      }
                      label={t('pages.index.cpu')}
                      available={status.metricAvailable('cpu')}
                      percent={status.cpu.percent}
                      statusColor={status.cpu.color}
                      detail={
                        status.resourceScope === 'container'
                          ? `${status.logicalPro} vCPU`
                          : `${status.logicalPro} vCPU`
                      }
                      footLeft={`${t('pages.index.avg')} ${mean(history.series.cpu).toFixed(0)}%`}
                      footRight={`${t('pages.index.peak')} ${peak(history.series.cpu).toFixed(0)}%`}
                      data={history.series.cpu}
                      isMobile={isMobile}
                    />
                    <VitalTile
                      icon={
                        <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor"
                          strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <rect x="2" y="6" width="20" height="11" rx="1.5" />
                          <path d="M5 17v3m4-3v3m6-3v3m4-3v3M6 10v3m4-3v3m4-3v3m4-3v3" />
                        </svg>
                      }
                      label={t('pages.index.memory')}
                      available={status.metricAvailable('mem')}
                      percent={status.mem.percent}
                      statusColor={status.mem.color}
                      detail={`${SizeFormatter.sizeFormat(status.mem.current)} / ${SizeFormatter.sizeFormat(status.mem.total)}`}
                      footLeft={`${t('pages.index.avg')} ${mean(history.series.mem).toFixed(0)}%`}
                      footRight={`${t('pages.index.peak')} ${peak(history.series.mem).toFixed(0)}%`}
                      data={history.series.mem}
                      isMobile={isMobile}
                    />
                    <VitalTile
                      icon={<SwapOutlined aria-hidden />}
                      label={t('pages.index.swap')}
                      available={status.metricAvailable('swap')}
                      percent={status.swap.percent}
                      statusColor={status.swap.color}
                      detail={`${SizeFormatter.sizeFormat(status.swap.current)} / ${SizeFormatter.sizeFormat(status.swap.total)}`}
                      footLeft={`${t('pages.index.avg')} ${mean(history.series.swap).toFixed(1)}%`}
                      footRight={`${t('pages.index.peak')} ${peak(history.series.swap).toFixed(0)}%`}
                      data={history.series.swap}
                      isMobile={isMobile}
                    />
                    <VitalTile
                      icon={
                        <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor"
                          strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                          <path d="M5 4h14l3 11v4a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1v-4L5 4Z" />
                          <path d="M2 15h20M6 17.5h.01M10 17.5h.01M15 17.5h3" />
                        </svg>
                      }
                      label={t('pages.index.storage')}
                      available={status.metricAvailable('disk')}
                      percent={status.disk.percent}
                      statusColor={status.disk.color}
                      detail={`${SizeFormatter.sizeFormat(status.disk.current)} / ${SizeFormatter.sizeFormat(totalDisk)}`}
                      footLeft={`${t('pages.index.free')} ${SizeFormatter.sizeFormat(freeDisk)}`}
                      footRight={`${t('pages.index.avg')} ${mean(history.series.diskUsage).toFixed(1)}%`}
                      data={history.series.diskUsage}
                      isMobile={isMobile}
                    />
                  </div>

                  <div className="ov-mid">
                    {status.metricAvailable("throughput") ? <ThroughputCard
                      status={status}
                      up={history.series.netUp}
                      down={history.series.netDown}
                      labels={history.labels}
                      isMobile={isMobile}
                    />
                    : <Card>{t('engine.throughputWaiting')}</Card>}
                    {status.metricAvailable("connections") ? <ConnectionsCard
                      status={status}
                      tcp={history.series.tcpCount}
                      udp={history.series.udpCount}
                      labels={socketLabels}
                      isMobile={isMobile}
                    /> : <Card>{t('engine.connectionsUnavailable')}</Card>}
                  </div>

                  <SystemStrip status={status} />
  </div></div>;
}
