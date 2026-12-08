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
      expect(screen.queryByRole('progressbar', { name: 'CPU' })).toBeNull();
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
    const uptime = screen.getByText('Uptime').closest('.node-metric')! as HTMLElement;
    expect(within(uptime).getByText('-')).not.toBeNull();
    expect(screen.queryByRole('table')).toBeNull();
    const cpu = screen.getByRole('progressbar', { name: 'CPU' });
    const memory = screen.getByRole('progressbar', { name: 'Memory' });
    expect(cpu.getAttribute('aria-valuenow')).toBe('0');
    expect(cpu.querySelector('.node-ring-fill')).toBeNull();
    expect(memory.getAttribute('aria-valuenow')).toBe('44.4');
    expect(memory.querySelector('.node-ring-fill')?.getAttribute('stroke-dasharray')).toBe('44.4 100');
    expect(screen.getAllByRole('progressbar')).toHaveLength(2);
  });
});
