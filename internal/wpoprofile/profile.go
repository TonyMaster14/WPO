package wpoprofile
import (
 "encoding/json"
 "fmt"
 "strings"
 "regexp"
 "slices"
)
type Profile struct {
 ID string `json:"id"`
 Name string `json:"name"`
 Warp bool `json:"warp"`
 Rules string `json:"rules"`
}
const Defaults = `[{"id":"ru-fin","name":"RU-FIN","warp":false,"rules":"{\"Name\":\"RU-FIN\",\"GlobalProxy\":\"true\",\"RouteOrder\":\"block-direct-proxy\",\"RemoteDNSDomain\":\"https://cloudflare-dns.com/dns-query\",\"RemoteDNSIP\":\"1.1.1.1\",\"DomesticDNSDomain\":\"https://common.dot.dns.yandex.net/dns-query\",\"DomesticDNSIP\":\"77.88.8.8\",\"DnsHosts\":{\"cloudflare-dns.com\":\"1.1.1.1\",\"common.dot.dns.yandex.net\":\"77.88.8.8\"},\"DirectSites\":[\"domain:tdm.mos.ru\",\"domain:avito.ru\",\"domain:gosuslugi.ru\",\"domain:mos.ru\",\"domain:2ip.io\",\"domain:ru\",\"domain:su\",\"domain:xn--p1ai\",\"geosite:category-ru\",\"geosite:private\",\"domain:connectivitycheck.gstatic.com\",\"domain:connectivitycheck.android.com\",\"domain:captive.apple.com\",\"domain:www.msftconnecttest.com\",\"domain:detectportal.firefox.com\",\"domain:common.dot.dns.yandex.net\",\"domain:yandex.ru\",\"domain:ya.ru\",\"domain:yandex.net\",\"domain:yastatic.net\",\"domain:yastat.net\",\"domain:yndx.net\",\"domain:mail.ru\",\"domain:vk.com\",\"domain:vk.ru\",\"domain:vk.me\",\"domain:vk.cc\",\"domain:vk.link\",\"domain:vkvideo.ru\",\"domain:vkuser.net\",\"domain:vkuservideo.net\",\"domain:vkuservideo.com\",\"domain:vkuseraudio.net\",\"domain:vkuseraudio.com\",\"domain:vkuserlive.net\",\"domain:vkuserlive.com\",\"domain:vk-cdn.net\",\"domain:vk-cdn.me\",\"domain:cdn-vk.net\",\"domain:vkcache.com\",\"domain:vkcdnservice.com\",\"domain:ok.ru\",\"domain:dzen.ru\",\"domain:rutube.ru\",\"domain:rambler.ru\",\"domain:sberbank.ru\",\"domain:sber.ru\",\"domain:tbank.ru\",\"domain:alfabank.ru\",\"domain:vtb.ru\",\"domain:gazprombank.ru\",\"domain:nalog.gov.ru\",\"domain:government.ru\",\"domain:kremlin.ru\",\"domain:ozon.ru\",\"domain:wildberries.ru\",\"domain:market.yandex.ru\",\"domain:2gis.ru\",\"domain:hh.ru\",\"domain:kinopoisk.ru\",\"domain:ivi.ru\",\"domain:okko.tv\",\"domain:kion.ru\",\"domain:mts.ru\",\"domain:megafon.ru\",\"domain:beeline.ru\",\"domain:tele2.ru\",\"domain:t2.ru\",\"domain:rt.ru\",\"domain:rostelecom.ru\",\"domain:domclick.ru\",\"domain:cian.ru\",\"domain:utair.ru\",\"domain:aeroflot.ru\",\"domain:rzd.ru\",\"domain:invitro.ru\",\"domain:gemotest.ru\",\"domain:prodoctorov.ru\",\"domain:kaspersky.ru\",\"domain:xn--d1aqf.xn--p1ai\",\"domain:vkplay.live\",\"domain:mradx.net\",\"domain:mvk.com\",\"domain:vkontakte.com\",\"domain:vkpay.com\",\"domain:vkmessenger.com\",\"domain:naydex.net\",\"domain:turbopages.org\",\"domain:yadi.sk\",\"domain:ya.cc\",\"domain:webvisor.com\",\"domain:webvisor.org\",\"domain:static-storage.net\",\"domain:yads.tech\",\"domain:ydb.tech\",\"domain:shedevrum.com\",\"domain:sourcecraft.dev\",\"domain:meteum.ai\",\"domain:yango.com\",\"domain:rdp-onedash.ru\",\"domain:my.hip.hosting\"],\"DirectIp\":[\"geoip:ru\",\"geoip:private\",\"77.88.8.8\",\"77.88.8.1\",\"127.0.0.0/8\",\"10.0.0.0/8\",\"172.16.0.0/12\",\"192.168.0.0/16\"],\"ProxySites\":[],\"ProxyIp\":[],\"BlockSites\":[],\"BlockIp\":[],\"DomainStrategy\":\"IPOnDemand\",\"FakeDNS\":\"false\"}"},{"id":"full-warp","name":"Full Proxy + WARP","warp":true,"rules":"{\"Name\":\"Full Proxy + WARP\",\"GlobalProxy\":\"true\",\"RouteOrder\":\"block-proxy-direct\",\"RemoteDNSDomain\":\"https://1.1.1.1/dns-query\",\"RemoteDNSIP\":\"1.1.1.1\",\"DirectSites\":[],\"DirectIp\":[],\"ProxySites\":[],\"ProxyIp\":[],\"BlockSites\":[],\"BlockIp\":[],\"DomainStrategy\":\"AsIs\",\"FakeDNS\":\"false\"}"},{"id":"ru-fin-warp","name":"RU-FIN + WARP","warp":true,"rules":"{\"Name\":\"RU-FIN + WARP\",\"GlobalProxy\":\"true\",\"RouteOrder\":\"block-proxy-direct\",\"RemoteDNSDomain\":\"https://1.1.1.1/dns-query\",\"RemoteDNSIP\":\"1.1.1.1\",\"DirectSites\":[],\"DirectIp\":[],\"ProxySites\":[\"domain:tdm.mos.ru\",\"domain:avito.ru\",\"domain:gosuslugi.ru\",\"domain:mos.ru\",\"domain:2ip.io\",\"domain:ru\",\"domain:su\",\"domain:xn--p1ai\",\"geosite:category-ru\",\"geosite:private\",\"domain:connectivitycheck.gstatic.com\",\"domain:connectivitycheck.android.com\",\"domain:captive.apple.com\",\"domain:www.msftconnecttest.com\",\"domain:detectportal.firefox.com\",\"domain:common.dot.dns.yandex.net\",\"domain:yandex.ru\",\"domain:ya.ru\",\"domain:yandex.net\",\"domain:yastatic.net\",\"domain:yastat.net\",\"domain:yndx.net\",\"domain:mail.ru\",\"domain:vk.com\",\"domain:vk.ru\",\"domain:vk.me\",\"domain:vk.cc\",\"domain:vk.link\",\"domain:vkvideo.ru\",\"domain:vkuser.net\",\"domain:vkuservideo.net\",\"domain:vkuservideo.com\",\"domain:vkuseraudio.net\",\"domain:vkuseraudio.com\",\"domain:vkuserlive.net\",\"domain:vkuserlive.com\",\"domain:vk-cdn.net\",\"domain:vk-cdn.me\",\"domain:cdn-vk.net\",\"domain:vkcache.com\",\"domain:vkcdnservice.com\",\"domain:ok.ru\",\"domain:dzen.ru\",\"domain:rutube.ru\",\"domain:rambler.ru\",\"domain:sberbank.ru\",\"domain:sber.ru\",\"domain:tbank.ru\",\"domain:alfabank.ru\",\"domain:vtb.ru\",\"domain:gazprombank.ru\",\"domain:nalog.gov.ru\",\"domain:government.ru\",\"domain:kremlin.ru\",\"domain:ozon.ru\",\"domain:wildberries.ru\",\"domain:market.yandex.ru\",\"domain:2gis.ru\",\"domain:hh.ru\",\"domain:kinopoisk.ru\",\"domain:ivi.ru\",\"domain:okko.tv\",\"domain:kion.ru\",\"domain:mts.ru\",\"domain:megafon.ru\",\"domain:beeline.ru\",\"domain:tele2.ru\",\"domain:t2.ru\",\"domain:rt.ru\",\"domain:rostelecom.ru\",\"domain:domclick.ru\",\"domain:cian.ru\",\"domain:utair.ru\",\"domain:aeroflot.ru\",\"domain:rzd.ru\",\"domain:invitro.ru\",\"domain:gemotest.ru\",\"domain:prodoctorov.ru\",\"domain:kaspersky.ru\",\"domain:xn--d1aqf.xn--p1ai\",\"domain:vkplay.live\",\"domain:mradx.net\",\"domain:mvk.com\",\"domain:vkontakte.com\",\"domain:vkpay.com\",\"domain:vkmessenger.com\",\"domain:naydex.net\",\"domain:turbopages.org\",\"domain:yadi.sk\",\"domain:ya.cc\",\"domain:webvisor.com\",\"domain:webvisor.org\",\"domain:static-storage.net\",\"domain:yads.tech\",\"domain:ydb.tech\",\"domain:shedevrum.com\",\"domain:sourcecraft.dev\",\"domain:meteum.ai\",\"domain:yango.com\",\"domain:rdp-onedash.ru\",\"domain:my.hip.hosting\"],\"ProxyIp\":[\"geoip:ru\",\"geoip:private\",\"77.88.8.8\",\"77.88.8.1\",\"127.0.0.0/8\",\"10.0.0.0/8\",\"172.16.0.0/12\",\"192.168.0.0/16\"],\"BlockSites\":[],\"BlockIp\":[],\"DomainStrategy\":\"AsIs\",\"FakeDNS\":\"false\"}"}]`
var idPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{1,80}$")
func List(raw string)([]Profile,error) {
 var out []Profile
 if err:=json.Unmarshal([]byte(Defaults),&out);err!=nil{return nil,err}
 if strings.TrimSpace(raw)=="" {return out,nil}
 if len(raw)>524288{return nil,fmt.Errorf("JSON profile library too large")}
 var saved []Profile
 if err:=json.Unmarshal([]byte(raw),&saved);err!=nil{return nil,fmt.Errorf("invalid JSON profile library")}
 if len(saved)>100{return nil,fmt.Errorf("too many JSON profiles")}
 seen:=map[string]bool{}
 for _,p:=range saved {
  if !idPattern.MatchString(p.ID)||strings.TrimSpace(p.Name)==""||len(p.Name)>256||seen[p.ID]{return nil,fmt.Errorf("invalid or duplicate JSON profile")}
  seen[p.ID]=true
  idx:=slices.IndexFunc(out,func(o Profile)bool{return o.ID==p.ID})
  if idx>=0 {p.Warp=out[idx].Warp}
  if _,err:=Routing(p);err!=nil{return nil,err}
  if idx>=0 {out[idx]=p}else{out=append(out,p)}
 }
 return out,nil
}
func Find(raw,id string)(Profile,error){
 all,err:=List(raw);if err!=nil{return Profile{},err}
 for _,p:=range all{if p.ID==id{return p,nil}}
 return Profile{},fmt.Errorf("JSON profile not found")
}
func Routing(p Profile)(map[string]any,error){
 if len(p.Rules)>131072{return nil,fmt.Errorf("JSON profile too large")}
 var rules map[string]any
 if err:=json.Unmarshal([]byte(p.Rules),&rules);err!=nil||rules==nil{return nil,fmt.Errorf("invalid JSON profile rules")}
 if native,yes,err:=Native(p);yes||err!=nil {
  if err!=nil{return nil,err}
  return map[string]any{"routing":native},nil
 }
 // Accept the same routing dialect as Happ, not arbitrary executable Xray configuration.
 lists:=[]string{"DirectSites","DirectIp","ProxySites","ProxyIp","BlockSites","BlockIp"}
 stringsOnly:=[]string{"Name","GlobalProxy","RouteOrder","RemoteDNSType","DomesticDNSType","RemoteDNSDomain","DomesticDNSDomain","RemoteDNSIP","DomesticDNSIP","DomainStrategy","FakeDNS","UseChunkFiles"}
 for k,v:=range rules{
  if slices.Contains(lists,k){if v==nil{rules[k]=[]any{};continue};a,ok:=v.([]any);if !ok{return nil,fmt.Errorf("%s must be an array",k)};for _,item:=range a{if s,ok:=item.(string);!ok||strings.TrimSpace(s)==""{return nil,fmt.Errorf("%s must contain strings",k)}};continue}
  if slices.Contains(stringsOnly,k){if _,ok:=v.(string);!ok{return nil,fmt.Errorf("%s must be a string",k)};continue}
  if k=="DnsHosts"{m,ok:=v.(map[string]any);if !ok{return nil,fmt.Errorf("DnsHosts must be an object")};for _,v:=range m{if _,ok:=v.(string);!ok{return nil,fmt.Errorf("DnsHosts must contain strings")}};continue}
  return nil,fmt.Errorf("unsupported routing field %s",k)
 }
 if p.Warp {
  // The protected profile must never emit client-side direct rules.
  for _,pair:=range [][2]string{{"DirectSites","ProxySites"},{"DirectIp","ProxyIp"}} {
   direct,_:=rules[pair[0]].([]any);proxy,_:=rules[pair[1]].([]any)
   rules[pair[1]]=append(proxy,direct...)
   rules[pair[0]]=[]any{}
  }
  rules["GlobalProxy"]="true";rules["RouteOrder"]="block-proxy-direct";rules["DomainStrategy"]="AsIs"
  rules["RemoteDNSDomain"]="https://1.1.1.1/dns-query";rules["RemoteDNSIP"]="1.1.1.1"
  delete(rules,"DnsHosts");delete(rules,"DomesticDNSDomain");delete(rules,"DomesticDNSIP")
 }
 return rules,nil
}
