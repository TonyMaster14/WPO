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
