import { useState } from 'react';
import { Alert, Button, Card, ConfigProvider, Input, Layout, Modal, Select, Space, Typography, message } from 'antd';
import { useTheme } from '@/hooks/useTheme';
import { useNodesQuery } from '@/api/queries/useNodesQuery';
import AppSidebar from '@/layouts/AppSidebar';
import { HttpUtil } from '@/utils';

export default function CascadePage() {
  const { antdThemeConfig, isDark } = useTheme();
  const { nodes, loading } = useNodesQuery();
  const [entry, setEntry] = useState<number>();
  const [exit, setExit] = useState<number>();
  const [domains, setDomains] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [modal, modalContext] = Modal.useModal();
  const [msg, msgContext] = message.useMessage();
  const options = nodes.filter(n => n.enable && !n.transitive).map(n => ({
    value: n.id, label: n.name + ' — ' + n.address, disabled: n.status !== 'online',
  }));
  function apply(block: boolean) {
    if (!entry || !exit || entry === exit) return;
    modal.confirm({
      title: block ? 'Заблокировать зарубежный трафик?' : 'Применить каскад?',
      content: 'Правила затронут подключения VLESS Reality и Hysteria 2 входной ноды на порту 443. Остальные ноды не меняются.',
      onOk: async () => {
        setBusy(true); setResult('');
        try {
          const response = await HttpUtil.post('/panel/api/nodes/cascade', {
            entryId: entry, exitId: exit, domains: domains.split(/[\s,;]+/).filter(Boolean), block,
          });
          if (!response?.success) throw new Error(response?.msg || 'Не удалось применить каскад');
          setResult(block ? 'Зарубежный трафик заблокирован.' : 'Конфигурация применена. Требуется сквозная проверка подключения.');
        } catch (e) { msg.error(e instanceof Error ? e.message : 'Ошибка каскада'); }
        finally { setBusy(false); }
      },
    });
  }
  return <ConfigProvider theme={antdThemeConfig}>
    {modalContext}{msgContext}
    <Layout className={isDark ? 'dark' : ''}>
      <AppSidebar />
      <Layout className="content-shell"><Layout.Content id="content-layout" className="content-area">
        <Card title="Каскады">
          <Space direction="vertical" size="large" style={{width:'100%'}}>
            <Alert type="info" showIcon message="Российские домены — через входную ноду. Остальные — через зарубежную. Автоматического прямого обхода нет." />
            <div><Typography.Text strong>Входная нода (Москва)</Typography.Text>
              <Select style={{width:'100%',marginTop:8}} placeholder="Выберите ноду" options={options.filter(n=>n.value!==exit)} value={entry} onChange={setEntry} loading={loading} /></div>
            <div><Typography.Text strong>Выходная нода</Typography.Text>
              <Select style={{width:'100%',marginTop:8}} placeholder="Выберите зарубежную ноду" options={options.filter(n=>n.value!==entry)} value={exit} onChange={setExit} loading={loading} /></div>
            <div><Typography.Text strong>Дополнительные российские домены</Typography.Text>
              <Input.TextArea rows={5} value={domains} onChange={e=>setDomains(e.target.value)} placeholder="gosuslugi.ru&#10;avito.ru" style={{marginTop:8}} />
              <Typography.Text type="secondary">.ru, .su и .рф включены по умолчанию.</Typography.Text></div>
            <Space wrap><Button type="primary" disabled={!entry||!exit||entry===exit} loading={busy} onClick={()=>apply(false)}>Применить каскад</Button>
            <Button danger disabled={!entry||!exit||entry===exit||busy} onClick={()=>apply(true)}>Блокировать зарубежный выход</Button></Space>
            {result && <Alert showIcon type="success" message={result}/>}
          </Space>
        </Card>
      </Layout.Content></Layout>
    </Layout>
  </ConfigProvider>;
}
