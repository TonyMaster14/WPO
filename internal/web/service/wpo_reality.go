package service

import (
 "context"
 "encoding/json"
 "fmt"
 "reflect"
 "strings"
 "time"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
 "gorm.io/gorm"
)

type wpoRealityTarget struct {
 Target string `json:"target"`
 Dest string `json:"dest"`
 Names []string `json:"serverNames"`
 Xver int `json:"xver"`
}
func readWPORealityTarget(raw string)(wpoRealityTarget,bool){
 var v struct{Security string;RealitySettings wpoRealityTarget}
 if json.Unmarshal([]byte(raw),&v)!=nil||v.Security!="reality"{return wpoRealityTarget{},false}
 r:=v.RealitySettings
 if r.Target==""{r.Target=r.Dest};r.Dest=""
 return r,true
}
func changedWPOReality(old,next *model.Inbound)bool{
 if old==nil||next==nil||old.Protocol!=model.VLESS||next.Protocol!=model.VLESS||old.Port!=443||next.Port!=443{return false}
 tag:=old.Tag
 if old.NodeID!=nil{tag=strings.TrimPrefix(tag,fmt.Sprintf("n%d-",*old.NodeID))}
 if tag!="in-443-tcp"{return false}
 a,ok:=readWPORealityTarget(old.StreamSettings);b,ok2:=readWPORealityTarget(next.StreamSettings)
 return ok&&ok2&&!reflect.DeepEqual(a,b)
}
func verifyWPORealityTarget(raw string)error{
 r,ok:=readWPORealityTarget(raw)
 if !ok||r.Target==""||len(r.Names)==0||len(r.Names)>8||r.Xver<0||r.Xver>2{return fmt.Errorf("WPO Reality: invalid target or SNI")}
 for _,name:=range r.Names{
  if name==""||strings.Contains(name,"*"){return fmt.Errorf("WPO Reality: use a concrete SNI")}
  // Only the fixed installer service may be probed on a private address.
  allowPrivate:=r.Target=="nginx:9443"
  result,err:=(&ServerService{}).ScanRealityTarget(r.Target,name,r.Xver,allowPrivate)
  if err!=nil||result==nil||!result.Feasible{return fmt.Errorf("WPO Reality: target/SNI TLS 1.3, HTTP/2, certificate or X25519 verification failed")}
 }
 return nil
}
func restoreWPORealityStream(id int,failed,previous string,nodeID *int)error{
 return runSerializedTx(func(tx *gorm.DB)error{
  r:=tx.Model(&model.Inbound{}).Where("id = ? AND stream_settings = ?",id,failed).Update("stream_settings",previous)
  if r.Error!=nil{return r.Error};if r.RowsAffected!=1{return fmt.Errorf("Reality changed during rollback")}
  if nodeID!=nil{return (&NodeService{}).MarkNodeDirtyTx(tx,*nodeID)}
  return nil
 })
}
func (s *InboundService) applyRemoteWPOReality(previous,next *model.Inbound)error{
 if next.NodeID==nil{return fmt.Errorf("missing WPO node")}
 n,err:=(&NodeService{}).GetById(*next.NodeID)
 if err!=nil||n==nil||!n.Enable{return fmt.Errorf("WPO node unavailable")}
 mgr:=runtime.GetManager();if mgr==nil{return fmt.Errorf("runtime manager unavailable")}
 rt,err:=mgr.RemoteFor(n);if err!=nil{return err}
 ctx,cancel:=context.WithTimeout(context.Background(),100*time.Second);defer cancel()
 built,err:=s.buildInboundForNodePush(database.GetDB(),next);if err!=nil{return err}
 _,err=rt.ReconcileInbound(ctx,built,true)
 if err==nil{return nil}
 if restoreErr:=restoreWPORealityStream(next.Id,next.StreamSettings,previous.StreamSettings,next.NodeID);restoreErr!=nil{return fmt.Errorf("Reality apply failed: %v; rollback failed: %w",err,restoreErr)}
 // Use the newest clients/counters; never write a stale full inbound.
 restored,getErr:=s.GetInbound(next.Id)
 if getErr!=nil{return fmt.Errorf("Reality restored locally; node verification pending: %w",getErr)}
 built,getErr=s.buildInboundForNodePush(database.GetDB(),restored)
 if getErr!=nil{return fmt.Errorf("Reality restored locally; node verification pending: %w",getErr)}
 rt.ForgetPushedInbound(next.Tag)
 rollbackCtx,done:=context.WithTimeout(context.Background(),100*time.Second);defer done()
 if _,restoreErr:=rt.ReconcileInbound(rollbackCtx,built,true);restoreErr!=nil{return fmt.Errorf("Reality restored locally; node verification failed: %w",restoreErr)}
 return fmt.Errorf("WPO Reality apply failed; previous target/SNI restored: %w",err)
}
