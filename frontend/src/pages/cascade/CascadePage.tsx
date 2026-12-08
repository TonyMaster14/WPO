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
    if (busy || !entry || !exit || entry === exit) return;
    const submit = async () => {
        setBusy(true); setResult('');
        try {
          const response = await HttpUtil.post('/panel/api/nodes/cascade', {
            entryId: entry, exitId: exit, domains: domains.split(/[\s,;]+/).filter(Boolean), block,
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
  return <ConfigProvider theme={antdThemeConfig}>
    {modalContext}{msgContext}
    <Layout className={isDark ? 'dark' : ''}>
      <AppSidebar />
      <Layout className="content-shell"><Layout.Content id="content-layout" className="content-area">
        <Card title="Каскад">
          <Space direction="vertical" size="large" style={{width:'100%'}}>
            <Alert type="info" showIcon message="Выберите входную и выходную ноды и примените каскад. RU-FIN, автоопределение Happ и маршрутизация подписок включатся автоматически для всех подписок; текущие правила Happ и JSON будут заменены. Российские ресурсы идут напрямую с устройства, зарубежные — через каскад." />
            <div><Typography.Text strong>Входная нода</Typography.Text>
              <Select style={{width:'100%',marginTop:8}} placeholder="Выберите ноду" options={options.filter(n=>n.value!==exit)} value={entry} onChange={setEntry} loading={loading} /></div>
            <div><Typography.Text strong>Выходная нода</Typography.Text>
              <Select style={{width:'100%',marginTop:8}} placeholder="Выберите зарубежную ноду" options={options.filter(n=>n.value!==entry)} value={exit} onChange={setExit} loading={loading} /></div>
            <div><Typography.Text strong>Дополнительные российские домены</Typography.Text>
              <Input.TextArea rows={5} value={domains} onChange={e=>setDomains(e.target.value)} placeholder="gosuslugi.ru&#10;avito.ru" style={{marginTop:8}} />
              <Typography.Text type="secondary">Домены .ru, .su, .рф и российские ресурсы из GeoSite/GeoIP включены автоматически. Дополнительные домены также добавляются в клиентский профиль RU-FIN.</Typography.Text></div>
            <Space wrap><Button type="primary" disabled={!entry||!exit||entry===exit} loading={busy} onClick={()=>apply(false)}>Применить каскад</Button>
            <Button danger disabled={!entry||!exit||entry===exit||busy} onClick={()=>apply(true)}>Блокировать зарубежный выход</Button></Space>
            {result && <Alert showIcon type="success" message={result}/>}
          </Space>
        </Card>
      </Layout.Content></Layout>
    </Layout>
  </ConfigProvider>;
}
