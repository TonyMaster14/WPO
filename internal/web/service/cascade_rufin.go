package service

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"regexp"
	"reflect"
	"strings"

	"github.com/mhsanaei/3x-ui/v3/internal/database"
	"github.com/mhsanaei/3x-ui/v3/internal/database/model"
	"gorm.io/gorm"
)

// Keep the base routing rules in sync with frontend/src/pages/settings/happPresets.ts.
const cascadeRUFINBase = `{"Name":"RU-FIN","GlobalProxy":"true","RouteOrder":"block-direct-proxy","RemoteDNSType":"DoH","RemoteDNSDomain":"https://cloudflare-dns.com/dns-query","RemoteDNSIP":"1.1.1.1","DomesticDNSType":"DoH","DomesticDNSDomain":"https://common.dot.dns.yandex.net/dns-query","DomesticDNSIP":"77.88.8.8","DnsHosts":{"cloudflare-dns.com":"1.1.1.1","common.dot.dns.yandex.net":"77.88.8.8"},"DirectSites":["domain:tdm.mos.ru","domain:avito.ru","domain:gosuslugi.ru","domain:mos.ru","domain:2ip.io","domain:ru","domain:su","domain:xn--p1ai","geosite:category-ru","geosite:private","domain:connectivitycheck.gstatic.com","domain:connectivitycheck.android.com","domain:captive.apple.com","domain:www.msftconnecttest.com","domain:detectportal.firefox.com","domain:common.dot.dns.yandex.net","domain:yandex.ru","domain:ya.ru","domain:yandex.net","domain:yastatic.net","domain:yastat.net","domain:yndx.net","domain:mail.ru","domain:vk.com","domain:vk.ru","domain:vk.me","domain:vk.cc","domain:vk.link","domain:vkvideo.ru","domain:vkuser.net","domain:vkuservideo.net","domain:vkuservideo.com","domain:vkuseraudio.net","domain:vkuseraudio.com","domain:vkuserlive.net","domain:vkuserlive.com","domain:vk-cdn.net","domain:vk-cdn.me","domain:cdn-vk.net","domain:vkcache.com","domain:vkcdnservice.com","domain:ok.ru","domain:dzen.ru","domain:rutube.ru","domain:rambler.ru","domain:sberbank.ru","domain:sber.ru","domain:tbank.ru","domain:alfabank.ru","domain:vtb.ru","domain:gazprombank.ru","domain:nalog.gov.ru","domain:government.ru","domain:kremlin.ru","domain:ozon.ru","domain:wildberries.ru","domain:market.yandex.ru","domain:2gis.ru","domain:hh.ru","domain:kinopoisk.ru","domain:ivi.ru","domain:okko.tv","domain:kion.ru","domain:mts.ru","domain:megafon.ru","domain:beeline.ru","domain:tele2.ru","domain:t2.ru","domain:rt.ru","domain:rostelecom.ru","domain:domclick.ru","domain:cian.ru","domain:utair.ru","domain:aeroflot.ru","domain:rzd.ru","domain:invitro.ru","domain:gemotest.ru","domain:prodoctorov.ru","domain:kaspersky.ru","domain:xn--d1aqf.xn--p1ai","domain:vkplay.live","domain:mradx.net","domain:mvk.com","domain:vkontakte.com","domain:vkpay.com","domain:vkmessenger.com","domain:naydex.net","domain:turbopages.org","domain:yadi.sk","domain:ya.cc","domain:webvisor.com","domain:webvisor.org","domain:static-storage.net","domain:yads.tech","domain:ydb.tech","domain:shedevrum.com","domain:sourcecraft.dev","domain:meteum.ai","domain:yango.com","domain:rdp-onedash.ru","domain:my.hip.hosting"],"DirectIp":["geoip:ru","geoip:private","77.88.8.8","77.88.8.1","127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"],"ProxySites":[],"ProxyIp":[],"BlockSites":[],"BlockIp":[],"DomainStrategy":"IPOnDemand","FakeDNS":"false"}`

