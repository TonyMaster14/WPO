// Package cascade builds isolated, server-side WPO cascade configuration fragments.
package cascade

import (
 "crypto/rand"
 "encoding/hex"
 "encoding/json"
 "fmt"
 "regexp"
 "strings"
)

const Prefix = "wpo-cascade-"
const Port = 999

type Object = map[string]any
type Spec struct {
 ID string `json:"id"`
 Host string `json:"host"`
 Secret string `json:"secret,omitempty"`
 Tags []string `json:"tags,omitempty"`
 Domains []string `json:"domains,omitempty"`
 Block bool `json:"block,omitempty"`
}

var idPattern = regexp.MustCompile("^[a-f0-9]{16}$")
var domainPattern = regexp.MustCompile("^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
var uuidPattern = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")

func NewSecret() (string,error) {
 var b [16]byte
 if _,err:=rand.Read(b[:]);err!=nil{return "",err}
 b[6]=(b[6]&15)|64; b[8]=(b[8]&63)|128
 x:=hex.EncodeToString(b[:]); return x[:8]+"-"+x[8:12]+"-"+x[12:16]+"-"+x[16:20]+"-"+x[20:],nil
}

func (s Spec) Validate() error {
 if !idPattern.MatchString(s.ID)||!domainPattern.MatchString(s.Host)||!strings.Contains(s.Host,".")||strings.Contains(s.Host,".."){return fmt.Errorf("invalid cascade identity or hostname")}
 if !uuidPattern.MatchString(s.Secret){return fmt.Errorf("invalid relay credential")}
 return nil
}

func decode(raw string)(Object,error){
 var cfg Object
 if err:=json.Unmarshal([]byte(raw),&cfg);err!=nil{return nil,err}
 if cfg==nil{return nil,fmt.Errorf("empty Xray config")}
 return cfg,nil
}
func array(o Object,key string)([]any,error){
 if o[key]==nil{return nil,nil}; a,ok:=o[key].([]any);if !ok{return nil,fmt.Errorf("%s must be an array",key)};return a,nil
}
func without(items []any,key,value string)[]any{
 out:=make([]any,0,len(items));for _,item:=range items{m,ok:=item.(map[string]any);if !ok||m[key]!=value{out=append(out,item)}};return out
}
func routing(cfg Object)(Object,[]any,error){
 r,ok:=cfg["routing"].(map[string]any)
 if !ok{return nil,nil,fmt.Errorf("missing routing configuration")}
 a,e:=array(r,"rules");return r,a,e
}
func hasOutbound(items []any,tag,protocol string)bool{
 for _,item:=range items{if m,ok:=item.(map[string]any);ok&&m["tag"]==tag&&m["protocol"]==protocol{return true}}
 return false
}
func marshal(cfg Object)(string,error){b,e:=json.Marshal(cfg);return string(b),e}

// Relay places its private client in the template, not the user database or subscription.
func Relay(raw string,s Spec)(string,error){
 if e:=s.Validate();e!=nil{return "",e}
 cfg,e:=decode(raw);if e!=nil{return "",e}
 obs,e:=array(cfg,"outbounds");if e!=nil{return "",e}
 if !hasOutbound(obs,"direct","freedom")||!hasOutbound(obs,"blocked","blackhole"){return "",fmt.Errorf("required direct/blocked outbounds are missing")}
 ibs,e:=array(cfg,"inbounds");if e!=nil{return "",e}
 tag:=Prefix+s.ID+"-relay"
 for _,v:=range ibs{if m,ok:=v.(map[string]any);ok&&m["tag"]!=tag&&m["port"]==float64(Port){return "",fmt.Errorf("relay port already occupied")}}
 path:="/etc/letsencrypt/live/"+s.Host+"/"
 cfg["inbounds"]=append(without(ibs,"tag",tag),Object{"tag":tag,"listen":"0.0.0.0","port":Port,"protocol":"vless","settings":Object{"decryption":"none","clients":[]Object{{"id":s.Secret}}},"streamSettings":Object{"network":"tcp","security":"tls","tlsSettings":Object{"certificates":[]Object{{"certificateFile":path+"fullchain.pem","keyFile":path+"privkey.pem"}}}}})
 r,rules,e:=routing(cfg);if e!=nil{return "",e}
 rules=without(without(rules,"ruleTag",tag+"-private"),"ruleTag",tag+"-direct")
 r["rules"]=append([]any{Object{"type":"field","ruleTag":tag+"-private","inboundTag":[]string{tag},"ip":[]string{"geoip:private"},"outboundTag":"blocked"},Object{"type":"field","ruleTag":tag+"-direct","inboundTag":[]string{tag},"outboundTag":"direct"}},rules...)
 return marshal(cfg)
}

// Entry modifies only explicitly chosen inbound tags. Foreign traffic has a
// single outbound and no direct fallback; blocking retains that invariant.
func Entry(raw string,s Spec)(string,error){
 if e:=s.Validate();e!=nil{return "",e}
 if len(s.Tags)==0||len(s.Tags)>64{return "",fmt.Errorf("select at least one inbound")}
 for _,tag:=range s.Tags{if tag==""||tag=="api"||strings.HasPrefix(tag,Prefix){return "",fmt.Errorf("invalid inbound tag")}}
 if len(s.Domains)>500{return "",fmt.Errorf("too many domain rules")}
 domains:=[]string{"domain:ru","domain:su","domain:xn--p1ai","domain:gosuslugi.ru","domain:avito.ru"}
 for _,d:=range s.Domains{d=strings.ToLower(strings.TrimSpace(d));if !domainPattern.MatchString(d)||strings.Contains(d,"..")||!strings.Contains(d,"."){return "",fmt.Errorf("invalid Russian domain")};domains=append(domains,"domain:"+d)}
 cfg,e:=decode(raw);if e!=nil{return "",e}
 obs,e:=array(cfg,"outbounds");if e!=nil{return "",e}
 if !hasOutbound(obs,"direct","freedom")||!hasOutbound(obs,"blocked","blackhole"){return "",fmt.Errorf("required direct/blocked outbounds are missing")}
 tag:=Prefix+s.ID+"-exit"
 for _,v:=range obs{if m,ok:=v.(map[string]any);ok{if t,ok:=m["tag"].(string);ok&&strings.HasPrefix(t,Prefix)&&t!=tag{return "",fmt.Errorf("another cascade already exists on entry")}}}
 outbound:=Object{"tag":tag,"protocol":"vless","settings":Object{"address":s.Host,"port":Port,"id":s.Secret,"encryption":"none"},"streamSettings":Object{"network":"tcp","security":"tls","tlsSettings":Object{"serverName":s.Host,"allowInsecure":false}}}
 if s.Block{outbound=Object{"tag":tag,"protocol":"blackhole","settings":Object{}}}
 cfg["outbounds"]=append(without(obs,"tag",tag),outbound)
 r,rules,e:=routing(cfg);if e!=nil{return "",e}
 for _,suffix:=range []string{"-private","-torrent","-ru","-ru-ip","-foreign"}{rules=without(rules,"ruleTag",tag+suffix)}
 scoped:=func(suffix,target string,extra Object)Object{m:=Object{"type":"field","ruleTag":tag+suffix,"inboundTag":s.Tags,"outboundTag":target};for k,v:=range extra{m[k]=v};return m}
 r["rules"]=append([]any{scoped("-private","blocked",Object{"ip":[]string{"geoip:private"}}),scoped("-torrent","blocked",Object{"protocol":[]string{"bittorrent"}}),scoped("-ru","direct",Object{"domain":domains}),scoped("-ru-ip","direct",Object{"ip":[]string{"geoip:ru"}}),scoped("-foreign",tag,nil)},rules...)
 return marshal(cfg)
}

// RelaySecret preserves the credential across a retry.
func RelaySecret(raw,id string)(string,error){
 cfg,e:=decode(raw);if e!=nil{return "",e}
 ibs,e:=array(cfg,"inbounds");if e!=nil{return "",e}
 for _,v:=range ibs{
  m,ok:=v.(map[string]any);if !ok||m["tag"]!=Prefix+id+"-relay"{continue}
  settings,ok:=m["settings"].(map[string]any);if !ok{return "",fmt.Errorf("invalid existing relay")}
  clients,e:=array(settings,"clients");if e!=nil||len(clients)!=1{return "",fmt.Errorf("invalid existing relay client")}
  c,ok:=clients[0].(map[string]any);if !ok{return "",fmt.Errorf("invalid existing relay client")}
  secret,_:=c["id"].(string);if !uuidPattern.MatchString(secret){return "",fmt.Errorf("invalid existing relay credential")};return secret,nil
 }
 return NewSecret()
}
