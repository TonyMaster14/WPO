package service

import (
 "testing"
 "context"
 "encoding/json"
 "net/http"
 "net/http/httptest"
 "net/url"
 "strconv"
 "sync"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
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

func TestWPOProfileHostEnrollmentSync(t *testing.T) {
 setupConflictDB(t)
 db:=database.GetDB()
 source:=model.Node{Name:"source",Guid:"guid-source-wpo",Enable:true,Scheme:"https",Address:"source.example.com",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 target:=model.Node{Name:"target",Guid:"guid-target-wpo",Enable:true,Scheme:"https",Address:"target.example.com",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 for _,n:=range []*model.Node{&source,&target}{if err:=db.Create(n).Error;err!=nil{t.Fatal(err)}}
 v:=&model.Inbound{Id:1,Tag:"in-443-tcp",Port:443,Enable:true,Protocol:model.VLESS,Remark:"VLESS Reality",Settings:`{"clients":[],"decryption":"none"}`,StreamSettings:`{"network":"tcp","security":"reality"}`}
 h:=&model.Inbound{Id:2,Tag:"in-443-udp",Port:443,Enable:true,Protocol:model.Hysteria,Remark:"Hysteria 2",Settings:`{"clients":[],"version":2}`,StreamSettings:`{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}}`}
 snap:=&runtime.TrafficSnapshot{Inbounds:[]*model.Inbound{v,h}}
 svc:=&InboundService{}
 if _,err:=svc.setRemoteTrafficLocked(source.Id,snap,false,false);err!=nil{t.Fatal(err)}
 var srcRows []model.Inbound
 if err:=db.Where("node_id = ?",source.Id).Find(&srcRows).Error;err!=nil||len(srcRows)!=2{t.Fatal("source adoption",len(srcRows),err)}
 c:=model.ClientRecord{Email:"wpo-sync-client",UUID:"33333333-3333-4333-8333-333333333333",Auth:"auth-original-sync",SubID:"sub-sync",Enable:true}
 if err:=db.Create(&c).Error;err!=nil{t.Fatal(err)}
 for _,ib:=range srcRows{if err:=db.Create(&model.ClientInbound{ClientId:c.Id,InboundId:ib.Id}).Error;err!=nil{t.Fatal(err)}}
 if changed,err:=svc.setRemoteTrafficLocked(target.Id,snap,false,false);err!=nil||!changed{t.Fatal("target adoption",changed,err)}
 if err:=db.First(&target,target.Id).Error;err!=nil||!target.ConfigDirty{t.Fatal("target not queued for sync",err)}
 var dstRows []model.Inbound
 if err:=db.Where("node_id = ?",target.Id).Find(&dstRows).Error;err!=nil||len(dstRows)!=2{t.Fatal("target profile adoption",len(dstRows),err)}
 if n:=linkCount(t,db,c.Email);n!=4{t.Fatalf("expected four real links, got %d",n)}
 // A stale empty response must not erase the just-created memberships.
 if _,err:=svc.setRemoteTrafficLocked(target.Id,snap,true,false);err!=nil{t.Fatal(err)}
 if n:=linkCount(t,db,c.Email);n!=4{t.Fatalf("stale snapshot dropped links: %d",n)}
 var mu sync.Mutex
 pushed:=map[string]string{}
 writeOK:=func(w http.ResponseWriter,obj any){
  w.Header().Set("Content-Type","application/json")
  _=json.NewEncoder(w).Encode(map[string]any{"success":true,"obj":obj})
 }
 mux:=http.NewServeMux()
 mux.HandleFunc("/panel/api/inbounds/list",func(w http.ResponseWriter,r *http.Request){writeOK(w,[]*model.Inbound{v,h})})
 mux.HandleFunc("/panel/api/inbounds/update/",func(w http.ResponseWriter,r *http.Request){
  if err:=r.ParseForm();err!=nil{http.Error(w,err.Error(),400);return}
  mu.Lock();pushed[r.URL.Path]=r.PostForm.Get("settings");mu.Unlock()
  writeOK(w,nil)
 })
 server:=httptest.NewServer(mux);t.Cleanup(server.Close)
 u,err:=url.Parse(server.URL);if err!=nil{t.Fatal(err)}
 port,err:=strconv.Atoi(u.Port());if err!=nil{t.Fatal(err)}
 testRemote:=target
 testRemote.Scheme="http";testRemote.Address=u.Hostname();testRemote.Port=port;testRemote.AllowPrivateAddress=true;testRemote.ApiToken="test";testRemote.BasePath="/"
 rt:=runtime.NewRemote(&testRemote,nil)
 if err=svc.ReconcileNode(context.Background(),rt,&target);err!=nil{t.Fatal(err)}
 mu.Lock()
 defer mu.Unlock()
 if len(pushed)!=2{t.Fatalf("want two delivered profiles, got %d",len(pushed))}
 for _,raw:=range pushed{
  clients,err:=ParseInboundSettingsClients(raw)
  if err!=nil||len(clients)!=1{t.Fatal("invalid pushed membership",len(clients),err)}
  if clients[0].ID!=c.UUID||clients[0].Auth!=c.Auth||clients[0].SubID!=c.SubID{t.Fatal("pushed identity changed")}
 }
}

func TestWPOProfileHostEnrollmentProtectsPartialSnapshot(t *testing.T) {
 setupConflictDB(t)
 db:=database.GetDB()
 node:=model.Node{Name:"guard",Guid:"guid-wpo-guard",Enable:true,Scheme:"https",Address:"guard.example.com",Port:2053,TlsVerifyMode:"verify",InboundSyncMode:"all"}
 if err:=db.Create(&node).Error;err!=nil{t.Fatal(err)}
 settings:=`{"clients":[{"email":"guard-a","id":"11111111-1111-4111-8111-111111111111","enable":true},{"email":"guard-b","id":"22222222-2222-4222-8222-222222222222","enable":true}]}`
 v:=&model.Inbound{Id:1,Tag:"in-443-tcp",Port:443,Enable:true,Protocol:model.VLESS,Remark:"VLESS Reality",Settings:settings,StreamSettings:`{"network":"tcp","security":"reality"}`}
 h:=&model.Inbound{Id:2,Tag:"in-443-udp",Port:443,Enable:true,Protocol:model.Hysteria,Remark:"Hysteria 2",Settings:`{"clients":[],"version":2}`,StreamSettings:`{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}}`}
 svc:=&InboundService{}
 if _,err:=svc.setRemoteTrafficLocked(node.Id,&runtime.TrafficSnapshot{Inbounds:[]*model.Inbound{v,h}},false,false);err!=nil{t.Fatal(err)}
 if n:=linkCount(t,db,"guard-b");n!=1{t.Fatal("missing seed link",n)}
 partial:=*v
 partial.Settings=`{"clients":[{"email":"guard-a","id":"11111111-1111-4111-8111-111111111111","enable":true}]}`
 if _,err:=svc.setRemoteTrafficLocked(node.Id,&runtime.TrafficSnapshot{Inbounds:[]*model.Inbound{&partial}},false,false);err!=nil{t.Fatal(err)}
 if n:=linkCount(t,db,"guard-b");n!=1{t.Fatal("partial snapshot deleted client",n)}
 var rows []model.Inbound
 if err:=db.Where("node_id = ?",node.Id).Find(&rows).Error;err!=nil||len(rows)!=2{t.Fatal("partial snapshot deleted profile",len(rows),err)}
 if err:=db.First(&node,node.Id).Error;err!=nil||!node.ConfigDirty{t.Fatal("not scheduled for reconciliation",err)}
}
