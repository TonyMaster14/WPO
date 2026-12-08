import { useState } from 'react';
import { Alert, Button, ConfigProvider, Layout, Modal, Select, Space, Typography, message } from 'antd';
import { ClusterOutlined } from '@ant-design/icons';
import { useTheme } from '@/hooks/useTheme';
import AppSidebar from '@/layouts/AppSidebar';
import { nodeIdentity } from '@/pages/nodes/nodeIdentity';
import './CascadePage.css';
import { useNodesQuery } from '@/api/queries/useNodesQuery';
import { HttpUtil } from '@/utils';

export function CascadeForm() {
  const { nodes, loading } = useNodesQuery();
  const [entry, setEntry] = useState<number>();
  const [exit, setExit] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [modal, modalContext] = Modal.useModal();
  const [msg, msgContext] = message.useMessage();
  const options = nodes.filter(n => n.enable && !n.transitive).map(n => {
    const identity = nodeIdentity(n.name);
    return {
      value: n.id,
      label: (
        <span className="cascade-node-option">
          <span className="cascade-node-flag" aria-hidden="true">{identity.flag || <ClusterOutlined />}</span>
          <span className="cascade-node-text">{identity.name} — {n.address}</span>
        </span>
      ),
      disabled: n.status !== 'online',
    };
  });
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
      modal.confirm({ title: 'Отключить каскад?', content: 'Зарубежный выход будет заблокирован.', onOk: submit });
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
      <Space wrap className="cascade-actions" align="center">
        <Button type="primary" disabled={!entry || !exit || entry === exit || busy} loading={busy} onClick={() => apply(false)}>Применить каскад</Button>
        <Button danger disabled={!entry || !exit || entry === exit || busy} onClick={() => apply(true)}>Отключить каскад</Button>
      </Space>
      {result && <Alert showIcon type="success" message={result} />}
    </section>
  );
}

export default function CascadePage() {
  const { isDark, isUltra, antdThemeConfig } = useTheme();
  const pageClass = `hosts-page cascade-page ${isDark ? 'is-dark' : ''} ${isUltra ? 'is-ultra' : ''}`.trim();
  return (
    <ConfigProvider theme={antdThemeConfig}>
      <Layout className={pageClass}>
        <AppSidebar />
        <Layout className="content-shell">
          <Layout.Content id="content-layout" className="content-area">
            <CascadeForm />
          </Layout.Content>
        </Layout>
      </Layout>
    </ConfigProvider>
  );
}