// Exact pre-expansion defaults are eligible for a non-destructive upgrade.
const legacyRUFINBase = `{"Name":"RU-FIN","GlobalProxy":"true","RouteOrder":"block-direct-proxy","RemoteDNSType":"DoH","RemoteDNSDomain":"https://cloudflare-dns.com/dns-query","RemoteDNSIP":"1.1.1.1","DomesticDNSType":"DoH","DomesticDNSDomain":"https://common.dot.dns.yandex.net/dns-query","DomesticDNSIP":"77.88.8.8","DnsHosts":{"cloudflare-dns.com":"1.1.1.1","common.dot.dns.yandex.net":"77.88.8.8"},"DirectSites":["domain:tdm.mos.ru","domain:avito.ru","domain:gosuslugi.ru","domain:mos.ru","domain:2ip.io","domain:ru","domain:su","domain:xn--p1ai","geosite:category-ru","geosite:private"],"DirectIp":["geoip:ru","geoip:private"],"ProxySites":[],"ProxyIp":[],"BlockSites":[],"BlockIp":[],"DomainStrategy":"IPOnDemand","FakeDNS":"false"}`
var cascadeClientDomain = regexp.MustCompile(`^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$`)

// CascadeRUFINProfile builds the same client profile for both subscription formats.
// Validate user domains before applying server changes or saving the profile.
func CascadeRUFINProfile(domains []string) (string, error) {
	if len(domains) > 500 {
		return "", fmt.Errorf("too many domain rules")
	}
	var profile map[string]any
	if err := json.Unmarshal([]byte(cascadeRUFINBase), &profile); err != nil {
		return "", err
	}
	direct := profile["DirectSites"].([]any)
	seen := make(map[string]bool)
	for _, domain := range direct {
		seen[domain.(string)] = true
	}
	for _, domain := range domains {
		domain = strings.ToLower(strings.TrimSpace(domain))
		if !cascadeClientDomain.MatchString(domain) || !strings.Contains(domain, ".") || strings.Contains(domain, "..") {
			return "", fmt.Errorf("invalid Russian domain")
		}
		rule := "domain:" + domain
		if !seen[rule] {
			direct = append(direct, rule)
			seen[rule] = true
		}
	}
	profile["DirectSites"] = direct
	raw, err := json.Marshal(profile)
	if err != nil {
		return "", err
	}
	link := "happ://routing/onadd/" + base64.StdEncoding.EncodeToString(raw)
	if len(link) > 8<<10 {
		return "", fmt.Errorf("RU-FIN routing profile exceeds the 8 KiB subscription header limit")
	}
	return link, nil
}

// decodeStoredRUFIN recognizes a local Happ profile without fetching remote URLs.
func decodeStoredRUFIN(raw string) map[string]any {
 raw=strings.TrimSpace(raw)
 for _,prefix:=range []string{"happ://routing/onadd/","happ://routing/add/"}{
  if payload,ok:=strings.CutPrefix(raw,prefix);ok{
   var decoded []byte
   var err error
   for _,encoding:=range []*base64.Encoding{base64.StdEncoding,base64.RawStdEncoding,base64.URLEncoding,base64.RawURLEncoding}{
    decoded,err=encoding.DecodeString(payload)
    if err==nil{break}
   }
   if err!=nil{return nil}
   raw=string(decoded)
   break
  }
 }
 var profile map[string]any
 if json.Unmarshal([]byte(raw),&profile)!=nil{return nil}
 return profile
}

func profileHasAdblock(profile map[string]any) bool {
 rules,_:=profile["BlockSites"].([]any)
 for _,rule:=range rules{
  if value,ok:=rule.(string);ok&&value=="geosite:category-ads-all"{return true}
 }
 return false
}

