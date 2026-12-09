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
 if !strings.Contains(entry,"domain:gosuslugi.ru")||!strings.Contains(entry,"domain:avito.ru"){t.Fatal("Russian service rule missing")}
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
		for _, domain := range []string{"domain:ru", "domain:su", "domain:xn--p1ai", "geosite:category-ru", "domain:example.com", "domain:tdm.mos.ru", "domain:rdp-onedash.ru", "domain:my.hip.hosting", "domain:vkuservideo.com", "domain:yastatic.net", "domain:www.msftconnecttest.com"} {
			if !seen[domain] {
				t.Errorf("missing Russian service matcher %s", domain)
			}
		}
		return
	}
	t.Fatal("Russian domain rule missing")
}

func TestCascadeReapplyAfterDomainChange(t *testing.T) {
 old:=spec(t)
 relay,err:=Relay(base,old);if err!=nil{t.Fatal(err)}
 entry,err:=Entry(base,old);if err!=nil{t.Fatal(err)}
 next:=old
 next.ID="0123456789abcdef"
 next.Host="new-exit.example.com"
 next.Secret,err=RelaySecret(relay,next.ID);if err!=nil{t.Fatal(err)}
 if next.Secret==old.Secret{t.Fatal("different route identity reused the old secret")}
 updatedRelay,err:=Relay(relay,next);if err!=nil{t.Fatal(err)}
 updatedEntry,err:=Entry(entry,next);if err!=nil{t.Fatal(err)}
 if strings.Contains(updatedRelay,Prefix+old.ID)||strings.Contains(updatedEntry,Prefix+old.ID){t.Fatal("stale managed route retained")}
 parsedEntry,err:=decode(updatedEntry);if err!=nil{t.Fatal(err)}
 var relayAddress string
 for _,item:=range parsedEntry["outbounds"].([]any){
  outbound:=item.(Object)
  if outbound["tag"]!=Prefix+next.ID+"-exit"{continue}
  settings:=outbound["settings"].(Object)
  relayAddress=settings["servers"].([]any)[0].(Object)["address"].(string)
 }
 if relayAddress!=next.Host{t.Fatalf("stale relay endpoint: %q",relayAddress)}
 if !strings.Contains(updatedEntry,Prefix+next.ID+"-exit-foreign"){t.Fatal("fail-closed foreign rule missing")}
 again,err:=Entry(updatedEntry,next);if err!=nil||again!=updatedEntry{t.Fatal("migration retry not idempotent",err)}
 next.Tags=[]string{old.Tags[0]}
 if _,err:=Entry(entry,next);err==nil{t.Fatal("removed previously protected ingress")}
 // Custom routing references must not be deleted or silently orphaned.
 parsed,err:=decode(entry);if err!=nil{t.Fatal(err)}
 r:=parsed["routing"].(Object)
 r["rules"]=append(r["rules"].([]any),Object{"type":"field","outboundTag":Prefix+old.ID+"-exit","domain":[]string{"domain:custom.example"}})
 custom,err:=marshal(parsed);if err!=nil{t.Fatal(err)}
 next.Tags=old.Tags
 if _,err:=Entry(custom,next);err==nil{t.Fatal("custom reference was orphaned")}
}

func TestLegacyCascadeDeletedInboundRepair(t *testing.T) {
 old:=spec(t)
 raw,err:=Entry(base,old);if err!=nil{t.Fatal(err)}
 cfg,err:=decode(raw);if err!=nil{t.Fatal(err)}
 routing,rules,err:=routing(cfg);if err!=nil{t.Fatal(err)}
 damaged:=[]any{}
 for _,item:=range rules{
  rule:=item.(Object)
  tag,_:=rule["ruleTag"].(string)
  if tag==Prefix+old.ID+"-exit-foreign"{continue}
  if IsManagedEntryRule(tag){delete(rule,"inboundTag")}
  damaged=append(damaged,rule)
 }
 routing["rules"]=damaged
 broken,err:=marshal(cfg);if err!=nil{t.Fatal(err)}
 next:=old;next.ID="0123456789abcdef";next.Host="new.example.com"
 repaired,err:=Entry(broken,next);if err!=nil{t.Fatal(err)}
 if strings.Contains(repaired,Prefix+old.ID)||!strings.Contains(repaired,Prefix+next.ID+"-exit-foreign"){t.Fatal("legacy route was not fully repaired")}
 next.Tags=[]string{"in-443-tcp"}
 if _,err=Entry(broken,next);err==nil{t.Fatal("accepted incomplete ingress")}
 next.Tags=old.Tags
 damaged[0].(Object)["inboundTag"]=[]any{"custom"}
 modified,err:=marshal(cfg);if err!=nil{t.Fatal(err)}
 if _,err=Entry(modified,next);err==nil{t.Fatal("accepted ambiguous custom rule")}
}
