package service

import (
 "testing"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
 "gorm.io/gorm"
)

func TestWPOProfileHostEnrollment(t *testing.T) {
 setupHostBindingDB(t)
 db:=database.GetDB()
 source:=model.Node{Name:"Finland",Guid:"guid-fin",Enable:true,Scheme:"https",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 target:=model.Node{Name:"Moscow",Guid:"guid-msk",Enable:true,Scheme:"https",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 if err:=db.Create(&source).Error;err!=nil{t.Fatal(err)}
 if err:=db.Create(&target).Error;err!=nil{t.Fatal(err)}
 makeIB:=func(n *model.Node,protocol model.Protocol,remark,tag,stream string)*model.Inbound{
  ib:=&model.Inbound{NodeID:&n.Id,OriginNodeGuid:n.Guid,Enable:true,Port:443,Protocol:protocol,Remark:remark,Tag:nodeTagPrefix(&n.Id)+tag,Settings:"{\"clients\":[]}",StreamSettings:stream}
  if err:=db.Create(ib).Error;err!=nil{t.Fatal(err)}
  return ib
 }
 vs:=`{"network":"tcp","security":"reality"}`
 hs:=`{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}}`
 v1:=makeIB(&source,model.VLESS,"VLESS Reality","in-443-tcp",vs)
 h1:=makeIB(&source,model.Hysteria,"Hysteria 2","in-443-udp",hs)
 v2:=makeIB(&target,model.VLESS,"VLESS Reality","in-443-tcp",vs)
 h2:=makeIB(&target,model.Hysteria,"Hysteria 2","in-443-udp",hs)
 both:=model.ClientRecord{Email:"both-wpo",UUID:"11111111-1111-4111-8111-111111111111",Auth:"auth-original",SubID:"sub-original",Enable:true,LimitHwid:5}
 vOnly:=model.ClientRecord{Email:"vonly-wpo",UUID:"22222222-2222-4222-8222-222222222222",SubID:"vonly-sub",Enable:true}
 for _,c:=range []*model.ClientRecord{&both,&vOnly}{if err:=db.Create(c).Error;err!=nil{t.Fatal(err)}}
 links:=[]model.ClientInbound{{ClientId:both.Id,InboundId:v1.Id},{ClientId:both.Id,InboundId:h1.Id},{ClientId:vOnly.Id,InboundId:v1.Id}}
 if err:=db.Create(&links).Error;err!=nil{t.Fatal(err)}
 // An already exhausted client must not be re-enabled by enrollment.
 stat:=xray.ClientTraffic{Email:both.Email,InboundId:v1.Id,Enable:false,Total:100,Up:100}
 if err:=db.Create(&stat).Error;err!=nil{t.Fatal(err)}
 apply:=func(ids map[int]struct{})bool{
  t.Helper()
  var added bool
  if err:=db.Transaction(func(tx *gorm.DB)error{var err error;added,err=extendWPOProfileClients(tx,&target,ids);return err});err!=nil{t.Fatal(err)}
  return added
 }
 ids:=map[int]struct{}{v2.Id:{},h2.Id:{}}
 if !apply(ids){t.Fatal("new profiles not populated")}
 for _,check:=range []struct{ib *model.Inbound; want int}{{v2,2},{h2,1}}{
  var row model.Inbound
  if err:=db.First(&row,check.ib.Id).Error;err!=nil{t.Fatal(err)}
  clients,err:=ParseInboundSettingsClients(row.Settings)
  if err!=nil||len(clients)!=check.want{t.Fatal("wrong protocol membership",len(clients),err)}
  for _,c:=range clients{if c.Email==both.Email&&(c.ID!=both.UUID||c.Auth!=both.Auth||c.SubID!=both.SubID||c.Enable){t.Fatal("identity or quota latch changed")}}
  var count int64
  if err:=db.Model(&model.ClientInbound{}).Where("inbound_id = ?",row.Id).Count(&count).Error;err!=nil||count!=int64(check.want){t.Fatal(count,err)}
 }
 if apply(ids){t.Fatal("enrollment not idempotent")}
 if apply(nil){t.Fatal("existing profiles must not be re-enrolled")}
 var current model.ClientRecord
 if err:=db.First(&current,both.Id).Error;err!=nil||current.UUID!=both.UUID||current.Auth!=both.Auth||current.SubID!=both.SubID||current.LimitHwid!=5{t.Fatal("canonical client changed",err)}
 var updated xray.ClientTraffic
 if err:=db.First(&updated,stat.Id).Error;err!=nil||updated.Up!=100{t.Fatal("traffic changed",err)}
}