// ApplyCascadeRUFIN writes only the four relevant settings, in one transaction.
// Other settings, including credentials, are never rewritten.
func (s *SettingService) ApplyCascadeRUFIN(profile string) error {
	return database.GetDB().Transaction(func(tx *gorm.DB) error {
        // Happ is the primary user selection. Use the JSON setting only when
        // the Happ setting is absent or blank. Never turn ads on merely because
        // an older secondary profile still contains the rule.
        var existing model.Setting
        err:=tx.Where("key = ?","subRoutingRules").First(&existing).Error
        if err!=nil&&!database.IsNotFound(err){return err}
        if database.IsNotFound(err)||strings.TrimSpace(existing.Value)==""{
          existing=model.Setting{}
          err=tx.Where("key = ?","subJsonRoutingRules").First(&existing).Error
          if err!=nil&&!database.IsNotFound(err){return err}
        }
        if profileHasAdblock(decodeStoredRUFIN(existing.Value)){
          next:=decodeStoredRUFIN(profile)
          if next==nil{return fmt.Errorf("invalid RU-FIN profile")}
          if !profileHasAdblock(next){
            rules,_:=next["BlockSites"].([]any)
            next["BlockSites"]=append(rules,"geosite:category-ads-all")
            raw,e:=json.Marshal(next);if e!=nil{return e}
            profile="happ://routing/onadd/"+base64.StdEncoding.EncodeToString(raw)
          }
          if len(profile)>8<<10{return fmt.Errorf("RU-FIN routing profile exceeds header limit")}
        }
		settings := []struct{ key, value string }{
			{"subHappAutoDetect", "true"},
			{"subEnableRouting", "true"},
			{"subRoutingRules", profile},
			{"subJsonRoutingRules", profile},
		}
		for _, setting := range settings {
			var row model.Setting
			err := tx.Where("key = ?", setting.key).First(&row).Error
			if database.IsNotFound(err) {
				if err := tx.Create(&model.Setting{Key: setting.key, Value: setting.value}).Error; err != nil {
					return err
				}
			} else if err != nil {
				return err
			} else if row.Value != setting.value {
				row.Value = setting.value
				if err := tx.Save(&row).Error; err != nil {
					return err
				}
			}
		}
		return nil
	})
}

// UpgradeLegacyRUFIN updates only the exact old WPO preset (including the
// optional ad-block toggle). Custom, remote and empty profiles are not
// replaced; the routing enable switches are never changed. This also handles ZIPs restored from the earlier installer.
func (s *SettingService) UpgradeLegacyRUFIN() error {
 var legacy, expanded map[string]any
 if err:=json.Unmarshal([]byte(legacyRUFINBase),&legacy);err!=nil{return err}
 if err:=json.Unmarshal([]byte(cascadeRUFINBase),&expanded);err!=nil{return err}
 return database.GetDB().Transaction(func(tx *gorm.DB)error{
  for _,key:=range []string{"subRoutingRules","subJsonRoutingRules"}{
   var row model.Setting
   err:=tx.Where("key = ?",key).First(&row).Error
   if database.IsNotFound(err){continue}
   if err!=nil{return err}
   raw:=strings.TrimSpace(row.Value)
   for _,prefix:=range []string{"happ://routing/onadd/","happ://routing/add/"}{
    if payload,ok:=strings.CutPrefix(raw,prefix);ok{
     decoded,e:=base64.StdEncoding.DecodeString(payload);if e!=nil{raw="";break};raw=string(decoded);break
    }
   }
   var saved map[string]any
   if json.Unmarshal([]byte(raw),&saved)!=nil{continue}
   ads:=reflect.DeepEqual(saved["BlockSites"],[]any{"geosite:category-ads-all"})
   if ads{saved["BlockSites"]=[]any{}}
   if !reflect.DeepEqual(saved,legacy){continue}
   expanded["BlockSites"]=[]any{}
   if ads{expanded["BlockSites"]=[]any{"geosite:category-ads-all"}}
   encoded,e:=json.Marshal(expanded);if e!=nil{return e}
   next:="happ://routing/onadd/"+base64.StdEncoding.EncodeToString(encoded)
   if len(next)>8<<10{return fmt.Errorf("expanded RU-FIN profile exceeds header limit")}
   if e=tx.Model(&model.Setting{}).Where("id = ? AND value = ?",row.Id,row.Value).Update("value",next).Error;e!=nil{return e}
  }
  return nil
 })
}
