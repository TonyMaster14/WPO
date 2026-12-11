import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, afterAll, describe, expect, it, vi } from 'vitest';
import type { ComponentType } from 'react';
import { ClipboardManager, LanguageManager } from '@/utils';

const url = 'https://sub.example.com/sub/sapphire-demo';
let Page: ComponentType;
beforeAll(async () => {
  vi.spyOn(LanguageManager, 'getLanguage').mockReturnValue('en-US');
  window.__SUB_PAGE_DATA__ = {
    sId: 'sapphire-demo', enabled: true, subTitle: '🌍 Global VPN', subUrl: url,
    totalByte: 1024 ** 3, downloadByte: 601 * 1024 ** 2, uploadByte: 101 * 1024 ** 2,
    deviceSummary: { limit: 3, registered: 1, devices: [{ model: 'MacBook', os: 'macOS', app: 'Happ', appVersion: '6.5.0', lastSeen: Date.now() - 180000 }] },
  };
  Page = (await import('@/pages/sub/SubPage')).default;
});
afterAll(() => {
  delete window.__SUB_PAGE_DATA__;
  vi.restoreAllMocks();
});

describe('Sapphire personal page', () => {
  it('renders the actual profile title, traffic and private device data', () => {
    render(<Page />);
    expect(screen.getByRole('heading', { name: '🌍 Global VPN' })).toBeTruthy();
    expect(screen.getByText('702 MB')).toBeTruthy();
    expect(screen.getByText('MacBook')).toBeTruthy();
    expect(screen.getByText('macOS · Happ · 6.5.0')).toBeTruthy();
    expect(screen.queryByText(/% of limit/)).toBeNull();
  });
  it('keeps the four traffic tiles compact with shared units and date-only expiry', () => {
    const fixture = window.__SUB_PAGE_DATA__!;
    const original = { ...fixture };
    try {
      Object.assign(fixture, { totalByte: 0, expire: new Date(2099, 11, 31, 21, 48).getTime() / 1000 });
      const { container } = render(<Page />);
      const tiles = container.querySelectorAll('.sapphire-traffic-stats .sapphire-stat');
      expect(tiles.length).toBe(4);
      expect(tiles[0].textContent).toContain('∞ Unlimited');
      expect(tiles[2].querySelector('strong')?.textContent).toBe('12/31/2099');
      expect(tiles[3].querySelector('strong')?.textContent).toBe('601 / 101 MB');
      expect(container.querySelector('.sapphire-actions .anticon-copy')).toBeTruthy();
      expect(container.querySelector('.sapphire-actions .anticon-qrcode')).toBeTruthy();
      expect(container.querySelectorAll('.sapphire-panel:not(.sapphire-traffic) .sapphire-stat').length).toBe(2);
    } finally { Object.assign(fixture, original); delete fixture.expire; }
  });
  it('switches client and platform and uses the selected official download', () => {
    render(<Page />);
    fireEvent.click(screen.getByRole('button', { name: 'INCY' }));
    expect(screen.getByRole('button', { name: 'INCY' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: /Android TV/ }));
    expect(screen.getByRole('link', { name: /Google Play/ }).getAttribute('href')).toContain('llc.itdev.incy');
    expect(screen.getByRole('button', { name: /Show QR code/ })).toBeTruthy();
  });
  it('copies the real URL, not a demo, and reveals QR independently', async () => {
    const copy = vi.spyOn(ClipboardManager, 'copyText').mockResolvedValue(true);
    const { container } = render(<Page />);
    fireEvent.click(screen.getByRole('button', { name: /Copy link/ }));
    await waitFor(() => expect(screen.getByText('Link copied')).toBeTruthy());
    expect(copy).toHaveBeenCalledWith(url + '?view=raw');
    const qr = screen.getByRole('button', { name: /QR code/ });
    fireEvent.click(qr);
    expect(qr.getAttribute('aria-expanded')).toBe('true');
    expect(container.querySelector('.sapphire-qr-frame svg')).toBeTruthy();
    fireEvent.click(qr);
    expect(qr.getAttribute('aria-expanded')).toBe('false');
    copy.mockRestore();
  });
  it('copies explicit JSON and standard subscription URLs, preserving the raw view', async () => {
    const fixture=window.__SUB_PAGE_DATA__!;
    fixture.subJsonUrl=url+'?format=json';
    fixture.subLinksUrl=url+'?format=links';
    const copy=vi.spyOn(ClipboardManager,'copyText').mockResolvedValue(true);
    try {
      render(<Page/>);
      fireEvent.click(screen.getByRole('button',{name:'JSON'}));
      fireEvent.click(screen.getByRole('button',{name:/Copy link/}));
      await waitFor(()=>expect(copy).toHaveBeenLastCalledWith(url+'?format=json&view=raw'));
      fireEvent.click(screen.getByRole('button',{name:'Standard'}));
      fireEvent.click(screen.getByRole('button',{name:/Copy link/}));
      await waitFor(()=>expect(copy).toHaveBeenLastCalledWith(url+'?format=links&view=raw'));
    } finally {copy.mockRestore();delete fixture.subJsonUrl;delete fixture.subLinksUrl;}
  });
  it('never reports successful copying when the clipboard fails', async () => {
    const copy = vi.spyOn(ClipboardManager, 'copyText').mockResolvedValue(false);
    render(<Page />);
    fireEvent.click(screen.getByRole('button', { name: /Copy link/ }));
    await waitFor(() => expect(screen.getByText('Copy failed')).toBeTruthy());
    expect(screen.queryByText('Link copied')).toBeNull();
    copy.mockRestore();
  });
});
