import { describe, expect, it } from 'vitest';

import { buildHappPresetDeeplink, toBase64Utf8 } from '@/pages/settings/happPresets';

describe('Happ presets and helpers', () => {
  it('generates valid happ://routing/off for off preset', () => {
    const link = buildHappPresetDeeplink('off');
    expect(link).toBe('happ://routing/off');
  });

  it('generates valid base64 payload for iran-bypass preset', () => {
    const link = buildHappPresetDeeplink('iran-bypass');
    expect(link.startsWith('happ://routing/onadd/')).toBe(true);

    const b64 = link.replace('happ://routing/onadd/', '');
    const jsonStr = atob(b64);
    const parsed = JSON.parse(jsonStr);

    expect(parsed.Name).toBe('Iran Bypass');
    expect(parsed.GlobalProxy).toBe('true');
    expect(parsed.DirectSites).toContain('domain:ir');
    expect(parsed.DirectIp).toContain('geoip:ir');
    expect(parsed.BlockSites).toEqual([]);
  });

  it('generates valid base64 payload for china-direct preset', () => {
    const link = buildHappPresetDeeplink('china-direct');
    expect(link.startsWith('happ://routing/onadd/')).toBe(true);

    const b64 = link.replace('happ://routing/onadd/', '');
    const jsonStr = atob(b64);
    const parsed = JSON.parse(jsonStr);

    expect(parsed).toEqual({
      Name: 'Bypass-CN',
      GlobalProxy: 'true',
      RouteOrder: 'block-proxy-direct',
      RemoteDNSType: 'DoH',
      RemoteDNSDomain: 'https://cloudflare-dns.com/dns-query',
      RemoteDNSIP: '1.1.1.1',
      DomesticDNSType: 'DoH',
      DomesticDNSDomain: 'https://dns.alidns.com/dns-query',
      DomesticDNSIP: '223.5.5.5',
      DnsHosts: {
        'cloudflare-dns.com': '1.1.1.1',
        'dns.alidns.com': '223.5.5.5',
      },
      DirectSites: ['geosite:private', 'geosite:cn', 'geosite:geolocation-cn'],
      DirectIp: [
        'geoip:cn',
        'geoip:private',
        '127.0.0.0/8',
        '10.0.0.0/8',
        '172.16.0.0/12',
        '192.168.0.0/16',
        '169.254.0.0/16',
        '224.0.0.0/4',
        '255.255.255.255',
      ],
      ProxySites: [],
      ProxyIp: [],
      BlockSites: [],
      BlockIp: [],
      DomainStrategy: 'IPIfNonMatch',
      FakeDNS: 'false',
      UseChunkFiles: 'true',
    });
  });

  it('routes Russian destinations directly and leaves all other traffic on the selected proxy', () => {
    const link = buildHappPresetDeeplink('ru-fin');
    const profile = JSON.parse(atob(link.replace('happ://routing/onadd/', '')));
    expect(link.length).toBeLessThan(8192);
    expect(new Set(profile.DirectSites).size).toBe(profile.DirectSites.length);
    expect(profile.DirectSites).toHaveLength(101);
    expect(profile).toMatchObject({
      Name: 'RU-FIN',
      GlobalProxy: 'true',
      RouteOrder: 'block-direct-proxy',
      DirectSites: expect.arrayContaining(["domain:tdm.mos.ru","domain:avito.ru","domain:gosuslugi.ru","domain:mos.ru","domain:2ip.io","domain:ru","domain:su","domain:xn--p1ai","geosite:category-ru","geosite:private","domain:connectivitycheck.gstatic.com","domain:connectivitycheck.android.com","domain:captive.apple.com","domain:www.msftconnecttest.com","domain:detectportal.firefox.com","domain:common.dot.dns.yandex.net","domain:yandex.ru","domain:ya.ru","domain:yandex.net","domain:yastatic.net","domain:yastat.net","domain:yndx.net","domain:mail.ru","domain:vk.com","domain:vk.ru","domain:vk.me","domain:vk.cc","domain:vk.link","domain:vkvideo.ru","domain:vkuser.net","domain:vkuservideo.net","domain:vkuservideo.com","domain:vkuseraudio.net","domain:vkuseraudio.com","domain:vkuserlive.net","domain:vkuserlive.com","domain:vk-cdn.net","domain:vk-cdn.me","domain:cdn-vk.net","domain:vkcache.com","domain:vkcdnservice.com","domain:ok.ru","domain:dzen.ru","domain:rutube.ru","domain:rambler.ru","domain:sberbank.ru","domain:sber.ru","domain:tbank.ru","domain:alfabank.ru","domain:vtb.ru","domain:gazprombank.ru","domain:nalog.gov.ru","domain:government.ru","domain:kremlin.ru","domain:ozon.ru","domain:wildberries.ru","domain:market.yandex.ru","domain:2gis.ru","domain:hh.ru","domain:kinopoisk.ru","domain:ivi.ru","domain:okko.tv","domain:kion.ru","domain:mts.ru","domain:megafon.ru","domain:beeline.ru","domain:tele2.ru","domain:t2.ru","domain:rt.ru","domain:rostelecom.ru","domain:domclick.ru","domain:cian.ru","domain:utair.ru","domain:aeroflot.ru","domain:rzd.ru","domain:invitro.ru","domain:gemotest.ru","domain:prodoctorov.ru","domain:kaspersky.ru","domain:xn--d1aqf.xn--p1ai","domain:vkplay.live","domain:mradx.net","domain:mvk.com","domain:vkontakte.com","domain:vkpay.com","domain:vkmessenger.com","domain:naydex.net","domain:turbopages.org","domain:yadi.sk","domain:ya.cc","domain:webvisor.com","domain:webvisor.org","domain:static-storage.net","domain:yads.tech","domain:ydb.tech","domain:shedevrum.com","domain:sourcecraft.dev","domain:meteum.ai","domain:yango.com","domain:rdp-onedash.ru","domain:my.hip.hosting"]),
      DirectIp: ["geoip:ru","geoip:private","77.88.8.8","77.88.8.1","127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"],
      ProxySites: [],
      ProxyIp: [],
      DomainStrategy: 'IPOnDemand',
      BlockSites: [],
      BlockIp: [],
    });
  });

  it.each(['iran-bypass', 'ru-fin', 'china-direct', 'global', 'lan-bypass'])(
    'adds ad blocking only when opted in for %s without changing its routing',
    (preset) => {
      const decode = (link: string) => JSON.parse(atob(link.replace('happ://routing/onadd/', '')));
      const base = decode(buildHappPresetDeeplink(preset));
      const withAds = decode(buildHappPresetDeeplink(preset, true));
      const withoutAds = decode(buildHappPresetDeeplink(preset, false));

      expect(base.BlockSites).toEqual([]);
      expect(withAds.BlockSites).toEqual(['geosite:category-ads-all']);
      expect({ ...withAds, BlockSites: [] }).toEqual(base);
      expect(withoutAds).toEqual(base);
    },
  );

  it('keeps routing disabled even when ad blocking is selected', () => {
    expect(buildHappPresetDeeplink('off', true)).toBe('happ://routing/off');
  });

  it.each(['adblock', 'unknown'])(
    'does not generate a profile for unsupported preset %s',
    (preset) => {
      expect(buildHappPresetDeeplink(preset)).toBe('');
    },
  );

  it('keeps the global preset without direct exceptions', () => {
    const link = buildHappPresetDeeplink('global');
    const b64 = link.replace('happ://routing/onadd/', '');
    const jsonStr = atob(b64);
    const parsed = JSON.parse(jsonStr);

    expect(parsed.Name).toBe('Global Proxy');
    expect(parsed.GlobalProxy).toBe('true');
    expect(parsed.DirectSites).toEqual([]);
    expect(parsed.DirectIp).toEqual([]);
    expect(parsed.DomainStrategy).toBe('AsIs');
  });

  it('generates a separate LAN bypass preset with proxy as the default', () => {
    const link = buildHappPresetDeeplink('lan-bypass');
    const prefix = 'happ://routing/onadd/';
    expect(link.startsWith(prefix)).toBe(true);
    const parsed = JSON.parse(atob(link.slice(prefix.length)));

    expect(parsed.Name).toBe('Global Bypass Local Network');
    expect(parsed.GlobalProxy).toBe('true');
    expect(parsed.DirectSites).toEqual(['geosite:private']);
    expect(parsed.DirectIp).toEqual(['geoip:private']);
    expect(parsed.BlockSites).toEqual([]);
    expect(parsed.DomainStrategy).toBe('AsIs');
  });

  it('encodes unicode properly via toBase64Utf8', () => {
    const text = 'فیلترشکن و روتینگ';
    const b64 = toBase64Utf8(text);
    const decoded = decodeURIComponent(
      Array.prototype.map
        .call(atob(b64), (c: string) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join(''),
    );
    expect(decoded).toBe(text);
  });
});
