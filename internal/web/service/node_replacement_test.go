package service

import (
 "encoding/json"
 "testing"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
)

func TestWPOReplacementRebasePreservesKeys(t *testing.T){
 raw:=`{"realitySettings":{"serverNames":["old.example.com"],"privateKey":"old.example.com","settings":{"serverName":"old.example.com"}},"tlsSettings":{"certificates":[{"certificateFile":"/etc/letsencrypt/live/old.example.com/fullchain.pem"}]},"other":"old.example.com"}`
 out,err:=rebaseWPOStream(raw,"old.example.com","new.example.com");if err!=nil{t.Fatal(err)}
 var cfg map[string]any;if err=json.Unmarshal([]byte(out),&cfg);err!=nil{t.Fatal(err)}
 reality:=cfg["realitySettings"].(map[string]any)
 if reality["privateKey"]!="old.example.com"||cfg["other"]!="old.example.com"{t.Fatal("unrelated values changed")}
 if reality["serverNames"].([]any)[0]!="new.example.com"||reality["settings"].(map[string]any)["serverName"]!="new.example.com"{t.Fatal("SNI not updated")}
 if cfg["tlsSettings"].(map[string]any)["certificates"].([]any)[0].(map[string]any)["certificateFile"]!="/etc/letsencrypt/live/new.example.com/fullchain.pem"{t.Fatal("certificate path not updated")}
 if rebaseWPOValue("old.example.com.unrelated.test","old.example.com","new.example.com")!="old.example.com.unrelated.test"{t.Fatal("unrelated host changed")}
}

func TestWPOReplacementPairValidation(t *testing.T){
 v:=&model.Inbound{Id:9,Port:443,Enable:true,Protocol:model.VLESS}
 h:=&model.Inbound{Id:10,Port:443,Enable:true,Protocol:model.Hysteria}
 if pair,err:=wpoPair([]*model.Inbound{v,h});err!=nil||pair[model.VLESS].Id!=9{t.Fatal(pair,err)}
 if _,err:=wpoPair([]*model.Inbound{v,v});err==nil{t.Fatal("duplicate protocol accepted")}
 if _,err:=wpoPair([]*model.Inbound{v,h,h});err==nil{t.Fatal("extra inbound accepted")}
}
