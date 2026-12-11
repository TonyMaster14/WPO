import {describe,it,expect} from 'vitest';
import messages from '@/i18n/nativeCascadeRuntimeMessages.json';
import {LanguageManager} from '@/utils';
describe('Native cascade runtime translations',()=>{
 it('has translations for every key and every supported locale',()=>{
  const keys=Object.keys(messages['en-US']).sort();
  for(const {value} of LanguageManager.supportedLanguages){
   const catalog=(messages as Record<string,Record<string,string>>)[value];
   expect(Object.keys(catalog).sort(),value).toEqual(keys);
   for(const key of keys)expect(catalog[key].trim(),value+': '+key).not.toBe('');
  }
 });
});