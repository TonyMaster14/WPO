package service

import (
 "encoding/json"
 "testing"

 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
)

func TestWPOProfileHostRetirement(t *testing.T) {
 setupConflictDB(t)
 db:=database.GetDB()
 keep:=model.Node{Name:"Finland",Guid:"guid-keep",Address:"keep.example.com",Enable:true,Scheme:"https",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 gone:=model.Node{Name:"Moscow",Guid:"guid-gone",Address:"gone.example.com",Enable:true,Scheme:"https",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 for _,n:=range []*model.Node{&keep,&gone}{if err:=db.Create(n).Error;err!=nil{t.Fatal(err)}}
 makeIB:=func(n *model.Node)*model.Inbound{
  ib:=&model.Inbound{NodeID:&n.Id,OriginNodeGuid:n.Guid,Enable:true,Port:443,Protocol:model.VLESS,Remark:"VLESS Reality",Tag:nodeTagPrefix(&n.Id)+"in-443-tcp",Settings:`{"clients":[]}`,StreamSettings:`{"network":"tcp","security":"reality"}`}
  if err:=db.Create(ib).Error;err!=nil{t.Fatal(err)}
  return ib
 }
 src,dst:=makeIB(&keep),makeIB(&gone)
 h:=model.Inbound{NodeID:&gone.Id,OriginNodeGuid:gone.Guid,Enable:true,Port:443,Protocol:model.Hysteria,Remark:"Hysteria 2",Tag:nodeTagPrefix(&gone.Id)+"in-443-udp",Settings:`{"clients":[]}`,StreamSettings:`{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}}`}
 if err:=db.Create(&h).Error;err!=nil{t.Fatal(err)}
 user:=model.ClientRecord{Email:"retire-user",UUID:"11111111-1111-4111-8111-111111111111",Auth:"auth-original",SubID:"sub-original",Enable:true}
 if err:=db.Create(&user).Error;err!=nil{t.Fatal(err)}
 for _,id:=range []int{src.Id,dst.Id,h.Id}{if err:=db.Create(&model.ClientInbound{ClientId:user.Id,InboundId:id}).Error;err!=nil{t.Fatal(err)}}
 stat:=xray.ClientTraffic{Email:user.Email,InboundId:dst.Id,Up:123,Down:456,Total:999,Enable:true}
 if err:=db.Create(&stat).Error;err!=nil{t.Fatal(err)}
 hosts:=[]model.Host{
  {Remark:"keep",InboundId:src.Id,NodeGuids:[]string{keep.Guid}},
  {Remark:"gone",InboundId:dst.Id},
  {Remark:"legacy",InboundId:src.Id,NodeGuids:[]string{gone.Guid}},
  {Remark:"mixed",InboundId:src.Id,NodeGuids:[]string{gone.Guid,keep.Guid}},
 }
 for i:=range hosts{if err:=db.Create(&hosts[i]).Error;err!=nil{t.Fatal(err)}}
 balancer:=model.SubBalancer{Remark:"both",Strategy:"leastLoad",Enabled:true,InboundIds:[]int{src.Id,dst.Id},MemberWeights:map[int]float64{dst.Id:1}}
 if err:=db.Create(&balancer).Error;err!=nil{t.Fatal(err)}
 ns:=&NodeService{}
 // An enabled standard node can be explicitly deleted without a separate disable request.
 route:=CascadeRequest{EntryID:gone.Id,ExitID:keep.Id,Block:false}
 storeRoute:=func(){t.Helper();raw,err:=json.Marshal(route);if err!=nil{t.Fatal(err)};if err=(&SettingService{}).saveSetting(savedCascadeKey,string(raw));err!=nil{t.Fatal(err)}}
 storeRoute()
 if err:=ns.Delete(gone.Id);err==nil{t.Fatal("active route deleted")}
 var count int64
 if err:=db.Model(&model.Inbound{}).Where("node_id = ?",gone.Id).Count(&count).Error;err!=nil||count!=2{t.Fatal("failed delete changed profiles",count,err)}
 route.Block=true
 storeRoute()
 exclusive:=model.ClientRecord{Email:"exclusive-retire",UUID:"22222222-2222-4222-8222-222222222222",Enable:true}
 if err:=db.Create(&exclusive).Error;err!=nil{t.Fatal(err)}
 if err:=db.Create(&model.ClientInbound{ClientId:exclusive.Id,InboundId:dst.Id}).Error;err!=nil{t.Fatal(err)}
 if err:=ns.Delete(gone.Id);err==nil{t.Fatal("exclusive user lost access")}
 if saved,err:=ns.SavedCascade();err!=nil||saved==nil||!saved.Block{t.Fatal("rollback lost saved route",err)}
 if err:=db.Create(&model.ClientInbound{ClientId:exclusive.Id,InboundId:src.Id}).Error;err!=nil{t.Fatal(err)}
 if err:=ns.Delete(gone.Id);err!=nil{t.Fatal(err)}
 if err:=db.Model(&model.Node{}).Where("id = ?",gone.Id).Count(&count).Error;err!=nil||count!=0{t.Fatal("node remains",count,err)}
 if err:=db.Model(&model.Inbound{}).Where("node_id = ?",gone.Id).Count(&count).Error;err!=nil||count!=0{t.Fatal("profiles remain",count,err)}
 if saved,err:=ns.SavedCascade();err!=nil||saved!=nil{t.Fatal("dangling cascade",err)}
 if err:=db.Model(&model.ClientInbound{}).Where("client_id = ?",user.Id).Count(&count).Error;err!=nil||count!=1{t.Fatal("surviving membership",count,err)}
 var u model.ClientRecord
 if err:=db.First(&u,user.Id).Error;err!=nil||u.UUID!=user.UUID||u.SubID!=user.SubID||u.Auth!=user.Auth{t.Fatal("user changed",err)}
 if err:=db.First(&stat,stat.Id).Error;err!=nil||stat.InboundId!=src.Id||stat.Up!=123||stat.Down!=456||stat.Total!=999{t.Fatal("counter changed",err)}
 if err:=db.Model(&model.Host{}).Where("id IN ?",[]int{hosts[1].Id,hosts[2].Id}).Count(&count).Error;err!=nil||count!=0{t.Fatal("retired hosts remain",count,err)}
 var mixed model.Host
 if err:=db.First(&mixed,hosts[3].Id).Error;err!=nil||len(mixed.NodeGuids)!=1||mixed.NodeGuids[0]!=keep.Guid{t.Fatal("mixed host lost surviving scope",err)}
 if err:=db.First(&balancer,balancer.Id).Error;err!=nil||len(balancer.InboundIds)!=1||balancer.InboundIds[0]!=src.Id{t.Fatal("balancer not pruned",err)}
 svc:=&InboundService{}
 if changed,err:=svc.setRemoteTrafficLocked(gone.Id,&runtime.TrafficSnapshot{Inbounds:[]*model.Inbound{dst,&h}},false,false);err!=nil||changed{t.Fatal("stale snapshot restored deleted node",changed,err)}
}
