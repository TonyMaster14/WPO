package service

import (
 "context"
 "encoding/json"
 "fmt"
 "strings"
 "sync"

 "github.com/mhsanaei/3x-ui/v3/internal/crypto/nodetoken"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
 "gorm.io/gorm"
)

// Replacement is explicit and targets an existing offline logical record.
// Never infer that two servers are the same from a name or country.
type WPOReplacementRequest struct {
 ExpectedAddress string `json:"expectedAddress"`
 Address string `json:"address"`
 ApiToken string `json:"apiToken"`
}

var wpoReplaceMu sync.Mutex

func rebaseWPOValue(v string, old, next string) string {
 if strings.EqualFold(v,old) {return next}
 prefix:="/etc/letsencrypt/live/"+old+"/"
 if strings.HasPrefix(v,prefix) {
  switch strings.TrimPrefix(v,prefix) {
  case "cert.pem","chain.pem","fullchain.pem","privkey.pem":
   return "/etc/letsencrypt/live/"+next+"/"+strings.TrimPrefix(v,prefix)
  }
 }
 return v
}

func rebaseWPOStream(raw,old,next string)(string,error){
 var cfg map[string]any
 if err:=json.Unmarshal([]byte(raw),&cfg);err!=nil{return "",err}
 if cfg==nil{return "",fmt.Errorf("missing stream settings")}
 var visit func(any)
 visit=func(value any){
  switch item:=value.(type){
  case map[string]any:
   for key,val:=range item{
    switch key{
    case "serverName","address","host","certificateFile","keyFile":
     if s,ok:=val.(string);ok{item[key]=rebaseWPOValue(s,old,next)}
    case "serverNames":
     if list,ok:=val.([]any);ok{for i,x:=range list{if s,ok:=x.(string);ok{list[i]=rebaseWPOValue(s,old,next)}}}
    default:visit(val)
    }
   }
  case []any:for _,x:=range item{visit(x)}
  }
 }
 visit(cfg)
 b,err:=json.Marshal(cfg)
 return string(b),err
}

func wpoPair(rows []*model.Inbound)(map[model.Protocol]*model.Inbound,error){
 if len(rows)!=2{return nil,fmt.Errorf("replacement supports exactly two standard WPO inbounds")}
 out:=map[model.Protocol]*model.Inbound{}
 for _,ib:=range rows{
  if ib==nil||ib.Port!=443||!ib.Enable||(ib.Protocol!=model.VLESS&&ib.Protocol!=model.Hysteria)||out[ib.Protocol]!=nil{return nil,fmt.Errorf("replacement requires one VLESS and one Hysteria inbound on port 443")}
  out[ib.Protocol]=ib
 }
 return out,nil
}

