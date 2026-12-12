package wpoprofile
import("testing";"encoding/json")
func TestProfiles(t *testing.T){
 p,err:=List("");if err!=nil||len(p)!=3{t.Fatal(err,len(p))}
 for _,v:=range p{r,err:=Routing(v);if err!=nil{t.Fatal(err)};if v.Warp&&len(r["DirectSites"].([]any))!=0{t.Fatal("direct leak")}}
 if _,err:=Find("","missing");err==nil{t.Fatal("missing profile accepted")}
}
func TestProtectedProfileNormalizesDirect(t *testing.T){
 v:=Profile{ID:"full-warp",Name:"WARP",Rules:`{"DirectSites":["domain:example.org"],"DirectIp":["1.2.3.4"],"BlockSites":[]}`}
 b,_:=json.Marshal([]Profile{v});p,err:=Find(string(b),v.ID);if err!=nil||!p.Warp{t.Fatal(err)}
 r,err:=Routing(p);if err!=nil||len(r["DirectSites"].([]any))!=0||len(r["ProxySites"].([]any))!=1{t.Fatal(r,err)}
}
