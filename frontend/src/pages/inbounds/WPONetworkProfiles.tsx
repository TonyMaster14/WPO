import { useEffect, useState } from 'react';
import { Alert, Button, Card, Select, Space, Tag } from 'antd';

export type WPONetworkProfile = {
  kind: 'vless' | 'hysteria';
  port: number;
  replicaIds: number[];
  nodes: number;
  pending: number;
  mixed: boolean;
};

const PORTS = [443, 9443, 8081, 8181, 9090, 10000];

export function WPONetworkProfileCard({ profile, onSave }: {
  profile: WPONetworkProfile;
  onSave: (kind: WPONetworkProfile['kind'], port: number) => Promise<boolean>;
}) {
  const [port, setPort] = useState(profile.port);
  const [saving, setSaving] = useState(false);
  const title = profile.kind === 'vless' ? 'VLESS Reality' : 'Hysteria 2';
  useEffect(() => setPort(profile.port), [profile.port]);
  return (
    <Card size="small" title={title} extra={<Tag>{profile.kind === 'vless' ? 'TCP' : 'UDP'}</Tag>}>
      <Space direction="vertical" style={{ width: '100%' }} size={12}>
        <Space wrap>
          <span>Нод: {profile.nodes}</span>
          {profile.pending > 0 ? <Tag color="warning">Ожидают синхронизации: {profile.pending}</Tag> : <Tag color="success">Синхронизировано</Tag>}
        </Space>
        {profile.mixed && <Alert type="warning" message="Порты нод различаются. Сохраните общий порт для их синхронизации." />}
        <Space wrap>
          <span>Порт</span>
          <Select aria-label={title + ': порт'} value={port} onChange={setPort}
            options={PORTS.map(p => ({ value: p, label: String(p) }))} style={{ width: 112 }} />
          <Button type="primary" loading={saving} disabled={port === profile.port && !profile.mixed}
            onClick={async () => {
              setSaving(true);
              try { await onSave(profile.kind, port); } finally { setSaving(false); }
            }}>Сохранить</Button>
        </Space>
      </Space>
    </Card>
  );
}
