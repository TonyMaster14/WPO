package service

import (
 "encoding/json"
 "fmt"
 "strings"
 "time"

 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
 "gorm.io/gorm"
)

// Limit automatic membership to direct, verified, full-sync WPO nodes.
func wpoAutoAttachNode(n *model.Node) bool {
 return n != nil && n.Enable && n.Guid != "" && n.Scheme == "https" &&
  n.Port == 2053 && n.TlsVerifyMode == "verify" && n.OutboundTag == "" &&
  n.InboundSyncMode == "all"
}

func wpoPortSupported(port int) bool {
 switch port { case 443, 9443, 8081, 8181, 9090, 10000: return true }
 return false
}

// The installer tags identify the connection, not its current listening port.
func wpoIngressKind(ib *model.Inbound) string {
 if ib == nil { return "" }
 tag := strings.TrimPrefix(ib.Tag, nodeTagPrefix(ib.NodeID))
 var stream struct {
  Network string
  Security string
  HysteriaSettings struct { Version int }
 }
 if json.Unmarshal([]byte(ib.StreamSettings), &stream) != nil { return "" }
 switch {
 case ib.Protocol == model.VLESS && tag == "in-443-tcp" &&
  stream.Network == "tcp" && stream.Security == "reality":
  return "vless"
 case ib.Protocol == model.Hysteria && tag == "in-443-udp" &&
  stream.Network == "hysteria" && stream.Security == "tls" && stream.HysteriaSettings.Version == 2:
  return "hysteria"
 }
 return ""
}

func wpoProfile(ib *model.Inbound) string {
 if ib == nil || !ib.Enable || ib.NodeID == nil { return "" }
 return wpoIngressKind(ib)
}

// Copy membership from matching profiles, not credentials from a remote node.
// Existing canonical clients and counters stay untouched. Each link carries
// its per-inbound flow override. Never re-add intentionally detached users on
// later syncs: callers pass only IDs newly adopted in this transaction.
func extendWPOProfileClients(tx *gorm.DB, node *model.Node, newlyAdopted map[int]struct{}) (bool,error) {
 if !wpoAutoAttachNode(node) || len(newlyAdopted)==0 { return false,nil }
 var profiles []model.Inbound
 if err:=tx.Where("node_id IS NOT NULL AND enable = ?",true).Order("id ASC").Find(&profiles).Error;err!=nil{return false,err}
 var sources []model.Node
 if err:=tx.Where("enable = ? AND scheme = ? AND port = ? AND tls_verify_mode = ? AND inbound_sync_mode = ?",true,"https",2053,"verify","all").Find(&sources).Error;err!=nil{return false,err}
 trusted:=map[int]string{}
 guidCounts:=map[string]int{}
 for i:=range sources {if wpoAutoAttachNode(&sources[i]) {trusted[sources[i].Id]=sources[i].Guid;guidCounts[sources[i].Guid]++}}
 if guidCounts[node.Guid]!=1{return false,nil}
 changed:=false
 for i:=range profiles {
  target:=&profiles[i]
  if _,ok:=newlyAdopted[target.Id];!ok || *target.NodeID!=node.Id || target.OriginNodeGuid!=node.Guid {continue}
  kind:=wpoProfile(target);if kind==""{continue}
  existing,err:=ParseInboundSettingsClients(target.Settings);if err!=nil{return false,err}
  if len(existing)!=0 {continue}
  var count int64
  if err=tx.Model(&model.ClientInbound{}).Where("inbound_id = ?",target.Id).Count(&count).Error;err!=nil{return false,err}
  if count!=0 {continue}
  sourceIDs:=[]int{}
  for j:=range profiles {
   src:=&profiles[j]
   guid:=trusted[*src.NodeID]
   if *src.NodeID!=node.Id && guid!="" && guidCounts[guid]==1 && src.OriginNodeGuid==guid && wpoProfile(src)==kind {sourceIDs=append(sourceIDs,src.Id)}
  }
  if len(sourceIDs)==0{continue}
  type joined struct { model.ClientRecord; FlowOverride string }
  var records []joined
  if err=tx.Table("clients").Select("clients.*, client_inbounds.flow_override AS flow_override").
   Joins("JOIN client_inbounds ON client_inbounds.client_id = clients.id").
   Where("client_inbounds.inbound_id IN ?",sourceIDs).
   Order("client_inbounds.inbound_id ASC, clients.id ASC").Find(&records).Error;err!=nil{return false,err}
  clients:=[]model.Client{}
  links:=[]model.ClientInbound{}
  seen:=map[int]bool{}
  for _,record:=range records {
   if seen[record.Id] || isClientEmailTombstoned(record.Email) {continue}
   seen[record.Id]=true
   c:=record.ToClient()
   if (kind=="vless" && c.ID=="") || (kind=="hysteria" && c.Auth=="") {return false,fmt.Errorf("WPO profile enrollment: existing client credential is missing")}
   c.Flow=record.FlowOverride
   wire:=clientWithInboundFlow(*c,target)
   var traffic xray.ClientTraffic
   // Preserve the shared quota latch and activation deadline.
   result:=tx.Where("email = ?",c.Email).Limit(1).Find(&traffic)
   if result.Error!=nil{return false,result.Error}
   if result.RowsAffected>0 {
    wire.Enable=wire.Enable && traffic.Enable && masterLimitsAllowClient(&traffic,time.Now().UnixMilli(),0,0)
    wire.ExpiryTime=mergeActivationExpiry(traffic.ExpiryTime,wire.ExpiryTime)
   }
   clients=append(clients,wire)
   links=append(links,model.ClientInbound{ClientId:record.Id,InboundId:target.Id,FlowOverride:wire.Flow})
  }
  if len(links)==0{continue}
  var settings map[string]json.RawMessage
  if err=json.Unmarshal([]byte(target.Settings),&settings);err!=nil{return false,err}
  if settings==nil{return false,fmt.Errorf("WPO profile enrollment: invalid settings")}
  settings["clients"],err=json.Marshal(clients);if err!=nil{return false,err}
  raw,err:=json.Marshal(settings);if err!=nil{return false,err}
  if err=tx.CreateInBatches(&links,200).Error;err!=nil{return false,err}
  if err=tx.Model(&model.Inbound{}).Where("id = ?",target.Id).Update("settings",string(raw)).Error;err!=nil{return false,err}
  changed=true
 }
 return changed,nil
}

// Only installer-reserved ingress tags are protected from automatic sweeps.
func protectedWPORemoteTag(tag,prefix string)bool{
 tag=strings.TrimPrefix(tag,prefix)
 return tag=="in-443-tcp" || tag=="in-443-udp"
}

// Standard WPO nodes are downstream replicas. A partial client snapshot must
// not remove the panel's canonical memberships. Explicit panel edits already
// change the central links before reconciliation, so they are not resurrected.
func wpoSnapshotDropsClients(tx *gorm.DB,id int,settings string)(bool,error){
 reported,valid:=snapshotAttachedEmails(settings)
 var expected []string
 if err:=tx.Table("clients").Joins("JOIN client_inbounds ON client_inbounds.client_id = clients.id").
  Where("client_inbounds.inbound_id = ?",id).Pluck("clients.email",&expected).Error;err!=nil{return false,err}
 if !valid{return len(expected)>0,nil}
 for _,email:=range expected{if _,ok:=reported[strings.ToLower(email)];!ok{return true,nil}}
 return false,nil
}
