import { useId, useMemo, useState } from 'react';
import { Form, Select, Typography } from 'antd';
import { useTranslation } from 'react-i18next';
import type { InboundOption } from '@/schemas/client';
import type { NodeRecord } from '@/schemas/node';
import { inferHostScope, inboundScope, scopedHostGroups, restrictHostIds, toggleHostGroup, type HostScope } from '@/lib/inbounds/host-scope';
import './HostInboundPicker.css';

interface Props {
  rows: InboundOption[];
  nodes: NodeRecord[];
  value: number[];
  onChange: (ids: number[]) => void;
  label: string;
  error?: string;
}

export default function HostInboundPicker({ rows, nodes, value, onChange, label, error }: Props) {
  const { t } = useTranslation();
  const id = useId();
  // Until an explicit scope choice, derive it from actual saved IDs (also
  // works when inbound options arrive asynchronously after the modal opens).
  const [explicitScope, setExplicitScope] = useState<HostScope | null>(null);
  const scope = explicitScope ?? (value.length > 0 ? inferHostScope(rows, value) : null);
  const groups = useMemo(() => scope === null ? [] : scopedHostGroups(rows, scope), [rows, scope]);
  const options = useMemo(() => {
    const choices: { value: HostScope; label: string }[] = [{ value: 'all', label: t('pages.hosts.allNodes', { defaultValue: 'Все ноды' }) }];
    const names = new Map(nodes.map(node => [node.id, node.name || node.remark || node.address]));
    const seen = new Set<HostScope>();
    for (const row of rows) {
      const key = inboundScope(row);
      if (seen.has(key)) continue;
      seen.add(key);
      choices.push({ value: key, label: key === 'local' ? t('pages.hosts.localNode', { defaultValue: 'Локальная панель' }) : names.get(row.nodeId!) || row.nodeAddress || `#${row.nodeId}` });
    }
    for (const node of nodes) {
      const key: HostScope = `node:${node.id}`;
      if (!seen.has(key)) choices.push({ value: key, label: node.name || node.remark || node.address || `#${node.id}` });
    }
    return choices;
  }, [rows, nodes, t]);
  const missing = value.filter(id => !rows.some(row => row.id === id));
  const selectScope = (next: HostScope) => {
    setExplicitScope(next);
    onChange(restrictHostIds(rows, value, next));
  };

  return <>
    <Form.Item label={t('pages.hosts.nodeScope', { defaultValue: 'Нода' })} htmlFor={id}>
      <Select id={id} value={scope ?? undefined} placeholder="Выберите ноду" options={options} onChange={selectScope} showSearch={{ optionFilterProp: 'label' }} />
    </Form.Item>
    <Form.Item label={label} required validateStatus={error ? 'error' : undefined} help={error ? t(error, { defaultValue: error }) : undefined} extra={value.length === 0 && groups.length > 0 ? t('pages.hosts.selectInbound') : undefined}>
      <div className="wpo-host-inbound-picker" role="group" aria-label={label}>
        {groups.map(group => {
          const count = group.ids.filter(id => value.includes(id)).length;
          const checked = count === 0 ? false : count === group.ids.length ? true : 'mixed';
          return <button key={group.value} type="button" role="checkbox" aria-checked={checked}
            className="wpo-host-inbound-option" onClick={() => { setExplicitScope(scope); onChange(toggleHostGroup(value, group)); }}>
            <span className="wpo-host-inbound-dot" aria-hidden="true" />
            <span>{group.label}</span>
            {checked === 'mixed' && <span className="wpo-host-inbound-count">{count}/{group.ids.length}</span>}
          </button>;
        })}
        {missing.map(inboundId => <button key={inboundId} type="button" role="checkbox" aria-checked={true}
          className="wpo-host-inbound-option" onClick={() => onChange(value.filter(id => id !== inboundId))}>
          <span className="wpo-host-inbound-dot" aria-hidden="true" /><span>#{inboundId}</span>
        </button>)}
        {scope !== null && !groups.length && !missing.length && <Typography.Text type="secondary">{t('pages.hosts.noNodeInbounds', { defaultValue: 'Нет доступных подключений' })}</Typography.Text>}
      </div>
    </Form.Item>
  </>;
}
