package service

import (
 "encoding/json"
 "fmt"
 "slices"

 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
 "gorm.io/gorm"
)

// The enrollment checks also identify the installer-managed direct nodes.
// Explicit deletion retires standard WPO replicas even when the node is enabled.
func isRetirableWPONode(n *model.Node) bool {
 if n==nil||n.Id<=0||n.AllowPrivateAddress{return false}
 candidate:=*n
 candidate.Enable=true
 return wpoAutoAttachNode(&candidate)
}

func clearRetiredWPOCascade(tx *gorm.DB,id int) error {
 var row model.Setting
 err:=tx.Where("key = ?",savedCascadeKey).First(&row).Error
 if database.IsNotFound(err){return nil}
 if err!=nil{return err}
 var route CascadeRequest
 if err=json.Unmarshal([]byte(row.Value),&route);err!=nil{return fmt.Errorf("не удалось проверить сохранённый каскад: %w",err)}
 if route.EntryID!=id&&route.ExitID!=id{return nil}
 if !route.Block{return fmt.Errorf("сначала отключите активный каскад")}
 return tx.Delete(&row).Error
}

// Retire central replicas only. Do not send destructive calls to a
// VPS or erase user identities, quotas, devices, or surviving host groups.
func retireWPOInbounds(tx *gorm.DB,n *model.Node,rows []model.Inbound) error {
 if !isRetirableWPONode(n){return fmt.Errorf("нода не является стандартной WPO нодой")}
 var peers int64
 if err:=tx.Model(&model.Node{}).Where("guid = ? AND id <> ?",n.Guid,n.Id).Count(&peers).Error;err!=nil{return err}
 if peers!=0{return fmt.Errorf("GUID ноды не уникален; автоматическое удаление недоступно")}
 if err:=clearRetiredWPOCascade(tx,n.Id);err!=nil{return err}
 ids:=make([]int,0,len(rows))
 kinds:=map[string]bool{}
 for i:=range rows {
  ib:=rows[i]
  // A disabled standard inbound can also be retired. Its original shape,
  // ownership and tag must still match the reserved installer profile.
  ib.Enable=true
  kind:=wpoProfile(&ib)
  if kind==""||ib.OriginNodeGuid!=n.Guid||ib.NodeID==nil||*ib.NodeID!=n.Id||kinds[kind]{
   return fmt.Errorf("нода содержит нестандартные подключения; сначала удалите или отвяжите их")
  }
  kinds[kind]=true
  ids=append(ids,ib.Id)
 }
 if len(ids)==0{return nil}
 // Do not silently leave a subscriber without an available membership.
 var exclusive int64
 if err:=tx.Model(&model.ClientInbound{}).
  Where("inbound_id IN ?",ids).
  Where("NOT EXISTS (SELECT 1 FROM client_inbounds AS other JOIN inbounds AS ib ON ib.id = other.inbound_id WHERE other.client_id = client_inbounds.client_id AND other.inbound_id NOT IN ?)",ids).
  Count(&exclusive).Error;err!=nil{return err}
 if exclusive>0{return fmt.Errorf("у ноды есть пользователи без других подключений; сначала привяжите их к оставшейся ноде")}
 // Rehome a shared master traffic counter without touching its values.
 var stats []xray.ClientTraffic
 if err:=tx.Where("inbound_id IN ?",ids).Find(&stats).Error;err!=nil{return err}
 for _,stat:=range stats {
  var surviving []int
  if err:=tx.Table("client_inbounds").Select("client_inbounds.inbound_id").
   Joins("JOIN clients ON clients.id = client_inbounds.client_id").
   Joins("JOIN inbounds ON inbounds.id = client_inbounds.inbound_id").
   Where("clients.email = ? AND client_inbounds.inbound_id NOT IN ?",stat.Email,ids).
   Order("client_inbounds.inbound_id ASC").Limit(1).Pluck("client_inbounds.inbound_id",&surviving).Error;err!=nil{return err}
  if len(surviving)==0{return fmt.Errorf("не удалось сохранить привязку счётчика пользователя; проверьте подключения")}
  if err:=tx.Model(&xray.ClientTraffic{}).Where("id = ?",stat.Id).Update("inbound_id",surviving[0]).Error;err!=nil{return err}
 }
 // Preserve fail-closed tombstones for explicitly bound hosts. Never turn
 // an old GUID-only host into a wildcard when its last selected node goes.
 if _,err:=database.DeleteHosts(tx,"inbound_id IN ?",ids);err!=nil{return err}
 var hosts []model.Host
 if err:=tx.Find(&hosts).Error;err!=nil{return err}
 for _,host:=range hosts {
  if !slices.Contains(host.NodeGuids,n.Guid){continue}
  remaining:=slices.DeleteFunc(host.NodeGuids,func(guid string)bool{return guid==n.Guid})
  if len(remaining)==0{
   if _,err:=database.DeleteHosts(tx,"id = ?",host.Id);err!=nil{return err}
  }else{
   host.NodeGuids=remaining
   if err:=tx.Save(&host).Error;err!=nil{return err}
  }
 }
 var balancers []model.SubBalancer
 if err:=tx.Find(&balancers).Error;err!=nil{return err}
 for _,b:=range balancers {
  before:=len(b.InboundIds)
  b.InboundIds=slices.DeleteFunc(b.InboundIds,func(id int)bool{return slices.Contains(ids,id)})
  if before==len(b.InboundIds){continue}
  for _,id:=range ids{delete(b.MemberWeights,id)}
  if len(b.InboundIds)==0{b.Enabled=false}
  if err:=tx.Save(&b).Error;err!=nil{return err}
 }
 for _,id:=range ids {
  if err:=(&ClientService{}).DetachInbound(tx,id);err!=nil{return err}
 }
 return tx.Where("id IN ? AND node_id = ?",ids,n.Id).Delete(&model.Inbound{}).Error
}
