// Encode UTF-8 string to standard Base64 safe for browser environments.
export function toBase64Utf8(str: string): string {
  return btoa(
    encodeURIComponent(str).replace(/%([0-9A-F]{2})/g, (_, p1) =>
      String.fromCharCode(Number(`0x${p1}`)),
    ),
  );
}

// Build standard Happ routing deeplink or special state for curated presets.
export function buildHappPresetDeeplink(preset: string, includeAdblock = false): string {
  // Ad blocking is opt-in for each generated profile, independent of the base routing rules.
  const blockSites = includeAdblock ? ['geosite:category-ads-all'] : [];

  switch (preset) {
    case 'off':
      return 'happ://routing/off';
    case 'iran-bypass':
      return (
        'happ://routing/onadd/' +
        toBase64Utf8(
          JSON.stringify({
            Name: 'Iran Bypass',
            GlobalProxy: 'true',
            RouteOrder: 'block-proxy-direct',
            DirectSites: ['geosite:private', 'domain:ir', 'geosite:category-ir'],
            DirectIp: [
              'geoip:ir',
              'geoip:private',
              '127.0.0.0/8',
              '10.0.0.0/8',
              '172.16.0.0/12',
              '192.168.0.0/16',
              '169.254.0.0/16',
              '224.0.0.0/4',
              '255.255.255.255',
            ],
            BlockSites: blockSites,
            BlockIp: [],
            ProxySites: [],
            ProxyIp: [],
            DomainStrategy: 'IPIfNonMatch',
          }),
        )
      );
    case 'ru-fin':
      return (
        'happ://routing/onadd/' +
        toBase64Utf8(
          JSON.stringify({
            Name: 'RU-FIN',
            GlobalProxy: 'true',
            RouteOrder: 'block-direct-proxy',
            RemoteDNSType: 'DoH',
            RemoteDNSDomain: 'https://cloudflare-dns.com/dns-query',
            RemoteDNSIP: '1.1.1.1',
            DomesticDNSType: 'DoH',
            DomesticDNSDomain: 'https://common.dot.dns.yandex.net/dns-query',
            DomesticDNSIP: '77.88.8.8',
            DnsHosts: {
              'cloudflare-dns.com': '1.1.1.1',
              'common.dot.dns.yandex.net': '77.88.8.8',
            },
            DirectSites: ["domain:tdm.mos.ru","domain:avito.ru","domain:gosuslugi.ru","domain:mos.ru","domain:2ip.io","domain:ru","domain:su","domain:xn--p1ai","geosite:category-ru","geosite:private","domain:connectivitycheck.gstatic.com","domain:connectivitycheck.android.com","domain:captive.apple.com","domain:www.msftconnecttest.com","domain:detectportal.firefox.com","domain:common.dot.dns.yandex.net","domain:yandex.ru","domain:ya.ru","domain:yandex.net","domain:yastatic.net","domain:yastat.net","domain:yndx.net","domain:mail.ru","domain:vk.com","domain:vk.ru","domain:vk.me","domain:vk.cc","domain:vk.link","domain:vkvideo.ru","domain:vkuser.net","domain:vkuservideo.net","domain:vkuservideo.com","domain:vkuseraudio.net","domain:vkuseraudio.com","domain:vkuserlive.net","domain:vkuserlive.com","domain:vk-cdn.net","domain:vk-cdn.me","domain:cdn-vk.net","domain:vkcache.com","domain:vkcdnservice.com","domain:ok.ru","domain:dzen.ru","domain:rutube.ru","domain:rambler.ru","domain:sberbank.ru","domain:sber.ru","domain:tbank.ru","domain:alfabank.ru","domain:vtb.ru","domain:gazprombank.ru","domain:nalog.gov.ru","domain:government.ru","domain:kremlin.ru","domain:ozon.ru","domain:wildberries.ru","domain:market.yandex.ru","domain:2gis.ru","domain:hh.ru","domain:kinopoisk.ru","domain:ivi.ru","domain:okko.tv","domain:kion.ru","domain:mts.ru","domain:megafon.ru","domain:beeline.ru","domain:tele2.ru","domain:t2.ru","domain:rt.ru","domain:rostelecom.ru","domain:domclick.ru","domain:cian.ru","domain:utair.ru","domain:aeroflot.ru","domain:rzd.ru","domain:invitro.ru","domain:gemotest.ru","domain:prodoctorov.ru","domain:kaspersky.ru","domain:xn--d1aqf.xn--p1ai","domain:vkplay.live","domain:mradx.net","domain:mvk.com","domain:vkontakte.com","domain:vkpay.com","domain:vkmessenger.com","domain:naydex.net","domain:turbopages.org","domain:yadi.sk","domain:ya.cc","domain:webvisor.com","domain:webvisor.org","domain:static-storage.net","domain:yads.tech","domain:ydb.tech","domain:shedevrum.com","domain:sourcecraft.dev","domain:meteum.ai","domain:yango.com","domain:rdp-onedash.ru","domain:my.hip.hosting"],
            DirectIp: ["geoip:ru","geoip:private","77.88.8.8","77.88.8.1","127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"],
            ProxySites: [],
            ProxyIp: [],
            BlockSites: blockSites,
            BlockIp: [],
            DomainStrategy: 'IPOnDemand',
            FakeDNS: 'false',
          }),
        )
      );
    case 'china-direct':
      return (
        'happ://routing/onadd/' +
        toBase64Utf8(
          JSON.stringify({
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
            BlockSites: blockSites,
            BlockIp: [],
            DomainStrategy: 'IPIfNonMatch',
            FakeDNS: 'false',
            UseChunkFiles: 'true',
          }),
        )
      );
    case 'global':
      return (
        'happ://routing/onadd/' +
        toBase64Utf8(
          JSON.stringify({
            Name: 'Global Proxy',
            GlobalProxy: 'true',
            DirectSites: [],
            DirectIp: [],
            BlockSites: blockSites,
            BlockIp: [],
            ProxySites: [],
            ProxyIp: [],
            DomainStrategy: 'AsIs',
          }),
        )
      );
    // LAN bypass has its own identity so applying it does not overwrite the Global profile.
    case 'lan-bypass':
      return (
        'happ://routing/onadd/' +
        toBase64Utf8(
          JSON.stringify({
            Name: 'Global Bypass Local Network',
            GlobalProxy: 'true',
            DirectSites: ['geosite:private'],
            DirectIp: ['geoip:private'],
            BlockSites: blockSites,
            BlockIp: [],
            ProxySites: [],
            ProxyIp: [],
            DomainStrategy: 'AsIs',
          }),
        )
      );
    default:
      return '';
  }
}
