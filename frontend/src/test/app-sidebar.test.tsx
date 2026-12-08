import { act, fireEvent, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, expect, test, vi } from 'vitest';

import AppSidebar from '@/layouts/AppSidebar';
import { renderWithProviders } from './test-utils';

vi.mock('@/api/queries/useAllSettings', () => ({
  useAllSettings: () => ({ allSetting: {} }),
}));

afterEach(() => {
  localStorage.clear();
});

// rc-menu registers its items in a microtask after render; settle it inside act().
async function renderSidebar(path = '/') {
  const view = renderWithProviders(
    <MemoryRouter initialEntries={[path]}>
      <AppSidebar />
    </MemoryRouter>,
  );
  await act(async () => {});
  return view;
}

test('keeps the sidebar expanded after pinning it from the header and restores the choice', async () => {
  localStorage.setItem('sidebar-pinned', 'false');
  const first = await renderSidebar();
  const sidebar = first.container.querySelector('.ant-layout-sider');
  const sidebarRoot = first.container.querySelector('.ant-sidebar');

  expect(sidebar?.classList.contains('ant-layout-sider-collapsed')).toBe(true);

  fireEvent.mouseEnter(sidebarRoot!);

  const pinButton = screen.getByRole('button', { name: 'Pin sidebar' });
  expect(pinButton.closest('.brand-actions')).not.toBeNull();

  fireEvent.click(pinButton);
  fireEvent.mouseLeave(sidebarRoot!);

  expect(sidebar?.classList.contains('ant-layout-sider-collapsed')).toBe(false);
  expect(sidebarRoot?.getAttribute('style')).toContain('--sider-rail: 256px');
  expect(localStorage.getItem('sidebar-pinned')).toBe('true');

  first.unmount();

  const second = await renderSidebar();
  const restoredSidebar = second.container.querySelector('.ant-layout-sider');
  const restoredSidebarRoot = second.container.querySelector('.ant-sidebar');

  expect(restoredSidebar?.classList.contains('ant-layout-sider-collapsed')).toBe(false);
  expect(restoredSidebarRoot?.getAttribute('style')).toContain('--sider-rail: 256px');
  expect(screen.getByRole('button', { name: 'Pin sidebar' })).not.toBeNull();
});

test('returns to the compact rail after unpinning', async () => {
  localStorage.setItem('sidebar-pinned', 'false');
  const view = await renderSidebar();
  const sidebar = view.container.querySelector('.ant-layout-sider');
  const sidebarRoot = view.container.querySelector('.ant-sidebar');

  fireEvent.mouseEnter(sidebarRoot!);
  fireEvent.click(screen.getByRole('button', { name: 'Pin sidebar' }));
  fireEvent.click(screen.getByRole('button', { name: 'Pin sidebar' }));
  fireEvent.mouseLeave(sidebarRoot!);

  expect(sidebar?.classList.contains('ant-layout-sider-collapsed')).toBe(true);
  expect(sidebarRoot?.getAttribute('style')).toContain('--sider-rail: 72px');
  expect(localStorage.getItem('sidebar-pinned')).toBe('false');
});

test.each(['/settings#email', '/xray#routing'])(
  'allows collapsing and reopening the active submenu at %s',
  async (path) => {
    localStorage.setItem('sidebar-pinned', 'true');
    const view = await renderSidebar(path);
    const group = path.split('#')[0];
    // Match the submenu's own rc-menu id, not its selected child, which may
    // be unmounted after collapsing.
    const title = Array.from(view.container.querySelectorAll<HTMLElement>('.sider-nav .ant-menu-submenu-title'))
      .find((el) => el.getAttribute('data-menu-id')?.endsWith(group));
    expect(title).toBeDefined();
    expect(title?.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(title!);
    await act(async () => {});
    expect(title?.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(title!);
    await act(async () => {});
    expect(title?.getAttribute('aria-expanded')).toBe('true');
  },
);

test.each(['/settings#email', '/xray#routing'])(
  'can switch to another tab before collapsing at %s',
  async (path) => {
    localStorage.setItem('sidebar-pinned', 'true');
    const view = await renderSidebar(path);
    const group = path.split('#')[0];
    const next = group === '/settings' ? '/settings#general' : '/xray#basic';
    const title = Array.from(view.container.querySelectorAll<HTMLElement>('.sider-nav .ant-menu-submenu-title'))
      .find((el) => el.getAttribute('data-menu-id')?.endsWith(group));
    const child = view.container.querySelector<HTMLElement>('.sider-nav [data-menu-id$="' + next + '"]');
    expect(child).not.toBeNull();
    fireEvent.click(child!);
    await act(async () => {});
    fireEvent.click(title!);
    await act(async () => {});
    expect(title?.getAttribute('aria-expanded')).toBe('false');
  },
);

test('hides the floating menu control while a dashboard dialog is open', async () => {
  localStorage.setItem('sidebar-pinned', 'false');
  const view = renderWithProviders(
    <MemoryRouter><AppSidebar overlayOpen /></MemoryRouter>,
  );
  await act(async () => {});
  expect(view.container.querySelector('.drawer-handle')).toBeNull();
  const sider = view.container.querySelector('.ant-layout-sider');
  expect(sider?.classList.contains('ant-layout-sider-collapsed')).toBe(true);
  fireEvent.mouseEnter(view.container.querySelector('.ant-sidebar')!);
  expect(sider?.classList.contains('ant-layout-sider-collapsed')).toBe(true);
});

test('keeps panel settings available without a Discord menu entry', async () => {
  localStorage.setItem('sidebar-pinned', 'true');
  const view = await renderSidebar('/settings#general');
  const nav = view.container.querySelector('.sider-nav');
  for (const slug of ['general', 'security', 'telegram', 'email', 'subscription']) {
    expect(nav?.querySelector('[data-menu-id$="/settings#' + slug + '"]')).not.toBeNull();
  }
  expect(nav?.querySelector('[data-menu-id$="/settings#discord"]')).toBeNull();
});
