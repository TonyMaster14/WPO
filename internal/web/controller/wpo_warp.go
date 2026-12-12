package controller

import (
 "encoding/base64"
 "encoding/json"
 "fmt"
 "net"
 "strconv"
 "sync"
 "time"
 "slices"

 "github.com/gin-gonic/gin"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/util/wireguard"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
 "github.com/mhsanaei/3x-ui/v3/internal/web/service"
 "github.com/mhsanaei/3x-ui/v3/internal/web/service/outbound"
 "github.com/mhsanaei/3x-ui/v3/internal/xray"
)

const wpoWarpRule = "wpo-warp-full"
const wpoWarpGuardRule = "wpo-warp-guard"
const wpoWarpBlockTag = "wpo-warp-block"
var wpoWarpMu sync.Mutex
var wpoWarpTags = []string{"in-443-tcp","in-443-udp"}

type wpoWarpStatus struct {
 Enabled bool "json:\"enabled\""
 Registered bool "json:\"registered,omitempty\""
 Protected bool "json:\"protected,omitempty\""
 Tags []string "json:\"tags,omitempty\""
 Egress *outbound.TestEgressResult "json:\"egress,omitempty\""
}

// The central panel may choose an enabled, direct, verified standard node.
// Node-sync tokens cannot call this central endpoint.
func (a *XraySettingController) wpoWarp(c *gin.Context) {
 action:=c.Param("action")
 if !validWPOWarpAction(action) {jsonMsg(c,"WARP",fmt.Errorf("invalid WARP action"));return}
 id,err:=strconv.Atoi(c.PostForm("nodeId"))
 if err!=nil||id<=0 {jsonMsg(c,"WARP",fmt.Errorf("select a WPO node"));return}
 n,err:=(&service.NodeService{}).GetById(id)
 if err!=nil || n==nil || !n.Enable || n.Scheme!="https" || n.Port!=2053 || n.TlsVerifyMode!="verify" || n.AllowPrivateAddress || n.Transitive || n.OutboundTag!="" || n.Guid=="" || n.InboundSyncMode!="all" {
  jsonMsg(c,"WARP",fmt.Errorf("WARP requires an enabled, verified standard WPO node"));return
 }
 mgr:=runtime.GetManager()
 if mgr==nil {jsonMsg(c,"WARP",fmt.Errorf("runtime manager unavailable"));return}
 r,err:=mgr.RemoteFor(n)
 if err!=nil{jsonMsg(c,"WARP",err);return}
 raw,err:=r.WPOWarp(c.Request.Context(),action,c.PostForm("accept")=="true",c.PostForm("tags"))
 if err!=nil{jsonMsg(c,"WARP",fmt.Errorf("WARP node operation failed: %w",err));return}
 var status wpoWarpStatus
 if err=json.Unmarshal(raw,&status);err!=nil{jsonMsg(c,"WARP",fmt.Errorf("invalid WARP node status"));return}
 jsonObj(c,status,nil)
}

func validWPOWarpAction(action string) bool {
 switch action {case "status","prepare","enable","disable","check":return true}
 return false
}

// Only the dedicated managed operation is allowed for node-sync.
// Never return registration keys, tokens or arbitrary Xray settings.
func (a *XraySettingController) wpoWarpLocal(c *gin.Context) {
 action:=c.Param("action")
 if !validWPOWarpAction(action){jsonMsg(c,"WARP",fmt.Errorf("invalid WARP action"));return}
 var req struct{Accept bool "json:\"accept\""; Tags string "json:\"tags\""}
 if err:=c.ShouldBindJSON(&req);err!=nil {jsonMsg(c,"WARP",fmt.Errorf("invalid WARP request"));return}
 if (action=="enable"||action=="prepare") && !req.Accept {jsonMsg(c,"WARP",fmt.Errorf("Cloudflare terms must be accepted"));return}
 wpoWarpMu.Lock()
 defer wpoWarpMu.Unlock()
 status,err:=a.applyWPOWarp(action,req.Tags)
 // Do not expose upstream registration response bodies or credentials.
 if err!=nil{jsonMsg(c,"WARP",err);return}
 jsonObj(c,status,nil)
}

