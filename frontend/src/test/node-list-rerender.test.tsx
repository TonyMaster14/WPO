import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import NodeList from '@/pages/nodes/NodeList';
import { renderWithProviders } from './test-utils';

const noop = () => {};

describe('NodeList compact cards', () => {
  it('shows flags and domains with a single client count; detail is available on demand', async () => {
    renderWithProviders(<NodeList nodes={[
      { id: 1, name: 'Finland', address: 'fin.example.com', scheme: 'https', port: 443, clientCount: 1, activeCount: 1, onlineCount: 0 },
      { id: 2, name: 'Moskow', address: 'msk.example.com', scheme: 'https', port: 443, clientCount: 0, activeCount: 0, onlineCount: 1 },
      { id: 3, name: 'edge', address: 'edge.example.com' },
    ]} onAdd={noop} onMtls={noop} onEdit={noop} onDelete={noop} onProbe={noop} onToggleEnable={noop} />);
    const finland = screen.getByText('Finland').closest('article')!;
    const moscow = screen.getByText('Moskow').closest('article')!;
    const edge = screen.getByText('edge').closest('article')!;
    expect(finland.querySelector('.node-flag')?.textContent).toBe('🇫🇮');
    expect(moscow.querySelector('.node-flag')?.textContent).toBe('🇷🇺');
    expect(edge.querySelector('.node-flag')?.textContent).toBe('');
    expect(within(finland).getByRole('link', { name: 'fin.example.com' })).not.toBeNull();
    expect(within(moscow).getByRole('link', { name: 'msk.example.com' })).not.toBeNull();
    expect(screen.queryByText('Assigned')).toBeNull();
    const count = within(finland).getByRole('button', { name: 'Clients: 1' });
    expect(count.textContent).toBe('1');
    fireEvent.click(count);
    const assigned = await screen.findByText('Assigned');
    expect(within(assigned.closest('.node-client-metric')! as HTMLElement).getByText('1')).not.toBeNull();
    const online = screen.getByText('Online now');
    expect(within(online.closest('.node-client-metric')! as HTMLElement).getByText('0')).not.toBeNull();
  });
});

describe('NodeList IP visibility', () => {
  it('hides only IP addresses and restores them without hiding domains', () => {
    const noop = () => {};
    renderWithProviders(<NodeList
      nodes={[{ id: 1, name: 'edge', address: 'edge.example.com', scheme: 'https', port: 443 }]}
      ipAddresses={{ 'edge.example.com': '192.0.2.10' }}
      onAdd={noop} onMtls={noop} onEdit={noop} onDelete={noop}
      onProbe={noop} onToggleEnable={noop}
    />);
    const toggle = screen.getByRole('button', { name: 'Toggle visibility of the IP' });
    expect(screen.getByText('192.0.2.10')).not.toBeNull();
    fireEvent.click(toggle);
    expect(screen.queryByText('192.0.2.10')).toBeNull();
    expect(screen.getByRole('link', { name: 'edge.example.com' })).not.toBeNull();
    fireEvent.click(toggle);
    expect(screen.getByText('192.0.2.10')).not.toBeNull();
  });
});
