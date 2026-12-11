package service

import (
 "testing"

 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "gorm.io/gorm"
)

func TestWPOSharedProfilePortAndNewNode(t *testing.T){
 setupConflictDB(t)
 db:=database.GetDB()
 makeNode:=func(name string)*model.Node{
  n:=&model.Node{Name:name,Guid:"guid-"+name,Address:name+".example.com",Enable:true,Scheme:"https",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
  if err:=db.Create(n).Error;err!=nil{t.Fatal(err)}
  return n
 }
 makeIB:=func(n *model.Node,kind string)*model.Inbound{
  ib:=&model.Inbound{UserId:1,NodeID:&n.Id,OriginNodeGuid:n.Guid,Enable:true,Port:443,Listen:"0.0.0.0",Settings:`{"clients":[]}`}
  if kind=="vless"{ib.Protocol=model.VLESS;ib.Tag=nodeTagPrefix(&n.Id)+"in-443-tcp";ib.StreamSettings=`{"network":"tcp","security":"reality"}`}else{ib.Protocol=model.Hysteria;ib.Tag=nodeTagPrefix(&n.Id)+"in-443-udp";ib.StreamSettings=`{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}}`}
  if err:=db.Create(ib).Error;err!=nil{t.Fatal(err)}
  return ib
 }
 n1,n2:=makeNode("one"),makeNode("two")
 v1,v2,h1,h2:=makeIB(n1,"vless"),makeIB(n2,"vless"),makeIB(n1,"hysteria"),makeIB(n2,"hysteria")
 svc:=&InboundService{}
 if err:=svc.SetWPONetworkPort(1,"vless",9443);err!=nil{t.Fatal(err)}
 check:=func(ib *model.Inbound,port int){
  t.Helper()
  var got model.Inbound
  if err:=db.First(&got,ib.Id).Error;err!=nil{t.Fatal(err)}
  if got.Port!=port||got.Tag!=ib.Tag||got.StreamSettings!=ib.StreamSettings||got.Settings!=ib.Settings{t.Fatalf("replica identity changed: id=%d port=%d tag=%s",got.Id,got.Port,got.Tag)}
 }
 check(v1,9443);check(v2,9443);check(h1,443);check(h2,443)
 n3:=makeNode("three")
 v3,h3:=makeIB(n3,"vless"),makeIB(n3,"hysteria")
 if err:=db.Transaction(func(tx *gorm.DB)error{changed,err:=inheritWPONetworkPorts(tx,n3.Id,map[int]struct{}{v3.Id:{},h3.Id:{}});if err==nil&&!changed{t.Error("new node did not inherit")};return err});err!=nil{t.Fatal(err)}
 check(v3,9443);check(h3,443)
 ids,err:=expandWPONetworkIDs([]int{v1.Id});if err!=nil||len(ids)!=3{t.Fatal(ids,err)}
 profiles,err:=svc.GetWPONetworkProfiles(1)
 if err!=nil||len(profiles)!=2||profiles[0].Nodes!=3||profiles[0].Port!=9443||profiles[1].Port!=443||profiles[0].Mixed{t.Fatal(profiles,err)}
 // A collision on one node must not partially update the rest.
 custom:=model.Inbound{UserId:1,NodeID:&n2.Id,Tag:"custom-8081",Listen:"0.0.0.0",Enable:true,Port:8081,Protocol:model.VLESS,StreamSettings:`{"network":"tcp"}`,Settings:`{"clients":[]}`}
 if err:=db.Create(&custom).Error;err!=nil{t.Fatal(err)}
 if err:=svc.SetWPONetworkPort(1,"vless",8081);err==nil{t.Fatal("port conflict accepted")}
 check(v1,9443);check(v2,9443);check(v3,9443)
 // Saving the original inbound editor is the same atomic network port
 // operation, without changing its ID, keys, or the other protocol.
 var edited model.Inbound
 if err:=db.First(&edited,v1.Id).Error;err!=nil{t.Fatal(err)}
 edited.Port=8181
 if _,_,err:=svc.UpdateInbound(&edited);err!=nil{t.Fatal(err)}
 for _,ib:=range []*model.Inbound{v1,v2,v3}{
  var got model.Inbound
  if err:=db.First(&got,ib.Id).Error;err!=nil{t.Fatal(err)}
  if got.Port!=8181||got.Tag!=ib.Tag{t.Fatalf("port/identity: %d %s",got.Port,got.Tag)}
 }
 check(h1,443);check(h2,443);check(h3,443)
 var count int64
 if err:=db.Model(&model.Inbound{}).Count(&count).Error;err!=nil||count!=7{t.Fatal(count,err)}
}
