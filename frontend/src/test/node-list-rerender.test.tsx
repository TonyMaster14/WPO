import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import NodeList from '@/pages/nodes/NodeList';
import { renderWithProviders } from './test-utils';

const noop = () => {};

describe('NodeList client attribution', () => {
  it('distinguishes assigned, active and online clients, including explicit zero', () => {
    renderWithProviders(<NodeList nodes={[
      { id: 1, name: 'Finland', clientCount: 1, activeCount: 1, onlineCount: 0 },
      { id: 2, name: 'Moskow', clientCount: 0, activeCount: 0, onlineCount: 1 },
    ]} onAdd={noop} onMtls={noop} onEdit={noop} onDelete={noop} onProbe={noop} onToggleEnable={noop} />);
    const finland = screen.getByText('Finland').closest('article')!;
    const moscow = screen.getByText('Moskow').closest('article')!;
    for (const [card, assigned, active, online] of [[finland, '1', '1', '0'], [moscow, '0', '0', '1']] as const) {
      for (const [label, value] of [['Assigned', assigned], ['Active', active], ['Online now', online]]) {
        const metric = within(card).getByText(label).closest('.node-client-metric')!;
        expect(within(metric as HTMLElement).getByText(value)).not.toBeNull();
      }
    }
  });
});
