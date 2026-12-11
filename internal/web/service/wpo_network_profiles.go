package service

import (
 "fmt"
 "strconv"

 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "gorm.io/gorm"
)

// The two user-managed profiles own the desired listener ports. Per-node
// inbound rows are implementation replicas: they retain local credentials,
// IDs, membership, host links and traffic for existing subscription clients.
type WPONetworkProfile struct {
 Kind string `json:"kind"`
 Port int `json:"port"`
 ReplicaIDs []int `json:"replicaIds"`
 Nodes int `json:"nodes"`
 Pending int `json:"pending"`
 Mixed bool `json:"mixed"`
}

type wpoNetworkReplica struct {
 Inbound model.Inbound
 Node model.Node
 Kind string
}

func wpoNetworkReplicas(tx *gorm.DB,userID int)([]wpoNetworkReplica,error){
 var nodes []model.Node
 if err:=tx.Find(&nodes).Error;err!=nil{return nil,err}
 byID:=map[int]model.Node{}
 guids:=map[string]int{}
 for _,n:=range nodes{if n.Guid!=""{guids[n.Guid]++}}
 for _,n:=range nodes{if isRetirableWPONode(&n)&&!n.Transitive&&guids[n.Guid]==1{byID[n.Id]=n}}
 var rows []model.Inbound
 q:=tx.Where("node_id IS NOT NULL")
 if userID>0{q=q.Where("user_id = ?",userID)}
 if err:=q.Order("id ASC").Find(&rows).Error;err!=nil{return nil,err}
 out:=[]wpoNetworkReplica{}
 for _,ib:=range rows{
  kind:=wpoIngressKind(&ib)
  n,ok:=byID[*ib.NodeID]
  if kind!=""&&ok&&ib.OriginNodeGuid==n.Guid{out=append(out,wpoNetworkReplica{ib,n,kind})}
 }
 return out,nil
}

func wpoProfilePortKey(userID int,kind string)string{
 return fmt.Sprintf("wpoNetworkPort.%d.%s",userID,kind)
}

func readWPOProfilePort(tx *gorm.DB,userID int,kind string,replicas []wpoNetworkReplica)(int,bool,error){
 var setting model.Setting
 err:=tx.Where("key = ?",wpoProfilePortKey(userID,kind)).First(&setting).Error
 if err==nil{
  port,e:=strconv.Atoi(setting.Value)
  if e!=nil||!wpoPortSupported(port){return 0,false,fmt.Errorf("invalid saved WPO port")}
  return port,true,nil
 }
 if !database.IsNotFound(err){return 0,false,err}
 for _,r:=range replicas{if r.Kind==kind&&r.Inbound.UserId==userID&&wpoPortSupported(r.Inbound.Port){return r.Inbound.Port,false,nil}}
 return 443,false,nil
}

func writeWPOProfilePort(tx *gorm.DB,userID int,kind string,port int)error{
 key:=wpoProfilePortKey(userID,kind)
 var setting model.Setting
 err:=tx.Where("key = ?",key).First(&setting).Error
 if database.IsNotFound(err){return tx.Create(&model.Setting{Key:key,Value:strconv.Itoa(port)}).Error}
 if err!=nil{return err}
 return tx.Model(&setting).Update("value",strconv.Itoa(port)).Error
}

// The default is inherited from the earliest managed profile. Saving a port
// explicitly updates ALL its replicas in one DB transaction, not just a
// representative row. Disabled/offline nodes retain the desired configuration.
func (s *InboundService) SetWPONetworkPort(userID int,kind string,port int)error{
 if userID<=0||(kind!="vless"&&kind!="hysteria")||!wpoPortSupported(port){return fmt.Errorf("invalid WPO profile or port")}
 err:=runSerializedTx(func(tx *gorm.DB)error{
  return setWPONetworkPortTx(tx,userID,kind,port,0)
 })
 if err==nil{InvalidateSubData()}
 return err
}

// Use the same transaction as the original inbound editor. The edited row
// must belong to this shared profile, otherwise no other node may be changed.
func setWPONetworkPortTx(tx *gorm.DB,userID int,kind string,port,editedID int)error{
 if !wpoPortSupported(port){return fmt.Errorf("invalid WPO port")}
 rows,err:=wpoNetworkReplicas(tx,userID);if err!=nil{return err}
 seen:=map[int]bool{}
 found:=editedID==0
 for _,r:=range rows{
  if r.Kind!=kind{continue}
  if r.Inbound.Id==editedID{found=true}
  if seen[r.Node.Id]{return fmt.Errorf("node %s has duplicate WPO profiles",r.Node.Name)}
  seen[r.Node.Id]=true
  if err:=checkWPOReplicaPort(tx,r.Inbound,port);err!=nil{return fmt.Errorf("%s: %w",r.Node.Name,err)}
 }
 if !found{return fmt.Errorf("inbound is not a managed WPO profile")}
 for _,r:=range rows{
  if r.Kind!=kind||r.Inbound.Port==port{continue}
  if err:=setWPOReplicaPort(tx,r,port);err!=nil{return err}
  if err:=(&NodeService{}).MarkNodeDirtyTx(tx,r.Node.Id);err!=nil{return err}
 }
 return writeWPOProfilePort(tx,userID,kind,port)
}