type wpoWarpTemplate struct {
 raw map[string]json.RawMessage
 outbounds []map[string]any
 routing map[string]json.RawMessage
 rules []map[string]any
}
func parseWPOWarpTemplate(s string)(*wpoWarpTemplate,error){
 t:=&wpoWarpTemplate{}
 if json.Unmarshal([]byte(s),&t.raw)!=nil||t.raw==nil||
 json.Unmarshal(t.raw["outbounds"],&t.outbounds)!=nil||
 json.Unmarshal(t.raw["routing"],&t.routing)!=nil||t.routing==nil||
 json.Unmarshal(t.routing["rules"],&t.rules)!=nil {
  return nil,fmt.Errorf("invalid Xray template")
 }
 return t,nil
}
func (t *wpoWarpTemplate) enabled()bool{
 for _,r:=range t.rules{if r["ruleTag"]==wpoWarpRule&&r["outboundTag"]=="warp"{return true}}
 return false
}
func (t *wpoWarpTemplate) warp()map[string]any{
 for _,o:=range t.outbounds{if o["tag"]=="warp"{return o}}
 return nil
}
func (t *wpoWarpTemplate) encode()(string,error){
 var err error
 if t.raw["outbounds"],err=json.Marshal(t.outbounds);err!=nil{return "",err}
 if t.routing["rules"],err=json.Marshal(t.rules);err!=nil{return "",err}
 if t.raw["routing"],err=json.Marshal(t.routing);err!=nil{return "",err}
 b,err:=json.Marshal(t.raw)
 return string(b),err
}
// Once a listener is protected, disabling WARP or narrowing the selected
// route must not silently restore its ordinary egress.
func (t *wpoWarpTemplate) guardedTags() []string {
 result:=[]string{}
 for _,r:=range t.rules {
  if r["ruleTag"]!=wpoWarpRule && r["ruleTag"]!=wpoWarpGuardRule {continue}
  switch tags:=r["inboundTag"].(type) {
  case []string: for _,tag:=range tags {if slices.Contains(wpoWarpTags,tag)&&!slices.Contains(result,tag){result=append(result,tag)}}
  case []any: for _,v:=range tags {if tag,ok:=v.(string);ok&&slices.Contains(wpoWarpTags,tag)&&!slices.Contains(result,tag){result=append(result,tag)}}
  }
 }
 return result
}
func (t *wpoWarpTemplate) setRoute(ob map[string]any,enabled bool)error{return t.setRouteTags(ob,enabled,wpoWarpTags)}
func (t *wpoWarpTemplate) setRouteTags(ob map[string]any,enabled bool,tags []string)error{
 if existing:=t.warp();existing!=nil && existing["protocol"]!="wireguard"{
  return fmt.Errorf("existing warp tag is not WireGuard")
 }
 if enabled {
  if ob==nil{return fmt.Errorf("missing WARP outbound")}
  out:=make([]map[string]any,0,len(t.outbounds)+1)
  for _,o:=range t.outbounds{if o["tag"]!="warp"{out=append(out,o)}}
  t.outbounds=append(out,ob)
 }
 guarded:=t.guardedTags()
 if enabled {for _,tag:=range tags{if !slices.Contains(guarded,tag){guarded=append(guarded,tag)}}}
 if len(guarded)>0 {
  found:=false
  for _,o:=range t.outbounds{if o["tag"]==wpoWarpBlockTag{if o["protocol"]!="blackhole"{return fmt.Errorf("invalid WARP guard outbound")};found=true}}
  if !found {t.outbounds=append(t.outbounds,map[string]any{"tag":wpoWarpBlockTag,"protocol":"blackhole","settings":map[string]any{}})}
 }
 blocked:=map[string]bool{}
 for _,o:=range t.outbounds{if o["protocol"]=="blackhole"{if tag,ok:=o["tag"].(string);ok{blocked[tag]=true}}}
 priority:=[]map[string]any{}
 rest:=[]map[string]any{}
 for _,r:=range t.rules{
  if r["ruleTag"]==wpoWarpRule||r["ruleTag"]==wpoWarpGuardRule{continue}
  tag,_:=r["outboundTag"].(string)
  if len(guarded)>0 && (tag=="api"||blocked[tag]) {priority=append(priority,r)}else{rest=append(rest,r)}
 }
 if enabled {priority=append(priority,map[string]any{"type":"field","ruleTag":wpoWarpRule,
 "inboundTag":tags,"network":"tcp,udp","outboundTag":"warp"})}
 if len(guarded)>0 {priority=append(priority,map[string]any{"type":"field","ruleTag":wpoWarpGuardRule,"inboundTag":guarded,"network":"tcp,udp","outboundTag":wpoWarpBlockTag})}
 t.rules=append(priority,rest...)
 return nil
}

