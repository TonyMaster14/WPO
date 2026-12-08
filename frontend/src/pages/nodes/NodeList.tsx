import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Badge, Button, Popover, Space, Spin, Switch, Tag, Tooltip } from 'antd';
import type { BadgeProps } from 'antd';
import {
  ApartmentOutlined,
  ClusterOutlined,
  DeleteOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  EyeInvisibleOutlined,
  EyeOutlined,
  PlusOutlined,
  PlusCircleOutlined,
  MinusCircleOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
  TeamOutlined,
} from '@ant-design/icons';

import NodeHistoryPanel from './NodeHistoryPanel';
import type { NodeRecord } from '@/api/queries/useNodesQuery';
import './NodeList.css';
import '@/styles/wpo-lists.css';

interface NodeListProps {
  nodes: NodeRecord[];
  ipAddresses?: Record<string, string>;
  loading?: boolean;
  isMobile?: boolean;
  latestVersion?: string;
  selectedIds?: number[];
  onSelectionChange?: (ids: number[]) => void;
  onAdd: () => void;
  onMtls: () => void;
  onEdit: (node: NodeRecord) => void;
  onDelete: (node: NodeRecord) => void;
  onProbe: (node: NodeRecord) => void;
  onToggleEnable: (node: NodeRecord, next: boolean) => void;
  onUpdateNode?: (node: NodeRecord) => void;
  onUpdateSelected?: () => void;
}


interface NodeRow extends NodeRecord {
  url: string;
  key: string | number;
}

function badgeStatus(status?: string): BadgeProps['status'] {
  switch (status) {
    case 'online':
      return 'success';
    case 'offline':
      return 'error';
    default:
      return 'default';
  }
}

interface HealthProps {
  status?: string;
  xrayState?: string;
  xrayError?: string;
}

// Purple: the node's panel API is reachable (status=online) but its Xray core
// has failed or been stopped. Distinct from a normal offline/unknown node.
const XRAY_ERROR_COLOR = '#722ED1';

// True when the panel is online but Xray itself reports error/stop.
function hasXrayProblem(status?: string, xrayState?: string): boolean {
  if (status !== 'online') return false;
  const xs = (xrayState || '').toLowerCase().trim();
  return xs === 'error' || xs === 'stop';
}

// Tooltip text + icon color for the status cell. A real probe error (lastError)
// is a warning and takes precedence; otherwise an Xray-core problem shows purple.
function statusIssue(record: Pick<NodeRecord, 'status' | 'xrayState' | 'xrayError' | 'lastError'>) {
  const tip =
    record.lastError ||
    (hasXrayProblem(record.status, record.xrayState) ? record.xrayError : '') ||
    '';
  const iconColor =
    !record.lastError && hasXrayProblem(record.status, record.xrayState)
      ? XRAY_ERROR_COLOR
      : 'var(--ant-color-warning)';
  return { tip, iconColor };
}

const installationLabels: Record<string, string> = {
  installing: 'Установка', registering: 'Регистрация', installationFailed: 'Ошибка установки',
};
function StatusDot({ status, xrayState }: HealthProps) {
  if (status && installationLabels[status]) return <span className={`installation-dot ${status}`} />;
  if (status === 'online') {
    return hasXrayProblem(status, xrayState) ? (
      <span className="xray-error-dot" />
    ) : (
      <span className="online-dot" />
    );
  }
  return <Badge status={badgeStatus(status)} />;
}

function StatusLabel({ status, xrayState }: HealthProps) {
  const { t } = useTranslation();
  if (status && installationLabels[status]) return <span className={`installation-label ${status}`}>{installationLabels[status]}</span>;
  if (status === 'online') {
    const xs = (xrayState || '').toLowerCase().trim();
    if (xs === 'error' || xs === 'stop') {
      const detail =
        xs === 'error'
          ? t('pages.nodes.statusValues.xrayError')
          : t('pages.nodes.statusValues.xrayStopped');
      return (
        <span style={{ color: XRAY_ERROR_COLOR }}>
          {t('pages.nodes.statusValues.online')} ({detail})
        </span>
      );
    }
    return (
      <span style={{ color: 'var(--ant-color-success)' }}>
        {t('pages.nodes.statusValues.online')}
      </span>
    );
  }
  return <span>{t(`pages.nodes.statusValues.${status || 'unknown'}`)}</span>;
}

