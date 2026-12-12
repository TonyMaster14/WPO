package controller

import (
 "encoding/json"
 "net/http"
 "testing"
)

func TestWPOWarpTemplate(t *testing.T){
 raw:=`{"outbounds":[{"tag":"direct","protocol":"freedom"},{"tag":"blocked","protocol":"blackhole"}],"routing":{"rules":[{"inboundTag":["api"],"outboundTag":"api"},{"domain":["example.org"],"outboundTag":"direct"},{"protocol":["bittorrent"],"outboundTag":"blocked"}]}}`
 tpl,err:=parseWPOWarpTemplate(raw);if err!=nil{t.Fatal(err)}
 ob:=map[string]any{"tag":"warp","protocol":"wireguard"}
 if err=tpl.setRoute(ob,true);err!=nil{t.Fatal(err)}
 if !tpl.enabled()||len(tpl.rules)!=5||tpl.rules[0]["outboundTag"]!="api"||tpl.rules[1]["outboundTag"]!="blocked"||tpl.rules[2]["outboundTag"]!="warp"{t.Fatal("incorrect route order")}
 s,err:=tpl.encode();if err!=nil{t.Fatal(err)}
 again,err:=parseWPOWarpTemplate(s);if err!=nil{t.Fatal(err)}
 if err=again.setRoute(ob,true);err!=nil||len(again.rules)!=5||len(again.outbounds)!=4{t.Fatal("not idempotent",err)}
 if err=again.setRoute(nil,false);err!=nil||again.enabled()||len(again.rules)!=4{t.Fatal("disable failed",err)}
}
func TestWPOWarpScope(t *testing.T){
 if !scopeAllows(nodeSyncScopeAllow,"/xray/wpoWarpLocal/:action",http.MethodPost){t.Fatal("node RPC not permitted")}
 if scopeAllows(nodeSyncScopeAllow,"/xray/wpoWarp/:action",http.MethodPost)||scopeAllows(nodeSyncScopeAllow,"/xray/update",http.MethodPost)||scopeAllows(nodeSyncScopeAllow,"/xray/warp/:action",http.MethodPost){t.Fatal("scope widened")}
 if validWPOWarpAction("data")||validWPOWarpAction("reg")||validWPOWarpAction("arbitrary"){t.Fatal("unapproved action")}
}
func TestWPOWarpStatusNoSecrets(t *testing.T){
 b,err:=json.Marshal(wpoWarpStatus{Enabled:true});if err!=nil||string(b)!="{"+"\"enabled\":true}"{t.Fatal(string(b),err)}
}

func TestWPOWarpSelectedTags(t *testing.T){
 for _,tag:=range []string{"in-443-tcp","in-443-udp"}{
  tags,err:=wpoWarpSelectedTags(tag)
  if err!=nil||len(tags)!=1||tags[0]!=tag{t.Fatal(tags,err)}
 }
 if _,err:=wpoWarpSelectedTags("api");err==nil{t.Fatal("unsafe inbound accepted")}
}

func TestWPOWarpGuardSurvivesDisable(t *testing.T) {
 raw:=`{"outbounds":[{"tag":"direct","protocol":"freedom"}],"routing":{"rules":[{"network":"tcp,udp","outboundTag":"direct"}]}}`
 tpl,err:=parseWPOWarpTemplate(raw);if err!=nil{t.Fatal(err)}
 ob:=map[string]any{"tag":"warp","protocol":"wireguard"}
 if err=tpl.setRouteTags(ob,true,wpoWarpTags);err!=nil{t.Fatal(err)}
 if err=tpl.setRouteTags(ob,true,[]string{"in-443-tcp"});err!=nil{t.Fatal(err)}
 if len(tpl.guardedTags())!=2{t.Fatal("lost UDP protection")}
 if err=tpl.setRoute(nil,false);err!=nil{t.Fatal(err)}
 if tpl.enabled()||len(tpl.guardedTags())!=2||tpl.rules[0]["outboundTag"]!=wpoWarpBlockTag{t.Fatal("disabled route leaks")}
}
