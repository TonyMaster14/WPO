type InboundChoice = {
  id: number;
  protocol?: string;
  network?: string;
  security?: string;
  nodeId?: number | null;
  remark?: string;
  tag?: string;
};

export type InboundGroup = { label: string; value: number; ids: number[] };

export function groupInboundOptions(rows: InboundChoice[]): InboundGroup[] {
  const groups = new Map<string, InboundGroup>();
  for (const row of rows) {
    const label = row.remark?.trim() || row.tag?.trim() || `#${row.id}`;
    const protocol = row.protocol?.toLowerCase();
    // Only collapse like-named copies of the WPO protocols. Do not mix
    // different transports, security modes or unrelated protocol credentials.
    const groupable = (protocol === 'vless' || protocol === 'hysteria' || protocol === 'hysteria2') && !!row.remark?.trim();
    const key = groupable ? JSON.stringify([protocol, label.toLowerCase(), row.network || '', row.security || '']) : `id:${row.id}`;
    const found = groups.get(key);
    if (found) {
      if (!found.ids.includes(row.id)) found.ids.push(row.id);
    } else {
      groups.set(key, { label, value: row.id, ids: [row.id] });
    }
  }
  return [...groups.values()];
}

// A pre-existing partial selection stays partial when editing another group.
// Newly selected groups expand to the real IDs, never a synthetic ID.
export function groupedInboundValues(groups: InboundGroup[], selected: number[] = []): number[] {
  const ids = new Set(selected);
  const known = new Set(groups.flatMap(g => g.ids));
  return [...groups.filter(g => g.ids.some(id => ids.has(id))).map(g => g.value),
    ...selected.filter(id => !known.has(id))];
}

export function expandInboundValues(groups: InboundGroup[], next: number[], previous: number[] = []): number[] {
  const byValue = new Map(groups.map(g => [g.value, g]));
  const old = new Set(previous);
  return [...new Set(next.flatMap(value => {
    const group = byValue.get(value);
    if (!group) return [value];
    const existing = group.ids.filter(id => old.has(id));
    return existing.length ? existing : group.ids;
  }))];
}
