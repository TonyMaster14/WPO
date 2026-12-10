package controller

import (
 "encoding/json"
 "net/http"
 "net/http/httptest"
 "strings"
 "testing"

 "github.com/gin-gonic/gin"
)

func TestInstallationDismissAcceptsLegacyForm(t *testing.T) {
 a := &NodeController{}
 router := gin.New()
 router.POST("/installation", a.updateInstallation)
 post := func(contentType, body string, want bool) {
  t.Helper()
  req := httptest.NewRequest(http.MethodPost, "/installation", strings.NewReader(body))
  req.Header.Set("Content-Type", contentType)
  w := httptest.NewRecorder()
  router.ServeHTTP(w, req)
  var resp struct { Success bool `json:"success"` }
  if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || resp.Success != want {
   t.Fatalf("status %d response %s, expected success %v", w.Code, w.Body.String(), want)
  }
 }
 const addr = "dismiss-regression.example.test"
 t.Cleanup(func() { installations.Lock(); delete(installations.rows, addr); installations.Unlock() })
 post("application/json", `{"address":"dismiss-regression.example.test","name":"Moscow","status":"installing"}`, true)
 post("application/x-www-form-urlencoded", "address="+addr+"&name=Moscow&status=installing", false)
 post("application/x-www-form-urlencoded; charset=UTF-8", "address="+addr+"&name=Moscow&status=dismiss", true)
 installations.Lock()
 _, exists := installations.rows[addr]
 installations.Unlock()
 if exists { t.Fatal("pending installation was not removed") }
 post("application/json", `{"address":"dismiss-regression.example.test","name":"Moscow","status":"dismiss"}`, true)
}

func TestInstallationLifecycleCleanup(t *testing.T) {
 a := &NodeController{}
 router := gin.New()
 router.POST("/installation", a.updateInstallation)
 const addr = "lifecycle-cleanup.example.test"
 t.Cleanup(func(){clearNodeInstallation(addr)})
 post := func(status string) {
  t.Helper()
  req := httptest.NewRequest(http.MethodPost, "/installation", strings.NewReader(`{"address":"`+addr+`","name":"Moscow","status":"`+status+`"}`))
  req.Header.Set("Content-Type","application/json")
  w := httptest.NewRecorder()
  router.ServeHTTP(w,req)
  var resp struct { Success bool `json:"success"` }
  if err:=json.Unmarshal(w.Body.Bytes(),&resp);err!=nil||!resp.Success{t.Fatalf("%s: %s",status,w.Body.String())}
 }
 check := func(want bool) {
  t.Helper()
  installations.Lock()
  _,ok:=installations.rows[addr]
  installations.Unlock()
  if ok!=want{t.Fatalf("installation exists=%v want %v",ok,want)}
 }
 post("installing");check(true)
 post("registering");check(true)
 post("complete");check(false)
 post("installing");post("installationFailed");check(true)
 post("dismiss");check(false)
 post("registering");post("installationFailed");post("complete");check(false)
 post("installing");clearNodeInstallation(" LIFECYCLE-CLEANUP.EXAMPLE.TEST ");check(false)
 post("registering");check(false)
}
