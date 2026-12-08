import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Status } from '@/models/status';
import SystemStrip from '@/pages/index/SystemStrip';
import { renderWithProviders } from './test-utils';

describe('Dashboard public IP display', () => {
  it('renders available IPv4 and IPv6 immediately without a visibility control', () => {
    const { container } = renderWithProviders(<SystemStrip status={new Status({
      publicIP: { ipv4: '192.0.2.10', ipv6: '2001:db8::1' },
    })} />);
    expect(screen.getByText('192.0.2.10')).not.toBeNull();
    expect(screen.getByText('2001:db8::1')).not.toBeNull();
    expect(container.querySelector('.ip-toggle-icon')).toBeNull();
    expect(container.querySelector('.ip-hidden')).toBeNull();
  });

  it.each(['N/A', 'NA', 'n/a', '', 0])('omits unavailable address %s', (missing) => {
    const { container } = renderWithProviders(<SystemStrip status={new Status({
      publicIP: { ipv4: '192.0.2.10', ipv6: missing },
    })} />);
    expect(container.querySelector('.ov-ip')?.textContent).toBe('192.0.2.10');
  });
});
