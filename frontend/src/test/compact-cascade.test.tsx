import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CascadeForm } from '@/pages/cascade/CascadePage';
import { nodeIdentity } from '@/pages/nodes/nodeIdentity';
import { PANEL_ROUTES } from '@/routes/panelRoutes';
import { renderWithProviders } from './test-utils';

vi.mock('@/api/queries/useNodesQuery', () => ({
  useNodesQuery: () => ({ nodes: [
    { id: 1, name: 'Moscow', address: 'moscow.example.com', enable: true, status: 'online' },
    { id: 2, name: 'Finland', address: 'finland.example.com', enable: true, status: 'online' },
  ], loading: false }),
}));

describe('Standalone compact cascade', () => {
  it('has only the two node selectors and no domain textarea or introductory banner', () => {
    renderWithProviders(<CascadeForm />);
    const section = within(screen.getByRole('region', { name: 'Каскад' }));
    expect(section.getAllByRole('combobox')).toHaveLength(2);
    expect(section.queryByRole('textbox')).toBeNull();
    expect(section.queryByRole('alert')).toBeNull();
    const apply = section.getByRole('button', { name: 'Применить каскад' });
    const disable = section.getByRole('button', { name: 'Отключить каскад' });
    expect(apply.hasAttribute('disabled')).toBe(true);
    expect(disable.hasAttribute('disabled')).toBe(true);
    expect(apply.closest('.cascade-actions')).toBe(disable.closest('.cascade-actions'));
    expect(apply.closest('.cascade-actions')).not.toBeNull();
    expect(section.queryByRole('button', { name: 'Блокировать зарубежный выход' })).toBeNull();
  });

  it('keeps Hosts and places Cascade directly below Nodes', () => {
    const paths = PANEL_ROUTES.map(route => route.path);
    expect(paths).toContain('/hosts');
    expect(paths[paths.indexOf('/nodes') + 1]).toBe('/cascade');
  });

  it('shares country identification with the Nodes list', () => {
    expect(nodeIdentity('Moscow').flag).toBe('🇷🇺');
    expect(nodeIdentity('Finland').flag).toBe('🇫🇮');
    expect(nodeIdentity('🇩🇪 Berlin')).toEqual({ flag: '🇩🇪', name: 'Berlin' });
    expect(nodeIdentity('Unknown').flag).toBeUndefined();
  });

  it('renders flags when choosing nodes', () => {
    renderWithProviders(<CascadeForm />);
    const control = screen.getAllByRole('combobox')[0];
    const select = control.closest('.ant-select')!;
    fireEvent.mouseDown(select.querySelector('.ant-select-selector') ?? select);
    const flags = Array.from(document.querySelectorAll('.ant-select-dropdown .cascade-node-flag')).map(el => el.textContent);
    expect(flags).toContain('🇷🇺');
    expect(flags).toContain('🇫🇮');
  });
});
