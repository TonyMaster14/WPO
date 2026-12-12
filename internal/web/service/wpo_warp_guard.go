package service
import("encoding/json";"fmt";"reflect")
type warpGuardView struct{
 Outbounds []map[string]any `json:"outbounds"`
 Routing struct{Rules []map[string]any `json:"rules"`} `json:"routing"`
}
func protectedWarpParts(v warpGuardView)([]map[string]any,[]map[string]any){
 rules:=[]map[string]any{};out:=[]map[string]any{}
 for _,r:=range v.Routing.Rules{if r["ruleTag"]=="wpo-warp-full"||r["ruleTag"]=="wpo-warp-guard"{rules=append(rules,r)}}
 for _,o:=range v.Outbounds{if o["tag"]=="warp"||o["tag"]=="wpo-warp-block"{out=append(out,o)}}
 return rules,out
}
func validateWPOWarpEdit(old,next string)error{
 var a,b warpGuardView
 if json.Unmarshal([]byte(old),&a)!=nil{return nil}
 ar,ao:=protectedWarpParts(a)
 if len(ar)==0{return nil}
 if json.Unmarshal([]byte(next),&b)!=nil{return fmt.Errorf("invalid WARP protected configuration")}
 br,bo:=protectedWarpParts(b)
 if !reflect.DeepEqual(ar,br)||!reflect.DeepEqual(ao,bo){return fmt.Errorf("Managed WARP routes and outbounds must be changed in WARP settings")}
 // Only API or blackhole routes may precede the protected routing rules.
 blocked:=map[any]bool{"api":true}
 for _,o:=range b.Outbounds{if tag,ok:=o["tag"].(string);ok&&o["protocol"]=="blackhole"{blocked[tag]=true}}
 seen:=0
 for _,r:=range b.Routing.Rules{
  if r["ruleTag"]=="wpo-warp-full"||r["ruleTag"]=="wpo-warp-guard"{seen++;if seen==len(br){break};continue}
  tag,_:=r["outboundTag"].(string);if !blocked[tag]{return fmt.Errorf("Cannot route around managed WARP protection")}
 }
 return nil
}
