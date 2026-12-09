package service

import (
 "context"
 "crypto/sha256"
 "encoding/json"
 "fmt"
 "strings"
 "sync"

 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/web/cascade"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
)

var cascadeMu sync.Mutex
var cascadePlanMu sync.Mutex
const savedCascadeKey = "wpoCascadeRequest"

type CascadeRequest struct {
 EntryID int `json:"entryId"`
 ExitID int `json:"exitId"`
 Domains []string `json:"domains"`
 Block bool `json:"block"`
}

// ConfigureCascadeNode applies only a narrowly scoped, generated fragment.
// The previous template is restored if runtime reconciliation fails.
func ConfigureCascadeNode(role string, spec cascade.Spec)(string,error){
 cascadeMu.Lock();defer cascadeMu.Unlock()
 setting:=&XraySettingService{}
 core:=&XrayService{}
 if !core.IsXrayRunning(){return "",fmt.Errorf("Xray is not running")}
 old,err:=setting.GetXrayConfigTemplate();if err!=nil{return "",err}
 var next string
 switch role {
 case "relay":
  spec.Secret,err=cascade.RelaySecret(old,spec.ID);if err!=nil{return "",err}
  next,err=cascade.Relay(old,spec)
 case "entry":
  local,localErr:= (&InboundService{}).GetAllInbounds();if localErr!=nil{return "",localErr}
  if len(spec.Tags)==0{return "",fmt.Errorf("no ingress tags")}
  allowed:=map[string]bool{}
  for _,ib:=range local{if ib.NodeID==nil&&ib.Enable&&(ib.Protocol=="vless"||ib.Protocol=="hysteria"){allowed[ib.Tag]=true}}
  for _,tag:=range spec.Tags{if !allowed[tag]{return "",fmt.Errorf("invalid or disabled local inbound")}}
  next,err=cascade.Entry(old,spec)
 default:return "",fmt.Errorf("invalid cascade role")
 }
 if err!=nil{return "",err}
 if next==old{return spec.Secret,nil}
 if err=setting.SaveXraySetting(next);err!=nil{return "",err}
 if err=core.RestartXray(false);err!=nil{
  if restoreErr:=setting.SaveXraySetting(old);restoreErr!=nil{return "",fmt.Errorf("cascade apply and restore failed: %v / %v",err,restoreErr)}
  if restoreErr:=core.RestartXray(false);restoreErr!=nil{return "",fmt.Errorf("cascade apply and restore failed: %v / %v",err,restoreErr)}
  return "",fmt.Errorf("cascade rejected; previous configuration restored: %w",err)
 }
 return spec.Secret,nil
}

func cascadeIdentity(entryID,exitID int)string{
 return fmt.Sprintf("%x",sha256.Sum256([]byte(fmt.Sprintf("wpo-cascade-v2:%d:%d",entryID,exitID))))[:16]
}

func (s *NodeService) SavedCascade()(*CascadeRequest,error){
 row,err:=(&SettingService{}).getSetting(savedCascadeKey)
 if database.IsNotFound(err){return nil,nil}
 if err!=nil{return nil,err}
 var req CascadeRequest
 if err=json.Unmarshal([]byte(row.Value),&req);err!=nil{return nil,err}
 if req.EntryID<=0||req.ExitID<=0||req.EntryID==req.ExitID{return nil,fmt.Errorf("invalid saved cascade")}
 return &req,nil
}

func (s *NodeService) ConfigureCascade(ctx context.Context,req CascadeRequest)error{
 cascadePlanMu.Lock();defer cascadePlanMu.Unlock()
 return s.configureCascade(ctx,req)
}

func (s *NodeService) configureCascade(ctx context.Context,req CascadeRequest)error{
 if req.EntryID<=0||req.ExitID<=0||req.EntryID==req.ExitID{return fmt.Errorf("choose two distinct nodes")}
 entry,err:=s.GetById(req.EntryID);if err!=nil{return err}
 exit,err:=s.GetById(req.ExitID);if err!=nil{return err}
 for _,n:=range []struct{enabled bool;scheme,mode,egress string}{{entry.Enable,entry.Scheme,entry.TlsVerifyMode,entry.OutboundTag},{exit.Enable,exit.Scheme,exit.TlsVerifyMode,exit.OutboundTag}}{
  if !n.enabled||n.scheme!="https"||n.mode!="verify"||n.egress!=""{return fmt.Errorf("cascade requires enabled WPO nodes with verified TLS and direct management API")}
 }
 if strings.EqualFold(entry.Address,exit.Address)||(entry.Guid!=""&&entry.Guid==exit.Guid){return fmt.Errorf("nodes must be distinct")}
 // Logical route identity is independent of hostnames. The node records
 // retain their IDs when an operator explicitly replaces an enrolled node.
 id:=cascadeIdentity(entry.Id,exit.Id)
 from:=runtime.NewRemote(entry,nil);to:=runtime.NewRemote(exit,nil)
 options,err:=from.ListInboundOptions(ctx);if err!=nil{return err}
 tags:=[]string{}
 for _,ib:=range options{if ib.Port==443&&(ib.Protocol=="vless"||ib.Protocol=="hysteria"){tags=append(tags,ib.Tag)}}
 if len(tags)==0{return fmt.Errorf("entry has no supported inbounds on 443")}
 spec:=cascade.Spec{ID:id,Host:strings.ToLower(exit.Address),Tags:tags,Domains:req.Domains,Block:req.Block}
 // Validate all entry rules before creating the relay.
 spec.Secret,err=cascade.NewSecret();if err!=nil{return err}
 if _,err=cascade.Entry(`{"outbounds":[{"tag":"direct","protocol":"freedom"},{"tag":"blocked","protocol":"blackhole"}],"routing":{"rules":[]}}`,spec);err!=nil{return err}
 if !req.Block {
  secret,relayErr:=to.ConfigureCascade(ctx,"relay",spec);if relayErr!=nil{return fmt.Errorf("exit node: %w",relayErr)}
  spec.Secret=secret
 }
 if _,err=from.ConfigureCascade(ctx,"entry",spec);err!=nil{return fmt.Errorf("entry node: %w; relay retained for safe retry",err)}
 raw,err:=json.Marshal(req);if err!=nil{return err}
 return (&SettingService{}).saveSetting(savedCascadeKey,string(raw))
}