func checkWPOReplicaPort(tx *gorm.DB,ib model.Inbound,port int)error{
 if ib.Port==port{return nil}
 ib.Port=port
 conflict,err:=checkPortConflictTx(tx,&ib,ib.Id)
 if err!=nil{return err}
 if conflict!=nil{return fmt.Errorf("%s",conflict.String())}
 return nil
}

func setWPOReplicaPort(tx *gorm.DB,r wpoNetworkReplica,port int)error{
 if r.Inbound.Port==port{return nil}
 if err:=tx.Model(&model.Inbound{}).Where("id = ?",r.Inbound.Id).Update("port",port).Error;err!=nil{return err}
 // Host port zero already inherits the listener. Only direct endpoint hosts
 // explicitly pinned to the previous listener move; unrelated CDN/proxy
 // overrides keep their independent ports.
 return tx.Model(&model.Host{}).Where("inbound_id = ? AND port = ? AND (address = ? OR address = ?)",r.Inbound.Id,r.Inbound.Port,"",r.Node.Address).Update("port",port).Error
}

func (s *InboundService) GetWPONetworkProfiles(userID int)([]WPONetworkProfile,error){
 tx:=database.GetDB()
 rows,err:=wpoNetworkReplicas(tx,userID);if err!=nil{return nil,err}
 out:=[]WPONetworkProfile{}
 active:=len(rows)>0
 for _,kind:=range []string{"vless","hysteria"}{
  port,saved,err:=readWPOProfilePort(tx,userID,kind,rows);if err!=nil{return nil,err}
  active=active||saved
  p:=WPONetworkProfile{Kind:kind,Port:port,ReplicaIDs:[]int{}}
  nodes:=map[int]bool{}
  for _,r:=range rows{
   if r.Kind!=kind{continue}
   p.ReplicaIDs=append(p.ReplicaIDs,r.Inbound.Id)
   p.Mixed=p.Mixed||r.Inbound.Port!=port||nodes[r.Node.Id]
   if !nodes[r.Node.Id]{
    p.Nodes++
    if !r.Node.Enable||r.Node.Status!="online"||r.Node.ConfigDirty||r.Node.XrayState!="running"{p.Pending++}
   }
   nodes[r.Node.Id]=true
  }
  out=append(out,p)
 }
 if !active{return []WPONetworkProfile{},nil}
 return out,nil
}

// Onboarding seeds the shared profile if this is the first node, then copies
// the desired port into subsequent replicas before the next reconcile. No
// new user-managed profile is created.
func inheritWPONetworkPorts(tx *gorm.DB,nodeID int,newIDs map[int]struct{})(bool,error){
 rows,err:=wpoNetworkReplicas(tx,0);if err!=nil{return false,err}
 changed:=false
 for _,r:=range rows{
  if r.Node.Id!=nodeID{continue}
  if _,ok:=newIDs[r.Inbound.Id];!ok{continue}
  port,saved,err:=readWPOProfilePort(tx,r.Inbound.UserId,r.Kind,rows);if err!=nil{return false,err}
  if !saved{if err:=writeWPOProfilePort(tx,r.Inbound.UserId,r.Kind,port);err!=nil{return false,err}}
  if r.Inbound.Port==port{continue}
  if err:=checkWPOReplicaPort(tx,r.Inbound,port);err!=nil{return false,err}
  if err:=setWPOReplicaPort(tx,r,port);err!=nil{return false,err}
  changed=true
 }
 return changed,nil
}

// User-level membership operations on one WPO profile target all of its
// managed replicas. Non-WPO and local inbounds retain ordinary semantics.
func expandWPONetworkIDs(ids []int)([]int,error){
 if len(ids)==0{return ids,nil}
 rows,err:=wpoNetworkReplicas(database.GetDB(),0);if err!=nil{return nil,err}
 type profileKey struct{userID int;kind string}
 wanted:=map[profileKey]bool{}
 seen:=map[int]bool{}
 out:=append([]int(nil),ids...)
 for _,id:=range ids{seen[id]=true}
 for _,r:=range rows{if seen[r.Inbound.Id]{wanted[profileKey{r.Inbound.UserId,r.Kind}]=true}}
 for _,r:=range rows{
  if wanted[profileKey{r.Inbound.UserId,r.Kind}]&&!seen[r.Inbound.Id]{out=append(out,r.Inbound.Id);seen[r.Inbound.Id]=true}
 }
 return out,nil
}
