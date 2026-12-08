import { describe, expect, it } from 'vitest';
import VitalTile from '@/pages/index/VitalTile';
import SystemStrip from '@/pages/index/SystemStrip';
import { Status } from '@/models/status';
import { renderWithProviders } from './test-utils';

const props = {
  icon: null,
  label: 'Memory',
  statusColor: '#408bfa',
  detail: '564.48 MB / 961.49 MB',
  footLeft: 'Average 59%',
  footRight: 'Peak 59%',
  data: [50, 58.7],
  isMobile: false,
};

describe('WPO Premium dashboard', () => {
  it.each([0, 8.5, 58.7, 100])('shows %s inside the ring without repeating the resource name', (percent) => {
    const { container } = renderWithProviders(<VitalTile {...props} percent={percent} />);
    expect(container.querySelector('.ov-ring-value')?.textContent).toBe(percent.toFixed(1) + '%');
    expect(container.querySelector('.ov-vital-detail-primary')?.textContent).toBe('564.48 MB');
    expect(container.querySelector('.ov-vital-detail-secondary')?.textContent).toBe('961.49 MB');
    expect(container.querySelectorAll('.ov-vital-ring circle')).toHaveLength(percent === 0 ? 1 : 2);
    expect(container.querySelector('.ov-tile-chart')).not.toBeNull();
  });

  it('does not present an unavailable reading as zero', () => {
    const { container } = renderWithProviders(<VitalTile {...props} percent={0} available={false} />);
    expect(container.querySelector('.ov-ring-value')?.textContent).toBe('—');
    expect(container.querySelectorAll('.ov-vital-ring circle')).toHaveLength(1);
  });

  it('splits system status into three cards and keeps the address readable', () => {
    const { container } = renderWithProviders(<SystemStrip status={new Status({
      publicIP: { ipv4: '192.0.2.10', ipv6: 'N/A' },
    })} />);
    expect(container.querySelectorAll('.ov-strip-grid > .ov-strip-cell')).toHaveLength(3);
    expect(container.querySelector('.ov-ip')?.textContent).toBe('192.0.2.10');
  });
});
