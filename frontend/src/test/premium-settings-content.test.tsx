import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AllSetting } from '@/models/setting';
import GeneralTab from '@/pages/settings/GeneralTab';
import EmailTab from '@/pages/settings/EmailTab';
import { HttpUtil, Msg, LanguageManager } from '@/utils';
import { renderWithProviders } from './test-utils';
import '@/styles/premium-settings.css';

afterEach(() => vi.restoreAllMocks());

describe('Premium settings content', () => {
  it('groups actual panel settings while preserving tabs and input handlers', async () => {
    vi.spyOn(HttpUtil, 'get').mockResolvedValue(new Msg(true, '', []));
    vi.spyOn(HttpUtil, 'post').mockResolvedValue(new Msg(false, ''));
    vi.spyOn(LanguageManager, 'getLanguage').mockReturnValue('ru-RU');
    const updateSetting = vi.fn();
    const view = renderWithProviders(
      <MemoryRouter>
        <div className="wpo-settings-content">
          <GeneralTab allSetting={new AllSetting()} updateSetting={updateSetting} />
        </div>
      </MemoryRouter>,
    );
    await act(async () => {});
    expect(screen.getByRole('heading', { name: 'Panel connection' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Session and network security' })).toBeTruthy();
    expect(screen.getAllByRole('tab')).toHaveLength(6);
    const language = view.container.querySelector('.wpo-language-option');
    expect(language?.textContent).toBe('🇷🇺Русский');
    expect(language?.querySelector('.wpo-language-flag')?.textContent).toBe('🇷🇺');
    const domain = screen.getByRole('textbox', { name: 'Listen Domain' });
    expect(domain.closest('.setting-list-control')).not.toBeNull();
    const grid = domain.closest('.wpo-field-grid');
    expect(grid).not.toBeNull();
    expect(grid?.querySelectorAll(':scope > .setting-list-item').length).toBeGreaterThanOrEqual(4);
    expect(domain.closest('.setting-list-item')?.querySelector('.setting-list-copy')).not.toBeNull();
    fireEvent.change(domain, { target: { value: 'panel.example.com' } });
    expect(updateSetting).toHaveBeenCalledWith({ webDomain: 'panel.example.com' });
    const certificates = view.container.querySelectorAll('.ant-tabs-tab')[2];
    fireEvent.click(certificates);
    expect(screen.getByRole('textbox', { name: 'Public Key Path' })).toBeTruthy();
    const privateKey = screen.getByRole('textbox', { name: 'Private Key Path' });
    expect(privateKey.closest('.wpo-field-grid')).toBe(screen.getByRole('textbox', { name: 'Public Key Path' }).closest('.wpo-field-grid'));
    expect(privateKey.closest('.wpo-field-grid')).not.toBeNull();
  });

  it('keeps SMTP controls and the notifications tab functional', () => {
    const updateSetting = vi.fn();
    renderWithProviders(
      <div className="wpo-settings-content">
        <EmailTab allSetting={Object.assign(new AllSetting(), { smtpEnable: true })} updateSetting={updateSetting} />
      </div>,
    );
    expect(screen.getByRole('heading', { name: 'SMTP server' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Sender and recipients' })).toBeTruthy();
    expect(screen.getAllByRole('tab')).toHaveLength(2);
    expect(screen.getByRole('textbox', { name: 'SMTP Host' }).closest('.wpo-field-grid')).not.toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: 'SMTP Host' }), { target: { value: 'smtp.example.com' } });
    expect(updateSetting).toHaveBeenCalledWith({ smtpHost: 'smtp.example.com' });
    fireEvent.click(screen.getByRole('switch', { name: 'Enable Email Notifications' }));
    expect(updateSetting).toHaveBeenCalledWith({ smtpEnable: false });
  });
});
