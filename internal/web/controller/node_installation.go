package controller

import (
 "errors"
 "strings"
 "sync"
 "time"

 "github.com/gin-gonic/gin"
)

// Installation records are transient display-only state, never connection targets.
type nodeInstallation struct {
 ID int `json:"id"`
 Name string `json:"name"`
 Address string `json:"address"`
 Status string `json:"status"`
 Updated time.Time `json:"-"`
}
var installations = struct {
 sync.Mutex
 next int
 rows map[string]nodeInstallation
}{rows: make(map[string]nodeInstallation)}

func (a *NodeController) listInstallations(c *gin.Context) {
 installations.Lock()
 defer installations.Unlock()
 rows := make([]nodeInstallation, 0, len(installations.rows))
 for address, row := range installations.rows {
  if time.Since(row.Updated) > 2*time.Hour {
   delete(installations.rows, address)
   continue
  }
  rows = append(rows, row)
 }
 jsonObj(c, rows, nil)
}

func (a *NodeController) updateInstallation(c *gin.Context) {
 var req nodeInstallation
 if err := c.ShouldBindJSON(&req); err != nil {
  jsonObj(c, nil, err); return
 }
 req.Address = strings.ToLower(strings.TrimSpace(req.Address))
 req.Name = strings.TrimSpace(req.Name)
 if len(req.Address) == 0 || len(req.Address) > 253 || len(req.Name) == 0 || len(req.Name) > 400 ||
  strings.ContainsAny(req.Address, "/:?#@ \\"){
  jsonObj(c, nil, errors.New("invalid node installation")); return
 }
 installations.Lock()
 defer installations.Unlock()
 old, exists := installations.rows[req.Address]
 switch req.Status {
 case "dismiss":
  if !exists { jsonObj(c, nil, nil); return }
  if old.Status != "installationFailed" { jsonObj(c, nil, errors.New("installation is not failed")); return }
  delete(installations.rows, req.Address)
  jsonObj(c, nil, nil); return
 case "installing":
  if !exists && len(installations.rows) >= 128 {
   jsonObj(c, nil, errors.New("too many pending installations")); return
  }
  if !exists { installations.next--; old.ID = installations.next }
 case "registering", "installationFailed", "complete":
  if !exists { jsonObj(c, nil, nil); return }
 default:
  jsonObj(c, nil, errors.New("invalid installation status")); return
 }
 if req.Status == "complete" {
  delete(installations.rows, req.Address)
 } else {
  req.ID = old.ID
  req.Updated = time.Now()
  installations.rows[req.Address] = req
 }
 jsonObj(c, nil, nil)
}
