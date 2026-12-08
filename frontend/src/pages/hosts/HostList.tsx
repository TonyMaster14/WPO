import { useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Button, Checkbox, Popover, Spin, Switch, Tag, Tooltip } from 'antd';
import {
  ArrowUpOutlined,
  ArrowDownOutlined,
  DeleteOutlined,
  EditOutlined,
  GlobalOutlined,
  HolderOutlined,
  PlusOutlined,
} from '@ant-design/icons';

import type { HostRecord } from '@/api/queries/useHostsQuery';
import type { InboundOption } from '@/schemas/client';
import { usePointerRowReorder, type PointerRowDrop } from '@/hooks/usePointerRowReorder';
import { nodeIdentity } from '../nodes/nodeIdentity';
import './HostList.css';
import '@/styles/wpo-lists.css';

interface HostListProps {
  hosts: HostRecord[];
  inboundOptions: InboundOption[];
  loading?: boolean;
  isMobile?: boolean;
  selectedGroupIds: string[];
  onSelectionChange: (groupIds: string[]) => void;
  onAdd: () => void;
  onEdit: (host: HostRecord) => void;
  onDelete: (host: HostRecord) => void;
  onToggleEnable: (host: HostRecord, next: boolean) => void;
  onMove: (host: HostRecord, dir: 'up' | 'down') => void;
  onReorder: (groupIds: string[]) => void;
  reordering?: boolean;
  onBulkEnable: (enable: boolean) => void;
  onBulkDelete: () => void;
}

const INBOUND_PROTOCOL_COLORS: Record<string, string> = {
  vless: 'blue',
  vmess: 'geekblue',
  trojan: 'volcano',
  shadowsocks: 'magenta',
  hysteria: 'cyan',
  hysteria2: 'green',
  wireguard: 'gold',
  amneziawg: 'yellow',
  http: 'purple',
  mixed: 'lime',
  tunnel: 'orange',
  tuic: 'orange',
  masque: 'red',
};

export function sortHosts(hosts: HostRecord[]): HostRecord[] {
  return [...hosts].sort((a, b) => {
    const sa = a.sortOrder ?? 0;
    const sb = b.sortOrder ?? 0;
    if (sa !== sb) return sa - sb;
    const ar = a.remark || '';
    const br = b.remark || '';
    if (ar !== br) return ar < br ? -1 : 1;
    return a.groupId < b.groupId ? -1 : a.groupId > b.groupId ? 1 : 0;
  });
}

// Host addresses are public website destinations, not node management URLs.
// Keep unsupported values as text; never turn arbitrary schemes into links.
function hostWebsiteUrl(address: string): string | undefined {
  if (!address || /[\s\\]/.test(address)) return undefined;
  const candidate = /^https?:\/\//i.test(address) ? address : 'https://' + address;
  try {
    const url = new URL(candidate);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
        !url.hostname.includes('.') || /^\d{1,3}(\.\d{1,3}){3}$/.test(url.hostname) ||
        !/^[a-z0-9.-]+$/i.test(url.hostname)) return undefined;
    if (!/^https?:\/\//i.test(address) && (url.pathname !== '/' || url.search || url.hash)) return undefined;
    return url.href;
  } catch {
    return undefined;
  }
}

function HostAddress({ address }: { address: string }) {
  const href = hostWebsiteUrl(address);
  return href ? (
    <a className="host-address-text" href={href} target="_blank" rel="noopener noreferrer" title={address}>{address}</a>
  ) : (
    <span className="host-address-text" title={address}>{address}</span>
  );
}

function hostDropDestination(keys: string[], { from, to, after }: PointerRowDrop<string>) {
  const source = keys.indexOf(from);
  const slot = keys.indexOf(to) + (after ? 1 : 0);
  return slot - (source < slot ? 1 : 0);
}

