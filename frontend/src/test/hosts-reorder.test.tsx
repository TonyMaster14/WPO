import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import HostsPage from '@/pages/hosts/HostsPage';
import { HttpUtil, Msg } from '@/utils';
import { renderWithProviders } from './test-utils';
import { installPointerEvents, pointAt } from './pointer-events';

vi.mock('@/layouts/AppSidebar', () => ({ default: () => null }));
vi.mock('@/pages/hosts/HostFormModal', () => ({ default: () => null }));

const initial = [
  { groupId: 'a', remark: 'Host A', sortOrder: 0, inboundIds: [5], hosts: ['a.example.com'] },
  { groupId: 'b', remark: 'Host B', sortOrder: 1, inboundIds: [20], hosts: ['b.example.com'] },
  { groupId: 'c', remark: 'Host C', sortOrder: 2, inboundIds: [5, 20], hosts: ['c.example.com'] },
];

function rowOrder() {
  return [...document.querySelectorAll('[data-row-key]')].map((row) =>
    row.getAttribute('data-row-key'),
  );
}

async function openHosts() {
  const view = renderWithProviders(
    <MemoryRouter>
      <HostsPage />
    </MemoryRouter>,
  );
  await screen.findByText('Host A');
  return view;
}

function drag(from: string, to: string, after = false, cancel = false) {
  const target = document.querySelector(`[data-row-key="${to}"]`);
  if (!target) throw new Error('missing drop row');
  pointAt(target);
  fireEvent.pointerDown(
    screen.getByRole('button', { name: `Drag to reorder Host ${from.toUpperCase()}` }),
    { button: 0, pointerId: 1, clientY: 0 },
  );
  fireEvent.pointerMove(document, { pointerId: 1, clientX: 10, clientY: after ? 48 : 32 });
  fireEvent[cancel ? 'pointerCancel' : 'pointerUp'](document, {
    pointerId: 1,
    clientX: 10,
    clientY: after ? 48 : 32,
  });
}

