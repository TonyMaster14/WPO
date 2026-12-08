import { describe, expect, it, vi } from 'vitest';
import { act } from '@testing-library/react';
import OverviewFitChart from '@/pages/index/OverviewFitChart';
import VitalTile from '@/pages/index/VitalTile';
import SystemStrip from '@/pages/index/SystemStrip';
import ThroughputCard from '@/pages/index/ThroughputCard';
import { Status } from '@/models/status';
import { renderWithProviders } from './test-utils';

// The layout tests check the React gauge and chart placement, not uPlot's
// canvas renderer (the DOM-only test environment has no 2D context).
vi.mock('@/components/viz', () => ({
  Sparkline: ({ data, height }: { data: number[]; height?: number }) => <div data-testid="sparkline" data-points={data.length} data-height={height} />,
}));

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
    expect(container.querySelector('.ov-tile-chart [data-testid="sparkline"]')?.getAttribute('data-points')).toBe('2');
  });

  it('does not present an unavailable reading as zero', () => {
    const { container } = renderWithProviders(<VitalTile {...props} percent={0} available={false} />);
    expect(container.querySelector('.ov-ring-value')?.textContent).toBe('—');
    expect(container.querySelectorAll('.ov-vital-ring circle')).toHaveLength(1);
  });

  it('groups the existing traffic metrics into three header and three footer tiles without replacing the chart', () => {
    const { container } = renderWithProviders(<ThroughputCard
      status={new Status({ netIO: { up: 1024, down: 2048 }, netTraffic: { sent: 4096, recv: 8192 } })}
      up={[1024, 2048]} down={[2048, 4096]} labels={['a', 'b']} isMobile={false}
    />);
    const card = container.querySelector('.ov-throughput-card');
    expect(card?.querySelectorAll('.ov-wide-legend > div')).toHaveLength(3);
    expect(card?.querySelectorAll('.ov-wide-foot > div')).toHaveLength(3);
    expect(card?.querySelectorAll('.ov-wide-legend .ov-legend-num')).toHaveLength(3);
    expect(card?.querySelectorAll('.ov-wide-foot .ov-foot-value')).toHaveLength(3);
    expect(card?.querySelectorAll('.ov-wide-foot .ov-foot-part')).toHaveLength(2);
    expect(card?.querySelector('.ov-wide-chart [data-testid="sparkline"]')?.getAttribute('data-points')).toBe('2');
  });

  it('splits system status into three cards and keeps the address readable', () => {
    const { container } = renderWithProviders(<SystemStrip status={new Status({
      publicIP: { ipv4: '192.0.2.10', ipv6: 'N/A' },
    })} />);
    expect(container.querySelectorAll('.ov-strip-grid > .ov-strip-cell')).toHaveLength(3);
    expect(container.querySelector('.ov-ip')?.textContent).toBe('192.0.2.10');
  });
});

describe('Overview responsive charts', () => {
  it('uses the original minimum and grows or shrinks with the chart slot', () => {
    let notify: ResizeObserverCallback | undefined;
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
      constructor(cb: ResizeObserverCallback) { notify = cb; }
      observe() {}
      disconnect = disconnect;
    });
    try {
      const view = renderWithProviders(<OverviewFitChart minHeight={170} data={[40, 41]} />);
      const slot = view.container.querySelector('.ov-fit-chart')!;
      const chart = view.getByTestId('sparkline');
      expect(chart.getAttribute('data-height')).toBe('170');
      Object.defineProperty(slot, 'clientHeight', { configurable: true, value: 280 });
      act(() => notify?.([], {} as ResizeObserver));
      expect(chart.getAttribute('data-height')).toBe('280');
      Object.defineProperty(slot, 'clientHeight', { configurable: true, value: 100 });
      act(() => notify?.([], {} as ResizeObserver));
      expect(chart.getAttribute('data-height')).toBe('170');
      view.unmount();
      expect(disconnect).toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