export default function HostList(props: HostListProps) {
  const { t } = useTranslation();
  const {
    hosts,
    inboundOptions,
    loading,
    selectedGroupIds,
    onSelectionChange,
    onAdd,
    onEdit,
    onDelete,
    onToggleEnable,
    onMove,
    onReorder,
    reordering,
    onBulkEnable,
    onBulkDelete,
  } = props;

  const inboundsMap = useMemo(() => {
    const map = new Map<number, InboundOption>();
    for (const ib of inboundOptions) map.set(ib.id, ib);
    return map;
  }, [inboundOptions]);

  const sorted = useMemo(() => sortHosts(hosts), [hosts]);
  const tableRef = useRef<HTMLDivElement>(null);
  const keys = sorted.map((h) => h.groupId);
  const { drag, onPointerDown: onHandlePointerDown } = usePointerRowReorder({
    containerRef: tableRef,
    getRowKey: (row) => keys.find((key) => key === row.dataset.rowKey) ?? null,
    disabled: reordering || loading,
    isNoop: (drop) => keys.indexOf(drop.from) === hostDropDestination(keys, drop),
    onDrop: (drop) => {
      const ids = [...keys];
      const destination = hostDropDestination(keys, drop);
      ids.splice(ids.indexOf(drop.from), 1);
      ids.splice(destination, 0, drop.from);
      onReorder(ids);
    },
  });

  const selected = new Set(selectedGroupIds);
  const allSelected = keys.length > 0 && keys.every((key) => selected.has(key));

  function inboundChip(id: number) {
    const ib = inboundsMap.get(id);
    const label = ib ? ib.remark || ib.tag || `#${id}` : `#${id}`;
    const proto = (ib?.protocol || '').toLowerCase();
    return <Tag key={id} color={INBOUND_PROTOCOL_COLORS[proto] ?? 'default'} className="host-protocol-chip" title={label}>{label}</Tag>;
  }

  const toolbar = (
    <div className="card-toolbar">
      {selectedGroupIds.length === 0 ? (
        <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>
          {t('pages.hosts.addHost')}
        </Button>
      ) : (
        <>
          <Tag
            color="blue"
            closable
            onClose={() => onSelectionChange([])}
            style={{ marginInlineEnd: 0, padding: '4px 8px', fontSize: 13 }}
          >
            {t('pages.hosts.selectedCount', { count: selectedGroupIds.length })}
          </Tag>
          <Button onClick={() => onBulkEnable(true)}>{t('pages.hosts.bulkEnable')}</Button>
          <Button onClick={() => onBulkEnable(false)}>{t('pages.hosts.bulkDisable')}</Button>
          <Button danger icon={<DeleteOutlined aria-hidden />} onClick={onBulkDelete}>
            {t('pages.hosts.bulkDelete')}
          </Button>
        </>
      )}
    </div>
  );

  return (
    <div className="hosts-card" ref={tableRef}>
      <div className="host-toolbar-row">
        {toolbar}
      </div>
      <Spin spinning={!!loading}>
        <div className="host-scroll">
        <div className="host-rows">
          <div className="host-column-header">
            <Checkbox aria-label={t('selectAll', { defaultValue: 'Select all' })}
              checked={allSelected} indeterminate={!allSelected && keys.some((key) => selected.has(key))}
              disabled={!keys.length} onChange={(event) => onSelectionChange(event.target.checked ? keys : [])} />
            <span>{t('pages.hosts.fields.actions')}</span>
            <span>{t('pages.nodes.enable')}</span>
            <span className="host-name-header">{t('pages.hosts.fields.displayName')}</span>
            <span>{t('pages.hosts.fields.address')}</span>
            <span>{t('pages.inbounds.protocol')}</span>
          </div>
          {sorted.map((h, idx) => {
            const ids = h.inboundIds || [];
            const name = h.remark || h.groupId;
            const { flag, name: displayName } = nodeIdentity(name);
            const explicitAddresses = (h.hosts || []).map((address) => address.trim()).filter(Boolean);
            // Prefer actual configured host addresses; when inherited, show only
            // known addresses of the inbounds' hosting nodes, never guessed domains.
            const addresses = [...new Set(explicitAddresses.length ? explicitAddresses :
              ids.map((id) => inboundsMap.get(id)?.nodeAddress?.trim() || '').filter(Boolean))];
            const addressText = addresses.join(', ');
            return (
              <div
                key={h.groupId}
                data-row-key={h.groupId}
                className={[
                  'host-row',
                  drag?.from === h.groupId ? 'host-dragging' : '',
                  drag?.to === h.groupId ? (drag.after ? 'host-drop-after' : 'host-drop-before') : '',
                ].join(' ')}
              >
                <Checkbox aria-label={name} checked={selected.has(h.groupId)}
                  onChange={(event) => onSelectionChange(event.target.checked
                    ? [...selectedGroupIds, h.groupId] : selectedGroupIds.filter((key) => key !== h.groupId))} />
                <div className="host-row-actions wpo-row-actions">
                  <Tooltip title={t('pages.hosts.dragToReorder', { name }) + ' · ↑ / ↓'}>
                    <Button size="small" type="text" className="host-drag-handle"
                      icon={<HolderOutlined aria-hidden />} aria-label={t('pages.hosts.dragToReorder', { name })}
                      disabled={reordering || loading} onPointerDown={(event) => onHandlePointerDown(h.groupId, event)}
                      onKeyDown={(event) => {
                        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
                          event.preventDefault();
                          if (event.key === 'ArrowUp' && idx > 0) onMove(h, 'up');
                          if (event.key === 'ArrowDown' && idx < sorted.length - 1) onMove(h, 'down');
                        }
                      }} />
                  </Tooltip>
                  <Tooltip title={t('pages.hosts.moveUp')}><Button size="small" type="text" icon={<ArrowUpOutlined aria-hidden />} aria-label={t('pages.hosts.moveUp')} disabled={reordering || loading || idx === 0} onClick={() => onMove(h, 'up')} /></Tooltip>
                  <Tooltip title={t('pages.hosts.moveDown')}><Button size="small" type="text" icon={<ArrowDownOutlined aria-hidden />} aria-label={t('pages.hosts.moveDown')} disabled={reordering || loading || idx === sorted.length - 1} onClick={() => onMove(h, 'down')} /></Tooltip>
                  <Tooltip title={t('edit')}><Button size="small" type="text" icon={<EditOutlined aria-hidden />} aria-label={t('edit')} onClick={() => onEdit(h)} /></Tooltip>
                  <Tooltip title={t('delete')}><Button size="small" type="text" danger icon={<DeleteOutlined aria-hidden />} aria-label={t('delete')} onClick={() => onDelete(h)} /></Tooltip>
                </div>
                <div className="host-enable">
                  <Tooltip title={t('pages.hosts.fields.enable')}>
                    <Switch size="small" checked={!h.isDisabled} aria-label={t('pages.hosts.fields.enable')} onChange={(next) => onToggleEnable(h, next)} />
                  </Tooltip>
                </div>
                <span className="host-remark" title={name}>
                  {flag && <span className="wpo-country-flag" aria-hidden>{flag}</span>}
                  <span className="host-remark-text">{displayName}</span>
                </span>
                <span className="host-address" title={addressText || undefined}>
                  {addresses.length ? <HostAddress address={addresses[0]} /> : <span className="host-muted">—</span>}
                  {addresses.length > 1 && (
                    <Popover trigger="click" placement="bottom" content={
                      <div className="host-extra-addresses">
                        {addresses.slice(1).map((address) => <HostAddress key={address} address={address} />)}
                      </div>
                    }>
                      <button type="button" className="host-address-more" aria-label={addresses.slice(1).join(', ')}>+{addresses.length - 1}</button>
                    </Popover>
                  )}
                </span>
                <div className="host-protocols">
                  {ids.length ? inboundChip(ids[0]) : <span className="host-muted">—</span>}
                  {ids.length > 1 && (
                    <Popover trigger="click" placement="bottomRight" content={<div className="host-extra-protocols">{ids.slice(1).map(inboundChip)}</div>}>
                      <Button type="text" size="small" aria-label={t('pages.hosts.fields.inbound') + ' +' + (ids.length - 1)}>+{ids.length - 1}</Button>
                    </Popover>
                  )}
                </div>
              </div>
            );
          })}
          {!sorted.length && <div className="host-empty"><GlobalOutlined aria-hidden /><span>{t('noData')}</span></div>}
        </div>
        </div>
      </Spin>
    </div>
  );
}
