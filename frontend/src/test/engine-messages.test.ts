import {describe,it,expect} from 'vitest';
import {engineMessages} from '@/i18n/engineMessages';
import {LanguageManager} from '@/utils';
describe('WPO native shell translations',()=>{
 it('has each message in every advertised locale',()=>{
  const keys=Object.keys(engineMessages['en-US']).sort();
  for(const {value} of LanguageManager.supportedLanguages){
   expect(Object.keys(engineMessages[value]??{}).sort(),value).toEqual(keys);
   for(const key of keys)expect(engineMessages[value][key].trim().length).toBeGreaterThan(0);
  }
 });
});
