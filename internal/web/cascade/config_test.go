package cascade
import("encoding/json";"testing";"strings")
const base = `{"inbounds":[{"tag":"api","port":62789}],"outbounds":[{"tag":"direct","protocol":"freedom"},{"tag":"blocked","protocol":"blackhole"}],"routing":{"rules":[{"type":"field","inboundTag":["api"],"outboundTag":"api"}]}}`
func spec(t *testing.T)Spec{t.Helper();s,e:=NewSecret();if e!=nil{t.Fatal(e)};return Spec{ID:"abcdef0123456789",Host:"exit.example.com",Secret:s,Tags:[]string{"in-443-tcp","in-443-udp"},Domains:[]string{"example.com"}}}
func TestEntryFailClosed(t *testing.T){s:=spec(t);raw,e:=Entry(base,s);if e!=nil{t.Fatal(e)};var c Object;if e=json.Unmarshal([]byte(raw),&c);e!=nil{t.Fatal(e)};r:=c["routing"].(map[string]any)["rules"].([]any);if len(r)!=6{t.Fatalf("wrong count %d",len(r))};if r[4].(map[string]any)["outboundTag"]!=Prefix+s.ID+"-exit"{t.Fatal("foreign traffic must use relay")};if r[5].(map[string]any)["outboundTag"]!="api"{t.Fatal("API rule lost")};again,e:=Entry(raw,s);if e!=nil||again!=raw{t.Fatal("retry is not idempotent",e)};s.Block=true;blocked,e:=Entry(raw,s);if e!=nil||strings.Contains(blocked,s.Secret){t.Fatal("blocked entry retains relay credential",e)}}
func TestRelay(t *testing.T){s:=spec(t);r,e:=Relay(base,s);if e!=nil{t.Fatal(e)};got,e:=RelaySecret(r,s.ID);if e!=nil||got!=s.Secret{t.Fatal("credential lost",e)};r2,e:=Relay(r,s);if e!=nil||r!=r2{t.Fatal("retry is not idempotent",e)};if _,e=Relay(strings.Replace(base,"62789","9999",1),s);e==nil{t.Fatal("port conflict accepted")}}
func TestRejectInvalid(t *testing.T){s:=spec(t);s.Tags=[]string{"api"};if _,e:=Entry(base,s);e==nil{t.Fatal("API routing accepted")};s=spec(t);s.Host="../evil";if _,e:=Relay(base,s);e==nil{t.Fatal("unsafe host accepted")}}

func TestShadowsocksBridge(t *testing.T){
 s:=spec(t); relay,e:=Relay(base,s);if e!=nil{t.Fatal(e)}
 entry,e:=Entry(base,s);if e!=nil{t.Fatal(e)}
 a,e:=decode(relay);if e!=nil{t.Fatal(e)}
 b,e:=decode(entry);if e!=nil{t.Fatal(e)}
 in:=a["inbounds"].([]any)[1].(map[string]any)
 out:=b["outbounds"].([]any)[2].(map[string]any)
 if in["protocol"]!="shadowsocks"||out["protocol"]!="shadowsocks"||in["port"]!=float64(Port){t.Fatal("bridge mismatch")}
 server:=out["settings"].(map[string]any)["servers"].([]any)[0].(map[string]any)
 if server["password"]!=s.Secret||server["method"]!=Method||server["port"]!=float64(Port){t.Fatal("bridge credential mismatch")}
 if strings.Contains(entry,"gosuslugi")||strings.Contains(entry,"avito"){t.Fatal("unexpected service rule")}
}

func TestEntryResolvesDomainsForIPRules(t *testing.T){
 s:=spec(t);raw,e:=Entry(base,s);if e!=nil{t.Fatal(e)}
 cfg,e:=decode(raw);if e!=nil{t.Fatal(e)}
 if cfg["routing"].(map[string]any)["domainStrategy"]!="IPOnDemand"{t.Fatal("IP-based routing requires DNS resolution")}
}

func TestRussianServiceDomainsOnEntry(t *testing.T) {
	s := spec(t)
	raw, err := Entry(base, s)
	if err != nil {
		t.Fatal(err)
	}
	cfg, err := decode(raw)
	if err != nil {
		t.Fatal(err)
	}
	rules := cfg["routing"].(Object)["rules"].([]any)
	for _, item := range rules {
		rule := item.(Object)
		if rule["outboundTag"] == Prefix+s.ID+"-exit" {
			t.Fatal("foreign catch-all precedes the Russian domain rule")
		}
		if rule["ruleTag"] != Prefix+s.ID+"-exit-ru" {
			continue
		}
		if rule["outboundTag"] != "direct" {
			t.Fatal("Russian domains must exit on the entry node")
		}
		seen := map[string]bool{}
		for _, domain := range rule["domain"].([]any) {
			seen[domain.(string)] = true
		}
		for _, domain := range []string{"domain:ru", "domain:su", "domain:xn--p1ai", "geosite:category-ru", "domain:2ip.io", "domain:example.com"} {
			if !seen[domain] {
				t.Errorf("missing Russian service matcher %s", domain)
			}
		}
		return
	}
	t.Fatal("Russian domain rule missing")
}
