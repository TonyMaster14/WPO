import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import NodeList from '@/pages/nodes/NodeList';
import { NodeRecordSchema } from '@/schemas/node';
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
