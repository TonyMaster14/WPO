import { useEffect, useState } from 'react';
import { Alert, Button, ConfigProvider, Layout, Modal, Select, Space, Typography, message } from 'antd';
import { ClusterOutlined } from '@ant-design/icons';
import { useTheme } from '@/hooks/useTheme';
import AppSidebar from '@/layouts/AppSidebar';
import { nodeIdentity } from '@/pages/nodes/nodeIdentity';
import './CascadePage.css';
import { useNodesQuery } from '@/api/queries/useNodesQuery';
import { HttpUtil } from '@/utils';

type SavedCascade = { entryId: number; exitId: number; domains: string[] | null; block: boolean };

function isSavedCascade(value: unknown): value is SavedCascade {
  if (!value || typeof value !== 'object') return false;
  const v = value as SavedCascade;
  return Number.isInteger(v.entryId) && v.entryId > 0 &&
    Number.isInteger(v.exitId) && v.exitId > 0 && v.entryId !== v.exitId &&
    typeof v.block === 'boolean' &&
    (v.domains === null || (Array.isArray(v.domains) && v.domains.every(d => typeof d === 'string')));
}

export function CascadeForm() {
  const { nodes, loading } = useNodesQuery();
  const [entry, setEntry] = useState<number>();
  const [exit, setExit] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  useEffect(() => {
    if (!result) return;
    const timer = window.setTimeout(() => setResult(''), 5000);
    return () => window.clearTimeout(timer);
  }, [result]);
  const [saved, setSaved] = useState<SavedCascade | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [restoreError, setRestoreError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setRestoring(true);
    setRestoreError('');
    void (async () => {
      try {
        const response = await HttpUtil.get('/panel/api/nodes/cascade/saved', undefined, {
          silent: true, signal: controller.signal, timeout: 15000,
        });
        if (controller.signal.aborted) return;
        if (!response?.success) throw new Error(response?.msg || 'Не удалось загрузить каскад');
        if (response.obj !== null && !isSavedCascade(response.obj)) {
          throw new Error('Некорректные сохранённые настройки каскада');
        }
        const config = response.obj as SavedCascade | null;
        setSaved(config);
        setEntry(config && !config.block ? config.entryId : undefined);
        setExit(config && !config.block ? config.exitId : undefined);
      } catch (e) {
        if (!controller.signal.aborted) setRestoreError(e instanceof Error ? e.message : 'Не удалось загрузить каскад');
      } finally {
        if (!controller.signal.aborted) setRestoring(false);
      }
    })();
    return () => controller.abort();
  }, [retry]);
  const [modal, modalContext] = Modal.useModal();
  const [msg, msgContext] = message.useMessage();
  const active = saved !== null && !saved.block;
  const options = nodes.filter(n => !n.transitive && (n.enable || (active && (n.id === saved?.entryId || n.id === saved?.exitId)))).map(n => {
    const identity = nodeIdentity(n.name);
    return {
      value: n.id,
      label: (
        <span className="cascade-node-option">
          <span className="cascade-node-flag" aria-hidden="true">{identity.flag || <ClusterOutlined />}</span>
          <span className="cascade-node-text">{identity.name} — {n.address}</span>
        </span>
      ),
      disabled: !n.enable || n.status !== 'online',
    };
  });
  const locked = busy || restoring || !!restoreError;
  const valid = !!entry && !!exit && entry !== exit &&
    options.some(n => n.value === entry && !n.disabled) &&
    options.some(n => n.value === exit && !n.disabled);
  const canDisable = active && saved !== null &&
    options.some(n => n.value === saved.entryId && !n.disabled) &&
    options.some(n => n.value === saved.exitId && !n.disabled);
  function apply(block: boolean) {
    if (locked) return;
    // Disable the route actually configured, not an unapplied draft selection.
    let config: SavedCascade;
    if (block) {
      if (!canDisable || !saved) return;
      config = { ...saved, block: true };
    } else {
      if (!valid || !entry || !exit) return;
      config = { entryId: entry, exitId: exit, domains: saved?.domains ?? [], block: false };
    }
    const submit = async () => {
        setBusy(true); setResult('');
        try {
          const response = await HttpUtil.post('/panel/api/nodes/cascade', config, { headers: { 'Content-Type': 'application/json' }, silent: true, timeout: 120000 });
          if (!response?.success) throw new Error(response?.msg || 'Не удалось применить каскад');
          setSaved(config);
          setEntry(block ? undefined : config.entryId);
          setExit(block ? undefined : config.exitId);
          setResult(block ? 'Каскад отключён.' : 'Каскад включён. Обновите, пожалуйста, подписку в Happ.');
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
          <Select aria-label="Входная нода" placeholder="Выберите ноду" options={options.filter(n => n.value !== exit)} value={entry} onChange={(value) => { setEntry(value); setResult(''); }} loading={loading || restoring} disabled={locked} />
        </label>
        <label className="cascade-compact-field">
          <Typography.Text strong>Выходная нода</Typography.Text>
          <Select aria-label="Выходная нода" placeholder="Выберите ноду" options={options.filter(n => n.value !== entry)} value={exit} onChange={(value) => { setExit(value); setResult(''); }} loading={loading || restoring} disabled={locked} />
        </label>
      </div>
      <Space wrap className="cascade-actions" align="center">
        <Button type="primary" aria-label="Применить каскад" disabled={locked || !valid} loading={busy} onClick={() => apply(false)}>Применить каскад</Button>
        <Button danger aria-label="Отключить каскад" disabled={locked || !canDisable} onClick={() => apply(true)}>Отключить каскад</Button>
        {!restoring && !restoreError && (
          <span
            role="status"
            aria-label={active ? 'Каскад включён' : 'Каскад отключён'}
            title={active ? 'Сохранённое состояние: каскад включён' : 'Сохранённое состояние: каскад отключён'}
            className={`cascade-status-dot ${active ? 'is-active' : 'is-inactive'}`}
          />
        )}
      </Space>
      {restoreError && <Alert showIcon type="error" message={restoreError}
        action={<Button size="small" onClick={() => setRetry(n => n + 1)}>Повторить</Button>} />}
      {!restoreError && result && <Alert showIcon type="success" message={result} />}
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
