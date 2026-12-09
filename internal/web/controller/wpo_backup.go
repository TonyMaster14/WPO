package controller

import (
 "context"
 "io"
 "net"
 "net/http"
 "os"
 "time"

 "github.com/gin-gonic/gin"
)

const backupSocket = "/run/wpo-backup/agent.sock"
const backupLimit = 256 * 1024 * 1024

func wpoBackupClient() *http.Client {
 return &http.Client{Timeout: 10 * time.Minute, Transport: &http.Transport{
  DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
   return (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, "unix", backupSocket)
  },
  DisableKeepAlives: true,
 }}
}

func (a *ServerController) fullBackupAvailable(c *gin.Context) {
 info, err := os.Stat(backupSocket)
 available := err == nil && info.Mode()&os.ModeSocket != 0
 if available {
  conn, dialErr := net.DialTimeout("unix", backupSocket, 2*time.Second)
  available = dialErr == nil
  if conn != nil { _ = conn.Close() }
 }
 jsonObj(c, gin.H{"available": available}, nil)
}

func (a *ServerController) fullBackup(c *gin.Context) {
 req, err := http.NewRequestWithContext(c.Request.Context(), http.MethodGet, "http://local/export", nil)
 if err != nil { c.Status(http.StatusInternalServerError); return }
 resp, err := wpoBackupClient().Do(req)
 if err != nil { c.Status(http.StatusServiceUnavailable); return }
 defer resp.Body.Close()
 c.Header("Cache-Control", "no-store")
 if resp.StatusCode != http.StatusOK { c.Status(resp.StatusCode); return }
 c.Header("Content-Disposition", "attachment; filename=WPO-"+time.Now().Format("2006-01-02_150405")+".zip")
 c.DataFromReader(http.StatusOK, resp.ContentLength, "application/zip", resp.Body, nil)
}

func (a *ServerController) fullRestore(c *gin.Context) {
 c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, backupLimit)
 if c.Request.ContentLength <= 0 || c.Request.ContentLength > backupLimit {
  c.JSON(http.StatusBadRequest, gin.H{"success":false,"msg":"Invalid backup size"}); return
 }
 req, err := http.NewRequestWithContext(c.Request.Context(), http.MethodPost, "http://local/restore", io.Reader(c.Request.Body))
 if err != nil { c.Status(http.StatusInternalServerError); return }
 req.ContentLength = c.Request.ContentLength
 resp, err := wpoBackupClient().Do(req)
 if err != nil { c.JSON(http.StatusServiceUnavailable, gin.H{"success":false,"msg":"WPO backup service unavailable"}); return }
 defer resp.Body.Close()
 if resp.StatusCode != http.StatusAccepted {
  c.JSON(resp.StatusCode, gin.H{"success":false,"msg":"Invalid or incompatible backup, or maintenance in progress"}); return
 }
 c.JSON(http.StatusAccepted, gin.H{"success":true,"obj":"restoring"})
}
