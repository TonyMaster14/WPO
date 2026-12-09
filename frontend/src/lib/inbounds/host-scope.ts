import { groupInboundOptions, type InboundGroup } from './grouped-options';

type Row = Parameters<typeof groupInboundOptions>[0][number];
export type HostScope = 'all' | 'local' | `node:${number}`;

export function inboundScope(row: Row): HostScope {
  return row.nodeId == null ? 'local' : `node:${row.nodeId}`;
}

export function inferHostScope(rows: Row[], ids: number[]): HostScope {
  if (!ids.length) return 'all';
  const byId = new Map(rows.map(row => [row.id, row]));
  const scopes = new Set(ids.map(id => {
    const row = byId.get(id);
    return row ? inboundScope(row) : 'all';
  }));
  return scopes.size === 1 ? [...scopes][0] : 'all';
}

export function scopedHostGroups(rows: Row[], scope: HostScope): InboundGroup[] {
  return groupInboundOptions(scope === 'all' ? rows : rows.filter(row => inboundScope(row) === scope));
}

// Scope change never silently moves an existing host to a different inbound.
// Retain intersection only; the user explicitly selects any new protocols.
export function restrictHostIds(rows: Row[], ids: number[], scope: HostScope): number[] {
  if (scope === 'all') return ids;
  const allowed = new Set(rows.filter(row => inboundScope(row) === scope).map(row => row.id));
  return ids.filter(id => allowed.has(id));
}

// Preserve partial legacy selections and IDs not currently in the API response.
export function toggleHostGroup(ids: number[], group: InboundGroup): number[] {
  const members = new Set(group.ids);
  return group.ids.some(id => ids.includes(id))
    ? ids.filter(id => !members.has(id))
    : [...new Set([...ids, ...group.ids])];
}
