import { fireEvent, screen, within, waitFor, waitForElementToBeRemoved } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CascadeForm } from '@/pages/cascade/CascadePage';
import { nodeIdentity } from '@/pages/nodes/nodeIdentity';
import { PANEL_ROUTES } from '@/routes/panelRoutes';
import { renderWithProviders } from './test-utils';
import { HttpUtil, Msg } from '@/utils';

vi.mock('@/api/queries/useNodesQuery', () => ({
  useNodesQuery: () => ({ nodes: [
    { id: 1, name: 'Moscow', address: 'moscow.example.com', enable: true, status: 'online' },
    { id: 2, name: 'Finland', address: 'finland.example.com', enable: true, status: 'online' },
  ], loading: false }),
}));

describe('Standalone compact cascade', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(HttpUtil, 'get').mockResolvedValue(new Msg(true, '', null));
    vi.spyOn(HttpUtil, 'post').mockResolvedValue(new Msg(true, '', null));
  });
  it('restores enabled cascade on mount and remount without applying it', async () => {
    const saved = { entryId: 1, exitId: 2, domains: ['example.ru'], block: false };
    vi.mocked(HttpUtil.get).mockResolvedValue(new Msg(true, '', saved));
    const first = renderWithProviders(<CascadeForm />);
    await screen.findByRole('status', { name: 'Каскад включён' });
    expect(screen.getByText('Moscow — moscow.example.com')).toBeTruthy();
    expect(screen.getByText('Finland — finland.example.com')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Применить каскад' }).hasAttribute('disabled')).toBe(false);
    expect(HttpUtil.post).not.toHaveBeenCalled();
    first.unmount();
    renderWithProviders(<CascadeForm />);
    await screen.findByRole('status', { name: 'Каскад включён' });
    expect(HttpUtil.get).toHaveBeenCalledTimes(2);
    expect(HttpUtil.post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Применить каскад' }));
    const notice = await screen.findByText('Каскад включён. Обновите, пожалуйста, подписку в Happ.');
    expect(HttpUtil.post).toHaveBeenCalledWith('/panel/api/nodes/cascade', saved, expect.any(Object));
    await waitForElementToBeRemoved(notice, { timeout: 6500 });
    expect(screen.getByRole('status', { name: 'Каскад включён' })).toBeTruthy();
    expect(screen.getByText('Moscow — moscow.example.com')).toBeTruthy();
  }, 12000);

  it('restores disabled cascade with empty selectors and a persistent red indicator', async () => {
    vi.mocked(HttpUtil.get).mockResolvedValue(new Msg(true, '', { entryId: 1, exitId: 2, domains: null, block: true }));
    renderWithProviders(<CascadeForm />);
    const indicator = await screen.findByRole('status', { name: 'Каскад отключён' });
    expect(indicator.classList.contains('is-inactive')).toBe(true);
    expect(screen.getAllByText('Выберите ноду')).toHaveLength(2);
    expect(screen.queryByText('Каскад отключён.')).toBeNull();
    expect(screen.queryByText('Сохранённая нода недоступна.')).toBeNull();
    expect(screen.getByRole('button', { name: 'Отключить каскад' }).hasAttribute('disabled')).toBe(true);
    expect(HttpUtil.post).not.toHaveBeenCalled();
  });

  it('clears both fields after confirmed disable, then hides only the temporary notice', async () => {
    const saved = { entryId: 1, exitId: 2, domains: ['example.ru'], block: false };
    vi.mocked(HttpUtil.get).mockResolvedValue(new Msg(true, '', saved));
    renderWithProviders(<CascadeForm />);
    await screen.findByRole('status', { name: 'Каскад включён' });
    fireEvent.click(screen.getByRole('button', { name: 'Отключить каскад' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /^(OK|ОК)$/i }));
    const notice = await screen.findByText('Каскад отключён.');
    expect(HttpUtil.post).toHaveBeenCalledWith('/panel/api/nodes/cascade', { ...saved, block: true }, expect.any(Object));
    expect(screen.getAllByText('Выберите ноду')).toHaveLength(2);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Применить каскад' }).hasAttribute('disabled')).toBe(true));
    await waitForElementToBeRemoved(notice, { timeout: 6500 });
    expect(screen.getByRole('status', { name: 'Каскад отключён' }).classList.contains('is-inactive')).toBe(true);
  }, 12000);

  it('does not silently replace unavailable saved settings with an empty form', async () => {
    vi.mocked(HttpUtil.get).mockResolvedValueOnce(new Msg(false, 'Ошибка загрузки'));
    renderWithProviders(<CascadeForm />);
    await screen.findByText('Ошибка загрузки');
    expect(screen.getByRole('button', { name: 'Применить каскад' }).hasAttribute('disabled')).toBe(true);
    vi.mocked(HttpUtil.get).mockResolvedValue(new Msg(true, '', { entryId: 1, exitId: 2, domains: [], block: false }));
    fireEvent.click(screen.getByRole('button', { name: 'Повторить' }));
    await screen.findByRole('status', { name: 'Каскад включён' });
    expect(HttpUtil.post).not.toHaveBeenCalled();
  });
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

  it('renders flags when choosing nodes', async () => {
    renderWithProviders(<CascadeForm />);
    const control = screen.getAllByRole('combobox')[0];
    await waitFor(() => expect(control.closest('.ant-select')?.classList.contains('ant-select-disabled')).toBe(false));
    const select = control.closest('.ant-select')!;
    fireEvent.mouseDown(select.querySelector('.ant-select-selector') ?? select);
    const flags = Array.from(document.querySelectorAll('.ant-select-dropdown .cascade-node-flag')).map(el => el.textContent);
    expect(flags).toContain('🇷🇺');
    expect(flags).toContain('🇫🇮');
  });
});
