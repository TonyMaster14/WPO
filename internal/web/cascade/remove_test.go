package cascade

import (
 "encoding/json"
 "strings"
 "testing"
)
func TestRemoveManagedPreservesDirectConfig(t *testing.T){
 raw:=`{"inbounds":[{"tag":"custom"},{"tag":"wpo-cascade-0123456789abcdef-relay"}],"outbounds":[{"tag":"direct","protocol":"freedom"},{"tag":"wpo-cascade-0123456789abcdef-exit"}],"routing":{"domainStrategy":"IPOnDemand","rules":[{"ruleTag":"wpo-cascade-0123456789abcdef-exit-foreign","outboundTag":"wpo-cascade-0123456789abcdef-exit"},{"ruleTag":"wpo-cascade-0123456789abcdef-relay-direct","inboundTag":["wpo-cascade-0123456789abcdef-relay"],"outboundTag":"direct"},{"ruleTag":"keep","outboundTag":"direct"}]}}`
 out,changed,err:=RemoveManaged(raw)
 if err!=nil||!changed||strings.Contains(out,Prefix){t.Fatal(out,changed,err)}
 var cfg map[string]json.RawMessage
 if err=json.Unmarshal([]byte(out),&cfg);err!=nil{t.Fatal(err)}
 if !strings.Contains(out,"custom")||!strings.Contains(out,"keep")||!strings.Contains(out,"freedom"){t.Fatal(out)}
 again,changed,err:=RemoveManaged(out)
 if err!=nil||changed||again!=out{t.Fatal(again,changed,err)}
}
