import { Status } from '@/models/status';
export function panelPath():string {
  const match=window.location.pathname.match(/^\/panel-[a-z0-9-]{3,64}(?=\/|$)/);
  if(!match) throw new Error('Invalid WPO panel path');
  return match[0];
}
export type EngineSample = {time:number;cpu?:number|null;cores?:number;ram_total?:number|null;ram_used?:number|null;swap_total?:number|null;swap_used?:number|null;disk_total?:number|null;disk_used?:number|null;uptime?:number|null;up?:number;down?:number;up_rate?:number|null;down_rate?:number|null;tcp_count?:number|null;udp_count?:number|null;services?:Record<string,{state?:string;memory?:number|null;tasks?:number|null;start_us?:number|null}>};
const num=(n:unknown):n is number=>typeof n==='number'&&Number.isFinite(n)&&n>=0;
const n=(v:unknown)=>num(v)?v:0;
export function statusFromEngine(p:EngineSample):Status {
  const missing:string[]=[];
  if(!num(p.cpu))missing.push('cpu');
  if(!num(p.ram_used)||!num(p.ram_total))missing.push('mem');
  if(!num(p.swap_used)||!num(p.swap_total))missing.push('swap');
  if(!num(p.disk_used)||!num(p.disk_total))missing.push('disk');
  if(!num(p.up_rate)||!num(p.down_rate))missing.push('throughput');
  if(!num(p.tcp_count)||!num(p.udp_count))missing.push('connections');
  if(!num(p.uptime))missing.push('uptime');
  const panel=p.services?.panel, xray=p.services?.xray;
  return new Status({resourceScope:'host',unavailableMetrics:missing,cpu:n(p.cpu),cpuCores:n(p.cores),logicalPro:n(p.cores),
    mem:{current:n(p.ram_used),total:n(p.ram_total)},swap:{current:n(p.swap_used),total:n(p.swap_total)},disk:{current:n(p.disk_used),total:n(p.disk_total)},
    netIO:{up:n(p.up_rate),down:n(p.down_rate)},netTraffic:{sent:n(p.up),recv:n(p.down)},tcpCount:n(p.tcp_count),udpCount:n(p.udp_count),uptime:n(p.uptime),
    appStats:{mem:n(panel?.memory),threads:n(panel?.tasks),uptime:num(xray?.start_us)&&num(p.uptime)?Math.max(0,p.uptime-xray.start_us/1e6):0},
    xray:{state:xray?.state==='active'?'running':xray?.state==='failed'?'error':xray?.state==='inactive'?'stop':'unknown',version:''}});
}
