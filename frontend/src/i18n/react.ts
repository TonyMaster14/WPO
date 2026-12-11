import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';

import { LanguageManager } from '@/utils';
import type { LanguageScope } from '@/utils';
import { loadAntdLocale } from './AntdRootConfig';
import { engineMessages } from './engineMessages';
import nativeCascadeMessages from './nativeCascadeMessages.json';
import nativePanelMessages from './nativePanelMessages.json';
import nativeEnglishMessages from './nativeEnglishMessages.json';
import nativeCascadeRuntimeMessages from './nativeCascadeRuntimeMessages.json';
import enUS from '../../../internal/web/translation/en-US.json';

const FALLBACK = 'en-US';

const lazyModules = import.meta.glob([
  '../../../internal/web/translation/ru-RU.json',
]);

function moduleKeyFor(code: string): string {
  return `../../../internal/web/translation/${code}.json`;
}

export async function readyI18n(scope: LanguageScope = 'panel') {
  let active = LanguageManager.getLanguage(scope);
  if (
    active !== FALLBACK &&
    !Object.prototype.hasOwnProperty.call(lazyModules, moduleKeyFor(active))
  ) {
    active = FALLBACK;
  }

  await i18next.use(initReactI18next).init({
    lng: active,
    fallbackLng: FALLBACK,
    resources: { [FALLBACK]: { translation: enUS } },
    interpolation: { escapeValue: false, prefix: '{', suffix: '}' },
    returnNull: false,
  });
  if (active !== FALLBACK) {
    const loader = lazyModules[moduleKeyFor(active)] as
      | (() => Promise<{ default: Record<string, unknown> }>)
      | undefined;
    if (loader) {
      const mod = await loader();
      const messages = (mod.default ?? mod) as Record<string, unknown>;
      i18next.addResourceBundle(active, 'translation', messages, true, true);
      await i18next.changeLanguage(active);
    }
  }
  for (const [locale, messages] of Object.entries(engineMessages)) {
    i18next.addResourceBundle(locale, 'translation', { engine: messages }, true, true);
  }
  for (const [locale, messages] of Object.entries(nativeCascadeMessages)) {
    i18next.addResourceBundle(locale, 'translation', { nativeCascade: messages }, true, true);
  }
  for (const [locale, messages] of Object.entries(nativePanelMessages)) {
    i18next.addResourceBundle(locale, 'translation', { nativePanel: messages }, true, true);
  }
  for (const [locale, messages] of Object.entries(nativeCascadeRuntimeMessages)) {
    i18next.addResourceBundle(locale, 'translation', { nativeCascadeRuntime: messages }, true, true);
  }
  for (const [locale, messages] of Object.entries(nativeEnglishMessages)) {
    i18next.addResourceBundle(locale, 'translation', { nativeEnglish: messages }, true, true);
  }
  // The html files ship lang="en"; screen readers pick their voice from it (s-ui#1293).
  document.documentElement.lang = i18next.language;
  await loadAntdLocale(i18next.language);
  return i18next;
}

export { i18next as i18n };
