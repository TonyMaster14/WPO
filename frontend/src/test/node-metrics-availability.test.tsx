import { fireEvent, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import NodeList from '@/pages/nodes/NodeList';
import { NodeRecordSchema } from '@/schemas/node';
import { isNodeOffline } from '@/api/queries/useNodesQuery';
import { renderWithProviders } from './test-utils';
const noop = () => {};

describe('node metric availability', () => {
  it.each([false, true])(
    'does not present unavailable CPU as measured zero (mobile=%s)',
    (isMobile) => {
      const node = NodeRecordSchema.parse({
        id: 1,
        name: 'edge',
        status: 'online',
        enable: true,
        cpuPct: 0,
        memPct: 44.4,
        uptimeSecs: 0,
        unavailableMetrics: ['cpu', 'uptime'],
      });
      renderWithProviders(
        <NodeList
          nodes={[node]}
          isMobile={isMobile}
          selectedIds={[]}
          onSelectionChange={noop}
          onAdd={noop}
          onMtls={noop}
          onEdit={noop}
          onDelete={noop}
          onProbe={noop}
          onToggleEnable={noop}
          onUpdateNode={noop}
          onUpdateSelected={noop}
        />,
      );
      expect(screen.queryByText('0.0%')).toBeNull();
      expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
    },
  );
  it('keeps a measured zero CPU and an unprobed uptime apart', () => {
    const node = NodeRecordSchema.parse({
      id: 1,
      name: 'edge',
      status: 'online',
      enable: true,
      cpuPct: 0,
      memPct: 44.4,
      uptimeSecs: 0,
    });
    renderWithProviders(
      <NodeList
        nodes={[node]}
        selectedIds={[]}
        onSelectionChange={noop}
        onAdd={noop}
        onMtls={noop}
        onEdit={noop}
        onDelete={noop}
        onProbe={noop}
        onToggleEnable={noop}
        onUpdateNode={noop}
        onUpdateSelected={noop}
      />,
    );
    expect(screen.getByText('0.0%')).not.toBeNull();
    const uptime = screen.getAllByText('Uptime').map((el) => el.closest('.node-metric')).find(Boolean)! as HTMLElement;
    expect(within(uptime).getByText('-')).not.toBeNull();
    expect(screen.queryByRole('table')).toBeNull();
    const cpu = screen.getByText('0.0%').closest('.node-metric');
    const memory = screen.getByText('44.4%').closest('.node-metric');
    expect(cpu?.getAttribute('data-metric')).toBe('cpu');
    expect(memory?.getAttribute('data-metric')).toBe('mem');
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(document.querySelector('.node-column-header')).not.toBeNull();
  });
});

describe('administratively disabled nodes', () => {
  it('counts disabled nodes offline regardless of last probe, but excludes installation stages', () => {
    expect(isNodeOffline({ id: 1, enable: false, status: 'online' })).toBe(true);
    expect(isNodeOffline({ id: 2, enable: true, status: 'offline' })).toBe(true);
    expect(isNodeOffline({ id: 3, enable: true, status: 'online' })).toBe(false);
    expect(isNodeOffline({ id: 4, enable: false, status: 'installing', installationPending: true })).toBe(false);
  });

  it('does not render a green online indicator or stale live metrics when disabled', () => {
    const node = { id: 1, name: 'edge', status: 'online', enable: false, cpuPct: 12.3, memPct: 45.6, latencyMs: 99 };
    const props = { onAdd: noop, onMtls: noop, onEdit: noop, onDelete: noop, onProbe: noop, onToggleEnable: noop };
    function Harness() {
      const [enable, setEnable] = useState(false);
      return <NodeList nodes={[{ ...node, enable }]} {...props} onToggleEnable={(_, next) => setEnable(next)} />;
    }
    renderWithProviders(<Harness />);
    const row = screen.getByText('edge').closest('article')!;
    expect(within(row).getByText('Disabled')).toBeTruthy();
    expect(row.querySelector('.online-dot')).toBeNull();
    expect(within(row).queryByText('12.3%')).toBeNull();
    expect(within(row).queryByText('99 ms')).toBeNull();
    fireEvent.click(within(row).getByRole('switch'));
    const enabledRow = screen.getByText('edge').closest('article')!;
    expect(enabledRow.querySelector('.online-dot')).not.toBeNull();
    expect(within(enabledRow).getByText('Online')).toBeTruthy();
  });
});