func (s *NodeService) ReplaceWPO(ctx context.Context,id int,req WPOReplacementRequest)(*NodeView,error){
 wpoReplaceMu.Lock();defer wpoReplaceMu.Unlock()
 old,err:=s.GetById(id);if err!=nil{return nil,err}
 if old.Address!=req.ExpectedAddress||old.Scheme!="https"||old.Port!=2053||old.TlsVerifyMode!="verify"||old.OutboundTag!=""||old.InboundSyncMode!="all"||old.AllowPrivateAddress{return nil,fmt.Errorf("replacement requires an unchanged standard WPO node record")}
 if old.Enable&&old.Status!="offline"{return nil,fmt.Errorf("old node must be offline or disabled")}
 // Use the previous node ID and its name; do not make a duplicate.
 token:=strings.TrimSpace(req.ApiToken)
 if token==""{return nil,fmt.Errorf("new node token is required")}
 candidate:=*old
 candidate.Address=req.Address
 candidate.ApiToken=token
 candidate.Enable=true
 if err=s.normalize(&candidate);err!=nil{return nil,err}
 // A reachable different old server must never be silently taken over.
 if p,e:=s.Probe(ctx,old);e==nil&&p.Status=="online"&&old.Enable{return nil,fmt.Errorf("old node is reachable; disable it explicitly before replacement")}
 probe,err:=s.Probe(ctx,&candidate);if err!=nil{return nil,fmt.Errorf("new node verification failed: %w",err)}
 if probe.Guid==""||probe.XrayState!="running"{return nil,fmt.Errorf("new node identity or Xray not ready")}
 db:=database.GetDB()
 var conflicts int64
 if err=db.Model(&model.Node{}).Where("id <> ? AND (address = ? OR guid = ?)",id,candidate.Address,probe.Guid).Count(&conflicts).Error;err!=nil{return nil,err}
 if conflicts!=0{return nil,fmt.Errorf("new node is already registered")}
 masterGuid,err:=(&SettingService{}).GetPanelGuid();if err!=nil{return nil,err}
 if masterGuid==probe.Guid{return nil,fmt.Errorf("cannot register panel itself as a node")}
 candidate.Guid=probe.Guid
 rt:=runtime.NewRemote(&candidate,nil)
 snap,err:=rt.FetchTrafficSnapshot(ctx);if err!=nil{return nil,err}
 target,err:=wpoPair(snap.Inbounds);if err!=nil{return nil,err}
 for _,ib:=range target{
  var settings struct{Clients []json.RawMessage `json:"clients"`}
  if ib.NodeID!=nil||len(ib.ClientStats)!=0||json.Unmarshal([]byte(ib.Settings),&settings)!=nil||len(settings.Clients)!=0{return nil,fmt.Errorf("replacement target must be a fresh, empty WPO node")}
 }
 var central []*model.Inbound
 if err=db.Where("node_id = ?",id).Find(&central).Error;err!=nil{return nil,err}
 saved,err:=wpoPair(central);if err!=nil{return nil,err}
 // Prepare both inbounds before committing any change. Keep keys, clients,
 // subscription identities and IDs; only rebase known endpoint fields.
 prepared:=make([]*model.Inbound,0,2)
 inboundService:=&InboundService{}
 for _,protocol:=range []model.Protocol{model.VLESS,model.Hysteria}{
  ib:=saved[protocol]
  built,err:=inboundService.buildInboundForNodePush(db,ib);if err!=nil{return nil,err}
  built.StreamSettings,err=rebaseWPOStream(built.StreamSettings,old.Address,candidate.Address);if err!=nil{return nil,err}
  built.ShareAddr=rebaseWPOValue(built.ShareAddr,old.Address,candidate.Address)
  built.OriginNodeGuid=probe.Guid
  prepared=append(prepared,built)
 }
 // The old record remains unchanged if either push fails. The new server
 // may need to be reinstalled before retry; never erase an active server.
 for _,ib:=range prepared{
  if err=rt.UpdateInbound(ctx,target[ib.Protocol],ib);err!=nil{return nil,fmt.Errorf("new node rejected restored inbound: %w",err)}
 }
 enc,err:=nodetoken.Encrypt(id,token);if err!=nil{return nil,err}
 if err=db.Transaction(func(tx *gorm.DB)error{
  result:=tx.Model(&model.Node{}).Where("id = ? AND address = ? AND (enable = ? OR status = ?)",id,old.Address,false,"offline").Updates(map[string]any{
   "address":candidate.Address,"api_token":enc,"guid":probe.Guid,"enable":true,"status":"unknown","last_heartbeat":0,
   "inbounds_adopted_at":0,"last_error":"","down_notified":false,
  })
  if result.Error!=nil{return result.Error}
  if result.RowsAffected!=1{return fmt.Errorf("old node changed during replacement")}
  for _,ib:=range prepared{
   if err:=tx.Model(&model.Inbound{}).Where("id = ? AND node_id = ?",ib.Id,id).Updates(map[string]any{
    "share_addr":ib.ShareAddr,"stream_settings":ib.StreamSettings,"origin_node_guid":probe.Guid,
   }).Error;err!=nil{return err}
   var hosts []model.Host
   if err:=tx.Where("inbound_id = ?",ib.Id).Find(&hosts).Error;err!=nil{return err}
   for _,host:=range hosts{
    updates:=map[string]any{"address":rebaseWPOValue(host.Address,old.Address,candidate.Address),"sni":rebaseWPOValue(host.Sni,old.Address,candidate.Address),"host_header":rebaseWPOValue(host.HostHeader,old.Address,candidate.Address),"verify_peer_cert_by_name":rebaseWPOValue(host.VerifyPeerCertByName,old.Address,candidate.Address)}
    for i,v:=range host.Snis{host.Snis[i]=rebaseWPOValue(v,old.Address,candidate.Address)}
    b,e:=json.Marshal(host.Snis);if e!=nil{return e};updates["snis"]=string(b)
    if err:=tx.Model(&model.Host{}).Where("id = ?",host.Id).Updates(updates).Error;err!=nil{return err}
   }
  }
  return s.MarkNodeDirtyTx(tx,id)
 });err!=nil{return nil,err}
 if mgr:=runtime.GetManager();mgr!=nil{mgr.InvalidateNode(id)}
 return s.GetViewById(id)
}