function formatPct(p?: number, available = true): string {
  if (!available) return '—';
  if (typeof p !== 'number' || Number.isNaN(p)) return '-';
  return `${p.toFixed(1)}%`;
}

function formatUptime(secs?: number, available = true): string {
  if (!available) return '—';
  if (!secs) return '-';
  const days = Math.floor(secs / 86400);
  const hours = Math.floor((secs % 86400) / 3600);
  if (days > 0) return `${days}d ${hours}h`;
  const mins = Math.floor((secs % 3600) / 60);
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${mins}m`;
}

// Stable per language: the columns memo depends on it, and a fresh function each
// render rebuilt every column, re-rendering all rows on each heartbeat push.
function useRelativeTime() {
  const { t } = useTranslation();
  return useMemo(
    () => (unixSeconds?: number) => {
      if (!unixSeconds) return t('pages.nodes.never');
      const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - unixSeconds));
      if (diffSec < 5) return t('pages.nodes.justNow');
      if (diffSec < 60) return `${diffSec}s`;
      if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m`;
      if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h`;
      return `${Math.floor(diffSec / 86400)}d`;
    },
    [t],
  );
}

// Prefer an explicit flag in the name; otherwise infer only from known location
// words, never from a generic TLD or IP. Unknown names get a neutral server icon.
function nodeIdentity(name?: string) {
  const title = name || '';
  const explicit = title.match(/[\u{1F1E6}-\u{1F1FF}]{2}/u)?.[0];
  if (explicit) return { flag: explicit, name: title.replace(explicit, '').trim() || title };
  const words = title.toLowerCase().split(/[^\p{L}\p{N}]+/u);
  const known: [string, string[]][] = [
    ['🇷🇺', ['russia', 'russian', 'moscow', 'moskow', 'msk', 'novosibirsk', 'nsk', 'россия', 'москва', 'мск', 'новосибирск', 'нск']],
    ['🇫🇮', ['finland', 'finnish', 'helsinki', 'финляндия', 'хельсинки']],
    ['🇩🇪', ['germany', 'frankfurt', 'berlin', 'германия', 'франкфурт', 'берлин']],
    ['🇸🇪', ['sweden', 'stockholm', 'швеция', 'стокгольм']],
    ['🇳🇱', ['netherlands', 'holland', 'amsterdam', 'нидерланды', 'амстердам']],
    ['🇫🇷', ['france', 'paris', 'франция', 'париж']],
    ['🇬🇧', ['london', 'uk', 'англия', 'лондон']],
    ['🇺🇸', ['usa', 'us', 'сша']],
    ['🇪🇪', ['estonia', 'tallinn', 'эстония', 'таллин']],
    ['🇵🇱', ['poland', 'warsaw', 'польша', 'варшава']],
    ['🇳🇴', ['norway', 'oslo', 'норвегия', 'осло']],
    ['🇨🇭', ['switzerland', 'zurich', 'швейцария', 'цюрих']],
  ];
  const flag = known.find(([, aliases]) => words.some((word) => aliases.includes(word)))?.[0];
  return { flag, name: title };
}

export default function NodeList({
  nodes,
  ipAddresses,
  loading = false,
  onAdd,
  onMtls,
  onEdit,
  onDelete,
  onProbe,
  onToggleEnable,
}: NodeListProps) {
  const { t } = useTranslation();
  const relativeTime = useRelativeTime();

  const [showIP, setShowIP] = useState(true);
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());

  // Map a node GUID to its display name so a transitive sub-node can show which
  // parent it is reached through (#4983).
  const nameByGuid = useMemo(() => {
    const m = new Map<string, string>();
    for (const n of nodes) if (n.guid) m.set(n.guid, n.name || n.guid);
    return m;
  }, [nodes]);

  // Order direct nodes first, each immediately followed by its transitive
  // sub-nodes, so the table reads as a parent -> child tree without colliding
  // with the per-row history expander (transitive nodes carry id 0).
  const dataSource = useMemo<NodeRow[]>(() => {
    const toRow = (n: NodeRecord): NodeRow => ({
      ...n,
      url: `${n.scheme}://${n.address}:${n.port}${n.basePath || '/'}`,
      key: n.transitive ? `t-${n.guid || ''}` : n.id,
    });
    const childrenByParent = new Map<string, NodeRecord[]>();
    for (const n of nodes) {
      if (n.transitive && n.parentGuid) {
        const arr = childrenByParent.get(n.parentGuid) || [];
        arr.push(n);
        childrenByParent.set(n.parentGuid, arr);
      }
    }
    const ordered: NodeRow[] = [];
    const added = new Set<string>();
    const push = (n: NodeRecord) => {
      const row = toRow(n);
      ordered.push(row);
      added.add(String(row.key));
    };
    for (const n of nodes) {
      if (n.transitive) continue;
      push(n);
      if (n.guid) for (const child of childrenByParent.get(n.guid) || []) push(child);
    }
    // Transitive nodes whose parent isn't in the list still get shown.
    for (const n of nodes) {
      if (n.transitive && !added.has(`t-${n.guid || ''}`)) push(n);
    }
    return ordered;
  }, [nodes]);

  function toggleExpanded(id: number) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="nodes-list">
      <div className="node-toolbar">
        <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={onAdd}>
          {t('pages.nodes.addNode')}
        </Button>
        <Space wrap>
          <Tooltip title={t('pages.index.toggleIpVisibility')}>
            <Button type="text" size="small" icon={showIP ? <EyeOutlined aria-hidden /> : <EyeInvisibleOutlined aria-hidden />}
              aria-label={t('pages.index.toggleIpVisibility')} aria-pressed={showIP}
              onClick={() => setShowIP((value) => !value)} />
          </Tooltip>
          <Button icon={<SafetyCertificateOutlined aria-hidden />} onClick={onMtls}>
            {t('pages.nodes.mtls.title')}
          </Button>
        </Space>
      </div>
      <Spin spinning={loading}>
        <div className="node-scroll">
        <div className="node-cards">
          <div className="node-column-header" aria-hidden="true">
            {['actions', 'enable', 'name', 'address', 'ipAddress', 'status', 'cpu', 'mem', 'xrayVersion', 'uptime', 'latency'].map((key) => (
              <span key={key}>{t(`pages.nodes.${key}`, key === 'ipAddress' ? { defaultValue: 'IP address' } : {})}</span>
            ))}
            <span>{t('clients')}</span>
            <span>{t('pages.nodes.lastHeartbeat')}</span>
          </div>
          {!dataSource.length && <div className="node-empty"><ClusterOutlined aria-hidden />{t('noData')}</div>}
          {dataSource.map((record) => {
            const identity = nodeIdentity(record.name);
            const pending = !!record.installationPending;
            const address = record.address || '';
            const literalIP = address.includes(':') || /^\d{1,3}(\.\d{1,3}){3}$/.test(address);
            const resolved = ipAddresses?.[address];
            const ip = typeof resolved === 'string' ? resolved : literalIP ? address : '';
            const canManage = !pending && !record.transitive;
            const expanded = canManage && expandedIds.has(record.id);
            const { tip, iconColor } = statusIssue(record);
            const unavailable = (metric: string) => !!record.unavailableMetrics?.includes(metric);
            const metrics = [
              { key: 'cpu', value: formatPct(record.cpuPct, !unavailable('cpu')) },
              { key: 'mem', value: formatPct(record.memPct, !unavailable('mem')) },
              { key: 'xrayVersion', value: record.xrayVersion || '-' },
              { key: 'uptime', value: formatUptime(record.uptimeSecs, !unavailable('uptime')) },
              { key: 'latency', value: record.latencyMs && record.latencyMs > 0 ? `${record.latencyMs} ms` : '-' },
            ];
            const clientMetrics = [
              { key: 'clientsAssigned', value: record.clientCount || 0, color: 'neutral' },
              { key: 'clientsActive', value: record.activeCount || 0, color: 'green' },
              { key: 'clientsOnline', value: record.onlineCount || 0, color: 'blue' },
              { key: 'clientsDisabled', value: record.disabledCount || 0, color: 'neutral' },
              { key: 'clientsDepleted', value: record.depletedCount || 0, color: 'red' },
            ];
            return (
              <article key={record.key} data-row-key={record.key} className={`node-card${record.transitive ? ' node-sub-card' : ''}`}>
                <div className="node-row">
                  <div className="node-actions wpo-row-actions">
                    {canManage && (
                      <Button type="text" size="small" className={`node-expand${expanded ? ' is-expanded' : ''}`}
                        icon={expanded ? <MinusCircleOutlined aria-hidden /> : <PlusCircleOutlined aria-hidden />} aria-expanded={expanded}
                        aria-label={record.name || String(record.id)} onClick={() => toggleExpanded(record.id)} />
                    )}
                    {record.transitive ? (
                      <Tooltip title={t('pages.nodes.subNodeTip', { parent: record.parentGuid ? nameByGuid.get(record.parentGuid) || '-' : '-' })}>
                        <Tag icon={<ApartmentOutlined aria-hidden />}>{t('pages.nodes.subNode')}</Tag>
                      </Tooltip>
                    ) : (
                      <>
                        {!pending && (
                          <>
                            <Tooltip title={t('pages.nodes.probe')}><Button type="text" size="small" icon={<ThunderboltOutlined aria-hidden />} aria-label={t('pages.nodes.probe')} onClick={() => onProbe(record)} /></Tooltip>
                            <Tooltip title={t('edit')}><Button type="text" size="small" icon={<EditOutlined aria-hidden />} aria-label={t('edit')} onClick={() => onEdit(record)} /></Tooltip>
                          </>
                        )}
                        <Tooltip title={t('delete')}><Button type="text" size="small" danger icon={<DeleteOutlined aria-hidden />} aria-label={t('delete')} onClick={() => onDelete(record)} /></Tooltip>
                      </>
                    )}
                  </div>
                  <div className="node-enable">
                    {canManage ? <Switch checked={!!record.enable} size="small" aria-label={t('pages.nodes.enable')} onChange={(v) => onToggleEnable(record, v)} /> : '—'}
                  </div>
                  <div className="node-identity">
                    <span className="node-flag" aria-hidden>{identity.flag || <ClusterOutlined />}</span>
                    <div className="node-identity-text">
                      <span className="node-name" title={identity.name}>{identity.name}</span>
                      {record.remark && <span className="node-remark" title={record.remark}>{record.remark}</span>}
                    </div>
                  </div>
                  <div className="node-address">
                    {address && !literalIP ? (pending ? <span className="node-domain">{address}</span> : (
                      <a href={record.url} target="_blank" rel="noopener noreferrer"
                        className="node-domain" title={address}>{address}</a>
                    )) : '—'}
                  </div>
                  <div className="node-ip">
                    {showIP ? (ip ? <span title={ip}>{ip}</span> : '—') : '••••••'}
                  </div>
                  <div className="node-health">
                    <StatusDot status={record.status} xrayState={record.xrayState} />
                    <StatusLabel status={record.status} xrayState={record.xrayState} />
                    {tip && <Tooltip title={tip}><ExclamationCircleOutlined style={{ color: iconColor }} aria-label={tip} /></Tooltip>}
                  </div>
                  {metrics.map((metric) => (
                    <div className="node-metric" key={metric.key} data-metric={metric.key}>
                      <span className="node-metric-label">{t(`pages.nodes.${metric.key}`)}</span>
                      <span className="node-metric-value">{pending ? '—' : metric.value}</span>
                    </div>
                  ))}
                  <div className="node-metric" data-metric="clients">
                    <span className="node-metric-label">{t('clients')}</span>
                    {pending ? '—' : (
                      <Popover
                        trigger={['hover', 'focus', 'click']}
                        title={t('clients')}
                        content={<div className="node-client-detail">
                          {clientMetrics.map((metric) => (
                            <div key={metric.key} className={`node-client-metric ${metric.color}`}>
                              <span>{t(`pages.nodes.${metric.key}`)}</span>
                              <span className="node-client-number">{metric.value}</span>
                            </div>
                          ))}
                          <small>{t('pages.nodes.clientsAssignedHint')}</small>
                          <small>{t('pages.nodes.clientsOnlineHint')}</small>
                        </div>}
                      >
                        <button type="button" className="node-client-trigger" aria-label={`${t('clients')}: ${record.clientCount || 0}`}>
                          <TeamOutlined aria-hidden /><span>{record.clientCount || 0}</span>
                        </button>
                      </Popover>
                    )}
                  </div>
                  <div className="node-metric" data-metric="lastHeartbeat">
                    <span className="node-metric-label">{t('pages.nodes.lastHeartbeat')}</span>
                    <span className="node-metric-value">{pending ? '—' : relativeTime(record.lastHeartbeat)}</span>
                  </div>
                </div>
                {expanded && <div className="node-history"><NodeHistoryPanel node={record} /></div>}
              </article>
            );
          })}
        </div>
        </div>
      </Spin>
    </div>
  );
}
