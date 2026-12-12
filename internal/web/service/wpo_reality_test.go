package service
import("testing";"github.com/mhsanaei/3x-ui/v3/internal/database/model")
func TestWPORealityTargetChange(t *testing.T){
 a:=&model.Inbound{Protocol:model.VLESS,Port:443,Tag:"in-443-tcp",StreamSettings:`{"security":"reality","realitySettings":{"target":"nginx:9443","serverNames":["node.example.com"]}}`}
 b:=*a
 b.StreamSettings=`{"security":"reality","realitySettings":{"target":"nginx:9443","serverNames":["node.example.com"],"settings":{"fingerprint":"firefox"}}}`
 if changedWPOReality(a,&b){t.Fatal("fingerprint must not trigger target rollback")}
 b.StreamSettings=`{"security":"reality","realitySettings":{"target":"example.org:443","serverNames":["example.org"]}}`
 if !changedWPOReality(a,&b){t.Fatal("missed target change")}
 b.StreamSettings=`{"security":"reality","realitySettings":{"target":"nginx:9443","serverNames":[]}}`
 if verifyWPORealityTarget(b.StreamSettings)==nil{t.Fatal("invalid SNI accepted")}
}
