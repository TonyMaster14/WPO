import {describe,it,expect} from 'vitest';
import {sapphireMessages,sapphireText} from '@/i18n/sapphireMessages';
import {LanguageManager} from '@/utils';
describe('Sapphire translations',()=>{
 it('has a complete explicit catalog in Russian and English',()=>{
  const keys=Object.keys(sapphireMessages['en-US']).sort();
  for(const {value} of LanguageManager.supportedLanguages){
   expect(Object.keys(sapphireMessages[value]??{}).sort(),value).toEqual(keys);
   for(const key of keys){
    expect(sapphireMessages[value][key].trim(),value+': '+key).not.toEqual('');
    expect([...sapphireMessages[value][key].matchAll(/\{(\w+)\}/g)].map(x=>x[1]).sort()).toEqual([...key.matchAll(/\{(\w+)\}/g)].map(x=>x[1]).sort());
   }
  }
  expect(sapphireText('en-US','Download and install {app} for {platform}.',{app:'Happ',platform:'iOS'})).toBe('Download and install Happ for iOS.');
 });
});
