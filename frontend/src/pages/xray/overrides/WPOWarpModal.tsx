import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Select, Space, Tag, Table, message } from 'antd';
import { HttpUtil } from '@/utils';
import { useNodesQuery } from '@/api/queries/useNodesQuery';

type Status = { enabled: boolean; registered?: boolean; protected?: boolean; tags?: string[]; egress?: { ipv4?: string; ipv6?: string; country?: string; warp?: string; warp4?:string; warp6?:string; dnsVerified?:boolean } };

export default function WPOWarpModal({ open, onClose, inline=false, section }: { open: boolean; onClose: () => void; inline?: boolean; section?: 'outbound'|'routing' }) {
  const { nodes, fetched } = useNodesQuery();
  const options = nodes.filter(n => n.enable && n.status === 'online');
  const [selected, setSelected] = useState<number>();
  const nodeId = selected && options.some(n => n.id === selected) ? selected : options.length === 1 ? options[0].id : undefined;
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState('');
  const [routeTag, setRouteTag] = useState('both');
  const [busy, setBusy] = useState(false);
  const [api, context] = Modal.useModal();
  const [toast, toastContext] = message.useMessage();
  useEffect(() => {
    if (!open || !nodeId) return;
    let cancelled = false;
    setStatus(undefined); setError(''); setBusy(true);
    void HttpUtil.post<Status>('/panel/api/xray/wpoWarp/status', { nodeId }, { timeout: 125000, silent: true })
      .then(result => { if (!cancelled) { if (result.success && result.obj) { setStatus(result.obj); setRouteTag(result.obj.tags?.length === 1 ? result.obj.tags[0] : 'both'); } else setError(result.msg || 'Не удалось получить состояние WARP'); } })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
  }, [open, nodeId]);
  async function run(action: 'prepare' | 'enable' | 'disable' | 'check') {
    if (!nodeId) return;
    setBusy(true); setError('');
    try {
      const result = await HttpUtil.post<Status>('/panel/api/xray/wpoWarp/'+action, { nodeId, accept: action === 'enable' || action === 'prepare', tags: routeTag }, { timeout: 125000, silent: true });
      if (!result.success || !result.obj) { setError(result.msg || 'WARP: операция не выполнена'); return; }
      setStatus(result.obj);
      toast.success(action === 'check' ? 'Выход Cloudflare подтверждён' : action === 'prepare' ? 'Исходящее warp зарегистрировано' : action === 'enable' ? 'Маршрут WARP включён' : 'WARP отключён · защищённые входящие заблокированы');
    } finally { setBusy(false); }
  }
  const body=<>

    {context}{toastContext}
    <Space orientation="vertical" style={{width:'100%'}} size="middle">
      <Alert type="info" showIcon title="WARP Full · WireGuard" description="Весь разрешённый VPN-трафик VLESS Reality и Hysteria 2 выбранной ноды направляется через Cloudflare. Панель, SSH и сертификаты не изменяются." />
      {!fetched ? <Tag>Загрузка нод</Tag> : options.length === 0 ? <Alert type="warning" title="Нет доступной ноды" /> :
        <Select style={{width:'100%'}} placeholder="Выберите ноду" value={nodeId} disabled={busy}
          options={options.map(n=>({value:n.id,label:n.name}))} onChange={setSelected} />}
      {status && <Tag color={status.enabled ? 'green' : 'red'}>{status.enabled ? 'WARP включён' : 'WARP отключён'}</Tag>}
      {status?.protected && !status.enabled && <Alert type="warning" showIcon title="WARP отключён. Защищённые входящие заблокированы." />}
      {status?.registered && section!=='routing' && <Table size="small" pagination={false} rowKey="tag" dataSource={[{tag:'warp',protocol:'WireGuard',state:status.enabled?'Активно':'Зарегистрировано'}]} columns={[{title:'Тег исходящего',dataIndex:'tag'},{title:'Протокол',dataIndex:'protocol'},{title:'Состояние',dataIndex:'state'}]}/>}
      {section!=='outbound' && status?.tags?.length ? <Table size="small" pagination={false} rowKey="tag" dataSource={status.tags.map(tag=>({tag,outbound:'warp'}))} columns={[{title:'Тег входящего',dataIndex:'tag'},{title:'Тег исходящего',dataIndex:'outbound'}]}/> : null}
      <div>Теги входящих</div>
      <Select style={{width:'100%'}} value={routeTag} disabled={busy}
        onChange={setRouteTag} options={[
          {value:'in-443-tcp',label:'🔐 in-443-tcp (VLESS Reality)'},
          {value:'in-443-udp',label:'⚡ in-443-udp (Hysteria 2)'},
          {value:'both',label:'🔐 ⚡ VLESS Reality + Hysteria 2'}
        ]} />
      <div>Тег исходящего</div>
      <Select style={{width:'100%'}} value={status?.registered ? 'warp' : undefined} placeholder="Сначала зарегистрируйте WARP" options={status?.registered ? [{value:'warp',label:'☁️ warp'}] : []} disabled={!status?.registered || busy} />
      {error && <Alert type="error" showIcon title={error} />}
      {status?.egress && <div>Cloudflare: {status.egress.warp} · IPv4: {status.egress.ipv4 || 'не подтверждён'} ({status.egress.warp4||'—'}) · IPv6: {status.egress.ipv6 || 'не подтверждён'} ({status.egress.warp6||'—'}) · DNS через WARP: {status.egress.dnsVerified?'проверен':'не подтверждён'}</div>}
      <Space wrap>
        <Button disabled={!nodeId || busy || status === undefined} onClick={() => api.confirm({title:'Регистрация Cloudflare WARP',content:'Подтвердите принятие условий Cloudflare WARP. Маршрутизация пока не изменится.',onOk:()=>run('prepare')})}>Зарегистрировать</Button>
        <Button type="primary" loading={busy} disabled={!nodeId || busy || status === undefined} onClick={() => api.confirm({
          title:'Включить Cloudflare WARP?', content:'Принимая условия Cloudflare WARP, вы разрешаете регистрацию устройства. При недоступности WARP трафик не будет автоматически перенаправлен напрямую. Подписку Happ нужно настроить без RU-FIN и прямых исключений для полного туннеля.',
          okText:'Принять и включить', cancelText:'Отмена', onOk:()=>run('enable'),
        })}>{status?.enabled ? 'Переподключить' : 'Включить'}</Button>
        <Button disabled={!nodeId || busy || !status?.registered} onClick={()=>void run('check')}>Проверить</Button>
        <Button danger disabled={!nodeId || busy || !status?.enabled} onClick={()=>api.confirm({
          title:'Отключить WARP?',content:'Защищённые входящие останутся заблокированными до повторного включения WARP.',onOk:()=>run('disable'),
        })}>Отключить</Button>
      </Space>
      <Alert type="warning" title="Для защищённого JSON выберите Full Proxy + WARP или RU-FIN + WARP в хосте. Не добавляйте прямые исключения в Happ." />
    </Space>
  </>;
  return inline ? body : <Modal title="Cloudflare WARP" open={open} onCancel={busy ? undefined : onClose} closable={!busy} maskClosable={!busy} footer={null}>{body}</Modal>;
}
