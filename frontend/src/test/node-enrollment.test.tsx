import { describe, expect, it, vi } from 'vitest';
import { fireEvent, waitFor } from '@testing-library/react';
import NodeFormModal from '@/pages/nodes/NodeFormModal';
import { ClipboardManager, HttpUtil } from '@/utils';
import { renderWithProviders } from './test-utils';
import { dismissNodeInstallation } from '@/api/queries/useNodesQuery';

vi.mock('@/api/queries/useOutboundTags', () => ({
  useOutboundTagGroups: () => ({ data: { outbounds: [], balancers: [] } }),
}));

const props = {
  open: true,
  mode: 'add' as const,
  node: null,
  testConnection: vi.fn(),
  fetchFingerprint: vi.fn(),
  fetchInbounds: vi.fn(),
  save: vi.fn(),
  onOpenChange: vi.fn(),
};

describe('WPO compact node enrollment', () => {
  it('dismisses interrupted installations with the JSON body required by the API', async () => {
    const post = vi.spyOn(HttpUtil, 'post').mockResolvedValue({ success: true } as never);
    try {
      await dismissNodeInstallation({ name: 'Moscow', address: 'node.example.com' });
      expect(post).toHaveBeenCalledWith('/panel/api/nodes/installation',
        { address: 'node.example.com', name: 'Moscow', status: 'dismiss' },
        { headers: { 'Content-Type': 'application/json' } });
    } finally {
      post.mockRestore();
    }
  });
  it('creates and copies a key once, then copies the same key without a second modal', async () => {
    const post = vi.spyOn(HttpUtil, 'post').mockResolvedValue({ success: true, obj: { token: 'test-enrollment' } } as never);
    const copy = vi.spyOn(ClipboardManager, 'copyText').mockResolvedValue(true);
    try {
      const view = renderWithProviders(<NodeFormModal {...props} />);
      const frame = view.getByRole('region', { name: 'Установка ноды' });
      const heading = frame.querySelector('.wpo-node-enrollment-title')?.textContent;
      fireEvent.click(view.getByRole('button', { name: 'Получить ключ' }));
      await waitFor(() => expect(view.getByRole('status').textContent).toBe('Ключ скопирован'));
      expect(copy).toHaveBeenCalledWith('test-enrollment');
      expect(view.getByTestId('node-enrollment-key').textContent).toBe('test-enrollment');
      expect(frame.className).toBe('wpo-node-enrollment');
      expect(frame.querySelector('.wpo-node-enrollment-title')?.textContent).toBe(heading);
      await waitFor(() => expect((view.getByRole('button', { name: 'Копировать ключ' }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(view.getByRole('button', { name: 'Копировать ключ' }));
      await waitFor(() => expect(copy).toHaveBeenCalledTimes(2));
      expect(post).toHaveBeenCalledTimes(1);
      expect(view.getAllByRole('dialog')).toHaveLength(1);
      expect(document.querySelector('textarea[name="wpo-node-access-code"]')?.getAttribute('autocomplete')).toBe('off');
      expect(view.getByRole('dialog').querySelector('input[type="password"], form')).toBeNull();
    } finally {
      post.mockRestore();
      copy.mockRestore();
    }
  });
  it('retains the generated key when automatic copying fails', async () => {
    const post = vi.spyOn(HttpUtil, 'post').mockResolvedValue({ success: true, obj: { token: 'test-enrollment' } } as never);
    const copy = vi.spyOn(ClipboardManager, 'copyText').mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    try {
      const view = renderWithProviders(<NodeFormModal {...props} />);
      fireEvent.click(view.getByRole('button', { name: 'Получить ключ' }));
      await waitFor(() => expect(view.getByRole('status').textContent).toContain('Не скопирован'));
      expect(view.getByTestId('node-enrollment-key').textContent).toBe('test-enrollment');
      await waitFor(() => expect((view.getByRole('button', { name: 'Копировать ключ' }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(view.getByRole('button', { name: 'Копировать ключ' }));
      await waitFor(() => expect(view.getByRole('status').textContent).toBe('Ключ скопирован'));
      expect(post).toHaveBeenCalledTimes(1);
    } finally {
      post.mockRestore();
      copy.mockRestore();
    }
  });
});
