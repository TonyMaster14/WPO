import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Select, Space, Tag, message } from 'antd';
import { HttpUtil } from '@/utils';
import { useNodesQuery } from '@/api/queries/useNodesQuery';

type Status = { enabled: boolean; egress?: { ipv4?: string; ipv6?: string; country?: string; warp?: string } };

export default function WPOWarpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { nodes, fetched } = useNodesQuery();
  const options = nodes.filter(n => n.enable && n.status === 'online');
  const [selected, setSelected] = useState<number>();
  const nodeId = selected && options.some(n => n.id === selected) ? selected : options.length === 1 ? options[0].id : undefined;
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [api, context] = Modal.useModal();
  const [toast, toastContext] = message.useMessage();
  useEffect(() => {
    if (!open || !nodeId) return;
    let cancelled = false;
    setStatus(undefined); setError(''); setBusy(true);
    void HttpUtil.post<Status>('/panel/api/xray/wpoWarp/status', { nodeId }, { timeout: 125000, silent: true })
      .then(result => { if (!cancelled) { if (result.success && result.obj) setStatus(result.obj); else setError(result.msg || 'Не удалось получить состояние WARP'); } })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
  }, [open, nodeId]);
  async function run(action: 'enable' | 'disable' | 'check') {
    if (!nodeId) return;
    setBusy(true); setError('');
    try {
      const result = await HttpUtil.post<Status>('/panel/api/xray/wpoWarp/'+action, { nodeId, accept: action === 'enable' }, { timeout: 125000, silent: true });
      if (!result.success || !result.obj) { setError(result.msg || 'WARP: операция не выполнена'); return; }
      setStatus(result.obj);
      toast.success(action === 'check' ? 'Выход Cloudflare подтверждён' : action === 'enable' ? 'WARP Full включён' : 'WARP Full отключён');
    } finally { setBusy(false); }
  }
  return <Modal title="Cloudflare WARP" open={open} onCancel={busy ? undefined : onClose} closable={!busy} maskClosable={!busy} footer={null}>
    {context}{toastContext}
    <Space orientation="vertical" style={{width:'100%'}} size="middle">
      <Alert type="info" showIcon title="WARP Full · WireGuard" description="Весь разрешённый VPN-трафик VLESS Reality и Hysteria 2 выбранной ноды направляется через Cloudflare. Панель, SSH и сертификаты не изменяются." />
      {!fetched ? <Tag>Загрузка нод</Tag> : options.length === 0 ? <Alert type="warning" title="Нет доступной ноды" /> :
        <Select style={{width:'100%'}} placeholder="Выберите ноду" value={nodeId} disabled={busy}
          options={options.map(n=>({value:n.id,label:n.name}))} onChange={setSelected} />}
      {status && <Tag color={status.enabled ? 'green' : 'default'}>{status.enabled ? 'WARP включён' : 'WARP отключён'}</Tag>}
      {error && <Alert type="error" showIcon title={error} />}
      {status?.egress && <div>Cloudflare: {status.egress.warp} · IPv4: {status.egress.ipv4 || '—'} · IPv6: {status.egress.ipv6 || '—'}</div>}
      <Space wrap>
        <Button type="primary" loading={busy} disabled={!nodeId || busy || status === undefined} onClick={() => api.confirm({
          title:'Включить Cloudflare WARP?', content:'Принимая условия Cloudflare WARP, вы разрешаете регистрацию устройства. При недоступности WARP трафик не будет автоматически перенаправлен напрямую. Подписку Happ нужно настроить без RU-FIN и прямых исключений для полного туннеля.',
          okText:'Принять и включить', cancelText:'Отмена', onOk:()=>run('enable'),
        })}>{status?.enabled ? 'Переподключить' : 'Включить'}</Button>
        <Button disabled={!nodeId || busy || !status?.enabled} onClick={()=>void run('check')}>Проверить</Button>
        <Button danger disabled={!nodeId || busy || !status?.enabled} onClick={()=>api.confirm({
          title:'Отключить WARP?',content:'Трафик снова будет выходить по обычным правилам через IP VPS.',onOk:()=>run('disable'),
        })}>Отключить</Button>
      </Space>
      <Alert type="warning" title="Happ: для полного туннеля используйте глобальный режим без прямых исключений; RU-FIN остаётся доступен в настройках." />
    </Space>
  </Modal>;
}
