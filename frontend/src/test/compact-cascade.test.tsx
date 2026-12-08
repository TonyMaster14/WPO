import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CascadePage from '@/pages/cascade/CascadePage';
import { PANEL_ROUTES } from '@/routes/panelRoutes';
import { renderWithProviders } from './test-utils';

vi.mock('@/api/queries/useNodesQuery', () => ({
  useNodesQuery: () => ({ nodes: [
    { id: 1, name: 'Moscow', address: 'moscow.example.com', enable: true, status: 'online' },
    { id: 2, name: 'Finland', address: 'finland.example.com', enable: true, status: 'online' },
  ], loading: false }),
}));

describe('Compact cascade in Hosts', () => {
  it('has only the two node selectors and no domain textarea or introductory banner', () => {
    renderWithProviders(<CascadePage />);
    const section = within(screen.getByRole('region', { name: 'Каскад' }));
    expect(section.getAllByRole('combobox')).toHaveLength(2);
    expect(section.queryByRole('textbox')).toBeNull();
    expect(section.queryByRole('alert')).toBeNull();
    expect(section.getByRole('button', { name: 'Применить каскад' }).hasAttribute('disabled')).toBe(true);
  });

  it('keeps Hosts and removes the separate sidebar entry', () => {
    expect(PANEL_ROUTES.some(route => route.path === '/hosts')).toBe(true);
    expect(PANEL_ROUTES.some(route => route.path === '/cascade')).toBe(false);
  });
});
