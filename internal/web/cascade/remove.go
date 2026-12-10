package cascade

import (
 "encoding/json"
 "strings"
)

// RemoveManaged retires the installer-owned relay, outbound and routing
// fragment from old databases. Keep the independent RU-FIN subscription data
// and every unrelated Xray setting intact.
func RemoveManaged(raw string) (string, bool, error) {
 if !strings.Contains(raw, Prefix) { return raw, false, nil }
 var cfg map[string]json.RawMessage
 if err:=json.Unmarshal([]byte(raw), &cfg);err!=nil{return raw,false,err}
 changed:=false
 managed:=func(tag string)bool{return managedTag(tag,"-exit")||managedTag(tag,"-relay")}
 managedRule:=func(tag string)bool{
  return IsManagedEntryRule(tag)||managedTag(strings.TrimSuffix(tag,"-private"),"-relay")&&strings.HasSuffix(tag,"-private")||managedTag(strings.TrimSuffix(tag,"-direct"),"-relay")&&strings.HasSuffix(tag,"-direct")
 }
 filter:=func(data json.RawMessage,rules bool)(json.RawMessage,error){
  if len(data)==0{return data,nil}
  var items []json.RawMessage
  if err:=json.Unmarshal(data,&items);err!=nil{return nil,err}
  next:=make([]json.RawMessage,0,len(items))
  removed:=false
  for _,item:=range items{
   var v struct{Tag string `json:"tag"`; RuleTag string `json:"ruleTag"`; OutboundTag string `json:"outboundTag"`; InboundTag []string `json:"inboundTag"`}
   if err:=json.Unmarshal(item,&v);err!=nil{return nil,err}
   drop:=!rules&&managed(v.Tag)
   if rules{
    drop=managedRule(v.RuleTag)||managed(v.OutboundTag)
    for _,tag:=range v.InboundTag{if managed(tag){drop=true}}
   }
   if drop{removed=true;continue}
   next=append(next,item)
  }
  if !removed{return data,nil}
  changed=true
  return json.Marshal(next)
 }
 for _,key:=range []string{"inbounds","outbounds"}{
  if data,ok:=cfg[key];ok{next,err:=filter(data,false);if err!=nil{return raw,false,err};cfg[key]=next}
 }
 if data,ok:=cfg["routing"];ok{
  var routing map[string]json.RawMessage
  if err:=json.Unmarshal(data,&routing);err!=nil{return raw,false,err}
  if routing!=nil {
   if rules,ok:=routing["rules"];ok{next,err:=filter(rules,true);if err!=nil{return raw,false,err};routing["rules"]=next}
   if changed{next,err:=json.Marshal(routing);if err!=nil{return raw,false,err};cfg["routing"]=next}
  }
 }
 if !changed{return raw,false,nil}
 next,err:=json.Marshal(cfg)
 return string(next),true,err
}
