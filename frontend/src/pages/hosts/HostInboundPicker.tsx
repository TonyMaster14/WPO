import { useId, useMemo, useState } from 'react';
import { Form, Select } from 'antd';
import { useTranslation } from 'react-i18next';
import type { InboundOption } from '@/schemas/client';
import type { NodeRecord } from '@/schemas/node';
import { inferHostScope, inboundScope, scopedHostGroups, restrictHostIds, type HostScope } from '@/lib/inbounds/host-scope';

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
  // Real IDs only: the combined option is a UI choice, never persisted as an ID.
  const choices = groups.map(g => {
    const row = rows.find(r => r.id === g.value);
    const icon = row?.protocol === 'vless' ? '🔐' : row?.protocol?.startsWith('hysteria') ? '⚡' : '🔌';
    return { key: String(g.value), ids: g.ids, label: icon + ' ' + g.label };
  });
  const vless = choices.filter(g => rows.find(r => r.id === Number(g.key))?.protocol === 'vless');
  const hysteria = choices.filter(g => rows.find(r => r.id === Number(g.key))?.protocol?.startsWith('hysteria'));
  if (vless.length === 1 && hysteria.length === 1) {
    choices.push({ key: 'both', ids: [...vless[0].ids, ...hysteria[0].ids], label: '🔐 ⚡ VLESS Reality + Hysteria 2' });
  }
  const exact = choices.find(g => g.ids.length === value.length && g.ids.every(id => value.includes(id)));
  const custom = value.length > 0 && !exact;
  const selected = exact?.key ?? (custom ? 'custom' : undefined);
  const selectScope = (next: HostScope) => {
    setExplicitScope(next);
    onChange(restrictHostIds(rows, value, next));
  };

  return <>
    <Form.Item label={t('pages.hosts.nodeScope', { defaultValue: 'Нода' })} htmlFor={id}>
      <Select id={id} value={scope ?? undefined} placeholder="Выберите ноду" options={options} onChange={selectScope} showSearch={{ optionFilterProp: 'label' }} />
    </Form.Item>
    <Form.Item label={label} required validateStatus={error ? 'error' : undefined} help={error ? t(error, { defaultValue: error }) : undefined} extra={value.length === 0 && groups.length > 0 ? t('pages.hosts.selectInbound') : undefined}>
      <Select aria-label={label} value={selected} allowClear
        disabled={scope === null || (!choices.length && !custom)}
        placeholder="Выберите протокол"
        style={{width: '100%'}}
        options={[...choices.map(g => ({ value: g.key, label: g.label })),
          ...(custom ? [{ value: 'custom', label: '🔧 Текущий выбор (' + value.length + ')', disabled: true }] : [])]}
        onChange={(key) => { if (key === 'custom') return; setExplicitScope(scope); onChange(choices.find(g => g.key === key)?.ids ?? []); }}
      />
    </Form.Item>
  </>;
}