func (a *XraySettingController) standardWPOWarpInbounds()error{
 var rows []model.Inbound
 if err:=database.GetDB().Where("node_id IS NULL AND enable = ? AND port = ?",true,443).Find(&rows).Error;err!=nil{return fmt.Errorf("cannot read node inbounds")}
 seen:=map[string]bool{}
 for _,ib:=range rows {
  var stream struct{Network string;Security string;HysteriaSettings struct{Version int}}
  if json.Unmarshal([]byte(ib.StreamSettings),&stream)!=nil{continue}
  if ib.Tag=="in-443-tcp"&&ib.Protocol==model.VLESS&&stream.Network=="tcp"&&stream.Security=="reality"{seen[ib.Tag]=true}
  if ib.Tag=="in-443-udp"&&ib.Protocol==model.Hysteria&&stream.Network=="hysteria"&&stream.Security=="tls"&&stream.HysteriaSettings.Version==2{seen[ib.Tag]=true}
 }
 if !seen[wpoWarpTags[0]]||!seen[wpoWarpTags[1]]{return fmt.Errorf("both standard WPO port 443 inbounds must be enabled")}
 return nil
}

func buildWPOWarpOutbound(data map[string]string, raw []byte)(map[string]any,error){
 var response struct{
  Config struct{
   ClientID string "json:\"client_id\""
   Interface struct{Addresses struct{V4 string;V6 string}}
   Peers []struct{PublicKey string "json:\"public_key\"";Endpoint struct{Host string}}
  }
 }
 if json.Unmarshal(raw,&response)!=nil||len(response.Config.Peers)==0{return nil,fmt.Errorf("invalid WARP registration config")}
 c:=response.Config
 peer:=c.Peers[0]
 if _,_,err:=net.SplitHostPort(peer.Endpoint.Host);err!=nil{return nil,fmt.Errorf("invalid WARP endpoint")}
 private,err:=wireguard.KeyToHex(data["private_key"]);if err!=nil||private==""{return nil,fmt.Errorf("invalid WARP private key")}
 public,err:=wireguard.KeyToHex(peer.PublicKey);if err!=nil||public==""{return nil,fmt.Errorf("invalid WARP peer key")}
 addresses:=[]string{}
 if ip:=net.ParseIP(c.Interface.Addresses.V4);ip!=nil&&ip.To4()!=nil{addresses=append(addresses,ip.String()+"/32")}
 if ip:=net.ParseIP(c.Interface.Addresses.V6);ip!=nil&&ip.To4()==nil{addresses=append(addresses,ip.String()+"/128")}
 if len(addresses)==0{return nil,fmt.Errorf("missing WARP interface addresses")}
 clientID:=c.ClientID;if clientID==""{clientID=data["client_id"]}
 b,err:=base64.StdEncoding.DecodeString(clientID);if err!=nil||len(b)!=3{return nil,fmt.Errorf("invalid WARP client ID")}
 reserved:=[]int{int(b[0]),int(b[1]),int(b[2])}
 // Use the same userspace WireGuard transport as the inherited WARP modal.
 return map[string]any{"tag":"warp","protocol":"wireguard","targetStrategy":"ForceIPv4v6",
 "streamSettings":map[string]any{"sockopt":map[string]any{"domainStrategy":"ForceIPv4v6"}},
 "settings":map[string]any{"mtu":1420,"secretKey":data["private_key"],"address":addresses,"reserved":reserved,
 "noKernelTun":true,"peers":[]any{map[string]any{"publicKey":peer.PublicKey,"endpoint":peer.Endpoint.Host}}}},nil
}

