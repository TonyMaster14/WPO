import { describe, expect, it, vi } from 'vitest';
import { fireEvent, waitFor } from '@testing-library/react';
import NodeFormModal from '@/pages/nodes/NodeFormModal';
import { ClipboardManager, HttpUtil } from '@/utils';
import { renderWithProviders } from './test-utils';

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
  it('creates and copies a key once, then copies the same key without a second modal', async () => {
    const post = vi.spyOn(HttpUtil, 'post').mockResolvedValue({ success: true, obj: { token: 'test-enrollment' } } as never);
    const copy = vi.spyOn(ClipboardManager, 'copyText').mockResolvedValue(true);
    try {
      const view = renderWithProviders(<NodeFormModal {...props} />);
      fireEvent.click(view.getByRole('button', { name: 'Получить ключ' }));
      await waitFor(() => expect(view.getByRole('button', { name: 'Ключ скопирован' })).toBeTruthy());
      expect(copy).toHaveBeenCalledWith('test-enrollment');
      await waitFor(() => expect(view.getByRole('button', { name: 'Ключ скопирован' }).classList.contains('ant-btn-loading')).toBe(false));
      fireEvent.click(view.getByRole('button', { name: 'Ключ скопирован' }));
      await waitFor(() => expect(copy).toHaveBeenCalledTimes(2));
      expect(post).toHaveBeenCalledTimes(1);
      expect(view.getAllByRole('dialog')).toHaveLength(1);
      expect(document.querySelector('input[name="wpo-node-access-credential"]')?.getAttribute('autocomplete')).toBe('off');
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
      await waitFor(() => expect(view.getByRole('button', { name: 'Копировать ключ' })).toBeTruthy());
      await waitFor(() => expect(view.getByRole('button', { name: 'Копировать ключ' }).classList.contains('ant-btn-loading')).toBe(false));
      fireEvent.click(view.getByRole('button', { name: 'Копировать ключ' }));
      await waitFor(() => expect(view.getByRole('button', { name: 'Ключ скопирован' })).toBeTruthy());
      expect(post).toHaveBeenCalledTimes(1);
    } finally {
      post.mockRestore();
      copy.mockRestore();
    }
  });
});