describe('Hosts page reordering', () => {
  afterEach(() => vi.unstubAllGlobals());
  beforeEach(() => {
    installPointerEvents();
    let stored = initial.map((h) => ({ ...h }));
    vi.spyOn(HttpUtil, 'get').mockImplementation(
      async (url) => new Msg(true, '', url.includes('/hosts/list') ? stored : []),
    );
    vi.spyOn(HttpUtil, 'post').mockImplementation(async (url, body) => {
      if (url === '/panel/api/hosts/reorder') {
        const ids = (body as { ids: string[] }).ids;
        stored = ids.map((id, sortOrder) => ({
          ...stored.find((h) => h.groupId === id)!,
          sortOrder,
        }));
      }
      return new Msg(true, '', {});
    });
  });

  it('renders compact cards with actual host addresses and unchanged summary counts', async () => {
    const { container } = await openHosts();
    expect(container.querySelectorAll('.host-row')).toHaveLength(3);
    expect(container.querySelector('table')).toBeNull();
    const domain = screen.getByRole('link', { name: 'a.example.com' });
    expect(domain.getAttribute('href')).toBe('https://a.example.com/');
    expect(domain.getAttribute('target')).toBe('_blank');
    expect(domain.getAttribute('rel')).toBe('noopener noreferrer');
    expect(screen.getByRole('link', { name: 'b.example.com' }).getAttribute('href')).toBe('https://b.example.com/');
    const row = container.querySelector('[data-row-key="a"]');
    expect(row?.querySelector('.host-remark')?.nextElementSibling?.classList.contains('host-address')).toBe(true);
    expect(row?.lastElementChild?.classList.contains('host-protocols')).toBe(true);
    expect([...container.querySelectorAll('.host-summary-count')].map((el) => el.textContent)).toEqual(['03', '03', '00']);
  });

  it('shows inherited node addresses only when no explicit host address exists', async () => {
    const hosts = [
      { ...initial[0], remark: 'Москва', hosts: ['override.example.com', 'other.example.com'] },
      { ...initial[1], remark: 'Финляндия', hosts: [] },
      { ...initial[2], hosts: [] },
    ];
    vi.spyOn(HttpUtil, 'get').mockImplementation(async (url) => new Msg(true, '', url.includes('/hosts/list') ? hosts : url.includes('/inbounds/options') ? [
      { id: 5, remark: 'VLESS Reality', protocol: 'vless', nodeAddress: 'msk.example.com' },
      { id: 20, remark: 'VLESS Reality', protocol: 'vless', nodeAddress: 'fin.example.com' },
    ] : []));
    const { container } = renderWithProviders(<MemoryRouter><HostsPage /></MemoryRouter>);
    await screen.findByText('override.example.com');
    await waitFor(() => {
      const rowA = container.querySelector('[data-row-key="a"]');
      const rowB = container.querySelector('[data-row-key="b"]');
      expect(rowA?.querySelector('.host-remark')?.textContent).toContain('🇷🇺');
      expect(rowB?.querySelector('.host-remark')?.textContent).toContain('🇫🇮');
      expect(rowA?.querySelector('.host-address')?.getAttribute('title')).toBe('override.example.com, other.example.com');
      expect(rowB?.querySelector('.host-address')?.textContent).toBe('fin.example.com');
      expect(rowB?.querySelector('.host-protocol-chip')?.textContent).toBe('VLESS Reality');
      expect(screen.getByRole('link', { name: 'override.example.com' }).getAttribute('href')).toBe('https://override.example.com/');
      expect(screen.getByRole('link', { name: 'fin.example.com' }).getAttribute('href')).toBe('https://fin.example.com/');
    });
    fireEvent.click(screen.getByRole('button', { name: 'other.example.com' }));
    expect((await screen.findByRole('link', { name: 'other.example.com' })).getAttribute('href')).toBe('https://other.example.com/');
  });

  it('keeps unsupported host address values as non-clickable text', async () => {
    const hosts = [{ ...initial[0], hosts: ['javascript:alert(1)'] }];
    vi.spyOn(HttpUtil, 'get').mockImplementation(async (url) => new Msg(true, '', url.includes('/hosts/list') ? hosts : []));
    await openHosts();
    expect(screen.getByText('javascript:alert(1)').tagName).toBe('SPAN');
    expect(screen.queryByRole('link', { name: 'javascript:alert(1)' })).toBeNull();
  });

  it('persists one cross-inbound reorder on drop and reloads the saved order', async () => {
    await openHosts();
    drag('b', 'a');
    await waitFor(() =>
      expect(HttpUtil.post).toHaveBeenCalledExactlyOnceWith(
        '/panel/api/hosts/reorder',
        { ids: ['b', 'a', 'c'] },
        { headers: { 'Content-Type': 'application/json' } },
      ),
    );
    await waitFor(() => expect(rowOrder()).toEqual(['b', 'a', 'c']));
  });

  it('does not persist a no-op drop or a cancelled pointer', async () => {
    await openHosts();
    drag('a', 'a');
    drag('a', 'b');
    drag('b', 'a', true);
    drag('b', 'a', false, true);
    expect(HttpUtil.post).not.toHaveBeenCalled();
    expect(rowOrder()).toEqual(['a', 'b', 'c']);
  });

  it.each([
    [false, ['b', 'a', 'c']],
    [true, ['b', 'c', 'a']],
  ])('inserts before/after the target (after=%s)', async (after, expected) => {
    await openHosts();
    drag('a', 'c', after);
    await waitFor(() => expect(rowOrder()).toEqual(expected));
    await waitFor(() =>
      expect(HttpUtil.post).toHaveBeenCalledExactlyOnceWith(
        '/panel/api/hosts/reorder',
        { ids: expected },
        { headers: { 'Content-Type': 'application/json' } },
      ),
    );
  });

  it('persists a touch drag in the mobile RTL cards', async () => {
    const nativeMatchMedia = window.matchMedia;
    vi.spyOn(window, 'matchMedia').mockImplementation((query) => ({
      ...nativeMatchMedia(query),
      matches: query === '(max-width: 768px)',
    }));
    const { container } = await openHosts();
    container.dir = 'rtl';
    pointAt(document.querySelector('[data-row-key="a"]'));
    const event = { pointerId: 4, button: 0, pointerType: 'touch', clientX: 10, clientY: 32 };
    fireEvent.pointerDown(screen.getByRole('button', { name: 'Drag to reorder Host B' }), {
      ...event,
      clientY: 0,
    });
    fireEvent.pointerMove(document, event);
    fireEvent.pointerUp(document, event);
    await waitFor(() => expect(rowOrder()).toEqual(['b', 'a', 'c']));
    await waitFor(() => expect(HttpUtil.post).toHaveBeenCalledTimes(1));
  });

  it('cancels an active drag on unmount', async () => {
    const view = await openHosts();
    fireEvent.pointerDown(screen.getByRole('button', { name: 'Drag to reorder Host A' }), {
      pointerId: 1,
      button: 0,
      clientY: 0,
    });
    view.unmount();
    fireEvent.pointerMove(document, { pointerId: 1, clientY: 40, clientX: 10 });
    fireEvent.pointerUp(document, { pointerId: 1 });
    expect(HttpUtil.post).not.toHaveBeenCalled();
  });

  it('restores the visible order after failed persistence', async () => {
    vi.spyOn(HttpUtil, 'post').mockResolvedValue(new Msg(false, 'Cannot save order'));
    await openHosts();
    drag('a', 'c', true);
    await screen.findByText('Cannot save order');
    expect(rowOrder()).toEqual(['a', 'b', 'c']);
  });

  it('prevents overlapping reorders while a save is pending', async () => {
    let finish: ((result: Msg<unknown>) => void) | undefined;
    vi.spyOn(HttpUtil, 'post').mockImplementation(
      () =>
        new Promise<Msg<unknown>>((resolve) => {
          finish = resolve;
        }),
    );
    await openHosts();
    drag('b', 'a');
    await waitFor(() => expect(HttpUtil.post).toHaveBeenCalledTimes(1));
    expect(
      (screen.getByRole('button', { name: 'Drag to reorder Host C' }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    drag('c', 'a');
    expect(HttpUtil.post).toHaveBeenCalledTimes(1);
    await act(async () => {
      finish?.(new Msg(false, 'Cannot save order'));
    });
    expect(rowOrder()).toEqual(['a', 'b', 'c']);
  });

  it('keeps keyboard reordering and row actions separate from dragging', async () => {
    await openHosts();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Drag to reorder Host A' }), { key: 'ArrowDown' });
    await waitFor(() => expect(rowOrder()).toEqual(['b', 'a', 'c']));
    expect(HttpUtil.post).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getAllByRole('button', { name: 'Edit' })[0]);
    fireEvent.click(screen.getAllByRole('checkbox')[1]);
    expect(HttpUtil.post).toHaveBeenCalledTimes(1);
  });
});
