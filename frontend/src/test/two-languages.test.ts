import {describe,it,expect} from 'vitest';
import {LanguageManager} from '@/utils';
import messages from '@/i18n/nativeEnglishMessages.json';
describe('WPO RU/EN',()=>{
 it('exposes only two languages',()=>{expect(LanguageManager.supportedLanguages.map(x=>x.value)).toEqual(['ru-RU','en-US']);expect(LanguageManager.isSupportLanguage('es-ES')).toBe(false);});
 it('has a bilingual native catalog',()=>{expect(Object.keys(messages['en-US'])).toEqual(Object.keys(messages['ru-RU']));for(const value of Object.values(messages['en-US']))expect(value.trim()).not.toBe('');});
});