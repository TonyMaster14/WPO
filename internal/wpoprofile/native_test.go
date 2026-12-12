package wpoprofile
import "testing"
func TestNativeRoutingPreservesOrder(t *testing.T){
 p:=Profile{Warp:true,Rules:`{"routing":{"domainStrategy":"IPOnDemand","rules":[{"type":"field","domain":["domain:example.org"],"outboundTag":"direct"},{"type":"field","ip":["1.2.3.4"],"outboundTag":"blocked"}]},"outbounds":[{"tag":"private","settings":{"secretKey":"never-copy"}}]}`}
 r,yes,err:=Native(p);if err!=nil||!yes{t.Fatal(err)}
 rules:=r["rules"].([]any)
 if rules[0].(map[string]any)["outboundTag"]!="proxy"||rules[1].(map[string]any)["outboundTag"]!="block"||len(rules)!=3{t.Fatal(rules)}
 if r["domainStrategy"]!="AsIs"{t.Fatal(r)}
 p.Rules=`{"routing":{"rules":[{"type":"field","domain":["domain:example.org"],"outboundTag":"foreign"}]}}`
 if _,_,err:=Native(p);err==nil{t.Fatal("unknown outbound accepted")}
}
