package service

import (
	"encoding/base64"
	"encoding/json"
	"strings"
	"testing"
)

func TestCascadeRUFINProfile(t *testing.T) {
	link, err := CascadeRUFINProfile([]string{"EXAMPLE.com", "example.com", "mos.ru"})
	if err != nil {
		t.Fatal(err)
	}
	raw, err := base64.StdEncoding.DecodeString(strings.TrimPrefix(link, "happ://routing/onadd/"))
	if err != nil {
		t.Fatal(err)
	}
	var profile map[string]any
	if err := json.Unmarshal(raw, &profile); err != nil {
		t.Fatal(err)
	}
	if profile["Name"] != "RU-FIN" || profile["GlobalProxy"] != "true" || profile["DomainStrategy"] != "IPOnDemand" {
		t.Fatalf("wrong profile: %s", raw)
	}
	count := map[string]int{}
	for _, rule := range profile["DirectSites"].([]any) {
		count[rule.(string)]++
	}
	for _, rule := range []string{"domain:tdm.mos.ru", "domain:avito.ru", "domain:gosuslugi.ru", "domain:mos.ru", "domain:2ip.io", "domain:ru", "domain:su", "domain:xn--p1ai", "geosite:category-ru", "domain:example.com", "domain:rdp-onedash.ru", "domain:my.hip.hosting", "domain:vk.com", "domain:yastatic.net", "domain:www.msftconnecttest.com"} {
		if count[rule] != 1 {
			t.Fatalf("missing or duplicate %s", rule)
		}
	}
	if len(profile["ProxySites"].([]any)) != 0 || len(profile["ProxyIp"].([]any)) != 0 {
		t.Fatal("foreign traffic must use the default proxy")
	}
	if _, err := CascadeRUFINProfile([]string{"../bad"}); err == nil {
		t.Fatal("invalid domain accepted")
	}
}

func TestCascadeRUFINSettings(t *testing.T) {
	initHappTestDB(t)
	s := &SettingService{}
	if err := s.setString("subTitle", "existing title"); err != nil {
		t.Fatal(err)
	}
	if err := s.setString("subRoutingRules", "old profile"); err != nil {
		t.Fatal(err)
	}
	profile, err := CascadeRUFINProfile(nil)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if err := s.ApplyCascadeRUFIN(profile); err != nil {
			t.Fatal(err)
		}
	}
	for key, want := range map[string]string{
		"subHappAutoDetect": "true", "subEnableRouting": "true",
		"subRoutingRules": profile, "subJsonRoutingRules": profile,
		"subTitle": "existing title",
	} {
		got, err := s.getString(key)
		if err != nil || got != want {
			t.Fatalf("%s = %q, err=%v; want %q", key, got, err, want)
		}
	}
}

func TestCascadeRUFINUpgradeLegacyOnly(t *testing.T) {
 initHappTestDB(t)
 s:=&SettingService{}
 old:="happ://routing/onadd/"+base64.StdEncoding.EncodeToString([]byte(legacyRUFINBase))
 custom:=strings.Replace(legacyRUFINBase,`"ProxySites":[]`,`"ProxySites":["domain:custom.example"]`,1)
 if err:=s.setString("subRoutingRules",old);err!=nil{t.Fatal(err)}
 if err:=s.setString("subJsonRoutingRules",custom);err!=nil{t.Fatal(err)}
 if err:=s.setString("subEnableRouting","false");err!=nil{t.Fatal(err)}
 for i:=0;i<2;i++{if err:=s.UpgradeLegacyRUFIN();err!=nil{t.Fatal(err)}}
 want,err:=CascadeRUFINProfile(nil);if err!=nil{t.Fatal(err)}
 for key,value:=range map[string]string{"subRoutingRules":want,"subJsonRoutingRules":custom,"subEnableRouting":"false"}{
  got,err:=s.getString(key);if err!=nil||got!=value{t.Fatal(key,"migration mismatch",err)}
 }
}

func TestCascadeRUFINKeepsAdblockChoice(t *testing.T) {
 initHappTestDB(t)
 s:=&SettingService{}
 base,err:=CascadeRUFINProfile([]string{"extra.example"});if err!=nil{t.Fatal(err)}
 withAds:=strings.Replace(legacyRUFINBase,`"BlockSites":[]`,`"BlockSites":["geosite:category-ads-all"]`,1)
 if err:=s.setString("subRoutingRules",withAds);err!=nil{t.Fatal(err)}
 for i:=0;i<2;i++{if err:=s.ApplyCascadeRUFIN(base);err!=nil{t.Fatal(err)}}
 for _,key:=range []string{"subRoutingRules","subJsonRoutingRules"}{
  value,err:=s.getString(key);if err!=nil{t.Fatal(err)}
  parsed:=decodeStoredRUFIN(value)
  if !profileHasAdblock(parsed){t.Fatal("AdBlock disappeared",key)}
  if !strings.Contains(value,"happ://routing/onadd/"){t.Fatal("invalid deeplink")}
  found:=false
  for _,rule:=range parsed["DirectSites"].([]any){if rule=="domain:extra.example"{found=true}}
  if !found{t.Fatal("custom cascade domain disappeared")}
 }
 // Explicitly turning the primary profile's AdBlock off must take precedence.
 if err:=s.setString("subRoutingRules",base);err!=nil{t.Fatal(err)}
 if err:=s.ApplyCascadeRUFIN(base);err!=nil{t.Fatal(err)}
 for _,key:=range []string{"subRoutingRules","subJsonRoutingRules"}{
  value,err:=s.getString(key);if err!=nil||value!=base{t.Fatal("AdBlock was re-enabled",key,err)}
 }
}
