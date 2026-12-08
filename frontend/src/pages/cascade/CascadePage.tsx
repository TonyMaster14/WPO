import { useState } from 'react';
import { Alert, Button, Modal, Select, Space, Typography, message } from 'antd';
import { useNodesQuery } from '@/api/queries/useNodesQuery';
import { HttpUtil } from '@/utils';

export default function CascadePage() {
  const { nodes, loading } = useNodesQuery();
  const [entry, setEntry] = useState<number>();
  const [exit, setExit] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [modal, modalContext] = Modal.useModal();
  const [msg, msgContext] = message.useMessage();
  const options = nodes.filter(n => n.enable && !n.transitive).map(n => ({
    value: n.id, label: n.name + ' — ' + n.address, disabled: n.status !== 'online',
  }));
  function apply(block: boolean) {
    if (busy || !entry || !exit || entry === exit) return;
    const submit = async () => {
        setBusy(true); setResult('');
        try {
          const response = await HttpUtil.post('/panel/api/nodes/cascade', {
            entryId: entry, exitId: exit, domains: [], block,
          }, { headers: { 'Content-Type': 'application/json' }, silent: true, timeout: 120000 });
          if (!response?.success) throw new Error(response?.msg || 'Не удалось применить каскад');
          setResult(block ? 'Зарубежный трафик заблокирован.' : 'Каскад и RU-FIN применены. Панель автоматически перезапускается. После запуска обновите подписку в Happ.');
        } catch (e) { msg.error(e instanceof Error ? e.message : 'Ошибка каскада'); }
        finally { setBusy(false); }
    };
    if (block) {
      modal.confirm({ title: 'Заблокировать зарубежный трафик?', onOk: submit });
    } else {
      void submit();
    }
  }
  return (
    <section className="cascade-compact" aria-label="Каскад">
      {modalContext}{msgContext}
      <div className="cascade-compact-row">
        <label className="cascade-compact-field">
          <Typography.Text strong>Входная нода</Typography.Text>
          <Select aria-label="Входная нода" placeholder="Выберите ноду" options={options.filter(n => n.value !== exit)} value={entry} onChange={setEntry} loading={loading} disabled={busy} />
        </label>
        <label className="cascade-compact-field">
          <Typography.Text strong>Выходная нода</Typography.Text>
          <Select aria-label="Выходная нода" placeholder="Выберите ноду" options={options.filter(n => n.value !== entry)} value={exit} onChange={setExit} loading={loading} disabled={busy} />
        </label>
      </div>
      <Space wrap>
        <Button type="primary" disabled={!entry || !exit || entry === exit || busy} loading={busy} onClick={() => apply(false)}>Применить каскад</Button>
        <Button danger disabled={!entry || !exit || entry === exit || busy} onClick={() => apply(true)}>Блокировать зарубежный выход</Button>
      </Space>
      {result && <Alert showIcon type="success" message={result} />}
    </section>
  );
}