func (a *XraySettingController) enrollWPOWarp()(map[string]any,error){
 stored,err:=a.WarpService.GetWarpData()
 if err!=nil{return nil,fmt.Errorf("cannot read WARP registration")}
 data:=map[string]string{}
 var raw string
 if stored!=""&&stored!="{}"&&stored!="null" {
  if json.Unmarshal([]byte(stored),&data)!=nil{return nil,fmt.Errorf("invalid stored WARP account")}
  raw,err=a.WarpService.GetWarpConfig()
 }else{
  priv,pub,keyErr:=wireguard.GenerateWireguardKeypair()
  if keyErr!=nil{return nil,fmt.Errorf("cannot generate WARP keys")}
  var result string
  result,err=a.WarpService.RegWarp(priv,pub)
  if err==nil{
   var registered struct{Data map[string]string;Config json.RawMessage}
   if json.Unmarshal([]byte(result),&registered)!=nil{return nil,fmt.Errorf("invalid WARP registration")}
   data=registered.Data;raw=string(registered.Config)
  }
 }
 if err!=nil{return nil,fmt.Errorf("Cloudflare WARP registration/config request failed")}
 return buildWPOWarpOutbound(data,[]byte(raw))
}
func (a *XraySettingController) checkWPOWarpOutbound(t *wpoWarpTemplate)(*outbound.TestEgressResult,error){
 ob:=t.warp()
 if ob==nil{return nil,fmt.Errorf("WARP outbound missing")}
 b,err:=json.Marshal(ob);if err!=nil{return nil,err}
 all,err:=json.Marshal(t.outbounds);if err!=nil{return nil,err}
 result,err:=a.OutboundService.TestOutbound(string(b),"https://www.cloudflare.com/cdn-cgi/trace",string(all),"http")
 if err!=nil||result==nil||!result.Success||result.Egress==nil||
 (result.Egress.Warp!="on"&&result.Egress.Warp!="plus")||
 !result.Egress.DNSVerified || (result.Egress.IPv4==""&&result.Egress.IPv6=="") ||
 (result.Egress.IPv4!=""&&result.Egress.Warp4!="on"&&result.Egress.Warp4!="plus") ||
 (result.Egress.IPv6!=""&&result.Egress.Warp6!="on"&&result.Egress.Warp6!="plus"){
  return nil,fmt.Errorf("Cloudflare WARP egress not verified")
 }
 return result.Egress,nil
}
func wpoWarpSelectedTags(raw string) ([]string,error) {
 switch raw {
 case "", "both":return append([]string(nil),wpoWarpTags...),nil
 case "in-443-tcp","in-443-udp":return []string{raw},nil
 default:return nil,fmt.Errorf("invalid WARP inbound tag")
 }
}
func (t *wpoWarpTemplate) activeTags() []string {
 for _,r:=range t.rules {
  if r["ruleTag"]!=wpoWarpRule||r["outboundTag"]!="warp"{continue}
  var tags []string
  switch v:=r["inboundTag"].(type){case []any:for _,x:=range v{if tag,ok:=x.(string);ok&&slices.Contains(wpoWarpTags,tag){tags=append(tags,tag)}};case []string:tags=append(tags,v...)}
  return tags
 }
 return nil
}
func (a *XraySettingController) checkWPOWarpRoutes(tags []string)error{return a.verifyWPOWarpRoutes(tags,"warp")}
func (a *XraySettingController) verifyWPOWarpRoutes(tags []string,outboundTag string)error{
 if len(tags)==0{return fmt.Errorf("WARP has no selected inbound")}
 // The process start returns before the gRPC listener is necessarily ready.
 // Retry transient startup failures, without pretending a wrong route is OK.
 targets:=[]struct{IP string;Port int;Network string}{{"1.1.1.1",443,"tcp"},{"2606:4700:4700::1111",443,"tcp"},{"1.1.1.1",53,"udp"},{"2606:4700:4700::1111",53,"udp"}}
 for _,tag:=range tags{for _,target:=range targets{
  verified:=false
  reason:="routing API unavailable"
  for attempt:=0;attempt<4;attempt++{
   result,err:=a.XrayService.TestRoute(xray.RouteTestRequest{InboundTag:tag,IP:target.IP,Port:target.Port,Network:target.Network})
   if err==nil&&result!=nil{
    if result.Matched&&result.OutboundTag==outboundTag{verified=true;break}
    reason="route does not select "+outboundTag
   }
   time.Sleep(500*time.Millisecond)
  }
  if !verified{return fmt.Errorf("live WARP route %s/%s/%s: %s",tag,target.Network,target.IP,reason)}
 }}
 return nil
}
func (a *XraySettingController) applyWPOWarp(action,selected string)(wpoWarpStatus,error){
 raw,err:=a.SettingService.GetXrayConfigTemplate()
 if err!=nil{return wpoWarpStatus{},fmt.Errorf("cannot read Xray config")}
 t,err:=parseWPOWarpTemplate(raw)
 if err!=nil{return wpoWarpStatus{},err}
 status:=wpoWarpStatus{Enabled:t.enabled(),Registered:t.warp()!=nil,Protected:len(t.guardedTags())>0,Tags:t.activeTags()}
 if action=="status"{return status,nil}
 if action=="check"{
  if !status.Registered{return status,fmt.Errorf("WARP outbound is not registered")}
  if status.Enabled {if err=a.checkWPOWarpRoutes(status.Tags);err!=nil{return status,err}}
  status.Egress,err=a.checkWPOWarpOutbound(t)
  return status,err
 }
 if action=="disable"&&!status.Enabled{return status,nil}
 tags,err:=wpoWarpSelectedTags(selected)
 if err!=nil{return status,err}
 if action=="enable"||action=="prepare"{
  if err=a.standardWPOWarpInbounds();err!=nil{return status,err}
  ob,err:=a.enrollWPOWarp();if err!=nil{return status,err}
  if action=="prepare"{
   // Register the real node outbound independently of routing.
   out:=make([]map[string]any,0,len(t.outbounds)+1)
   for _,o:=range t.outbounds{if o["tag"]=="warp"{if o["protocol"]!="wireguard"{return status,fmt.Errorf("existing warp tag is not WireGuard")};continue};out=append(out,o)}
   t.outbounds=append(out,ob)
  }else if err=t.setRouteTags(ob,true,tags);err!=nil{return status,err}
  status.Egress,err=a.checkWPOWarpOutbound(t)
  if err!=nil{return status,err}
 }else if err=t.setRoute(nil,false);err!=nil{return status,err}
 next,err:=t.encode();if err!=nil{return status,err}
 if err=a.XraySettingService.SaveManagedWPOWarpSetting(next);err!=nil{return status,fmt.Errorf("WARP config validation failed")}
 phase:="Xray restart"
 err=a.XrayService.RestartXray(true)
 if err==nil&&t.enabled(){phase="route verification";err=a.checkWPOWarpRoutes(t.activeTags())}
 if err==nil&&!t.enabled()&&len(t.guardedTags())>0{phase="route verification";err=a.verifyWPOWarpRoutes(t.guardedTags(),wpoWarpBlockTag)}
 if err!=nil{
  if phase=="route verification"{phase=err.Error()}
  rollback:=a.XraySettingService.SaveManagedWPOWarpSetting(raw)
  if rollback==nil{rollback=a.XrayService.RestartXray(true)}
  if rollback!=nil{return status,fmt.Errorf("WARP %s failed; rollback failed, inspect node",phase)}
  return status,fmt.Errorf("WARP %s failed; previous config restored",phase)
 }
 status.Enabled=t.enabled();status.Registered=t.warp()!=nil;status.Protected=len(t.guardedTags())>0;status.Tags=t.activeTags()
 return status,nil
}
