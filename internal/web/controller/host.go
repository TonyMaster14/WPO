package controller

import (
 "fmt"
 "encoding/json"
 "strings"
 "slices"
 "context"
 "github.com/mhsanaei/3x-ui/v3/internal/database"
 "github.com/mhsanaei/3x-ui/v3/internal/database/model"
 "github.com/mhsanaei/3x-ui/v3/internal/web/runtime"
 "github.com/mhsanaei/3x-ui/v3/internal/wpoprofile"
	"strconv"

	"github.com/mhsanaei/3x-ui/v3/internal/web/entity"
	"github.com/mhsanaei/3x-ui/v3/internal/web/middleware"
	"github.com/mhsanaei/3x-ui/v3/internal/web/service"

	"github.com/gin-gonic/gin"
)

type HostController struct {
	hostService service.HostService
}

func NewHostController(g *gin.RouterGroup) *HostController {
	a := &HostController{}
	a.initRouter(g)
	return a
}

func (a *HostController) initRouter(g *gin.RouterGroup) {
	g.GET("/list", a.list)
	g.GET("/jsonProfiles",a.jsonProfiles)
	g.GET("/raw", a.raw)
	g.GET("/get/:groupId", a.get)
	g.GET("/byInbound/:inboundId", a.byInbound)
	g.GET("/tags", a.tags)

	g.POST("/add", a.add)
	g.POST("/update/:groupId", a.update)
	g.POST("/del/:groupId", a.del)
	g.POST("/setEnable/:groupId", a.setEnable)
	g.POST("/reorder", a.reorder)
	g.POST("/bulk/add", a.add)
	g.POST("/bulk/setEnable", a.bulkSetEnable)
	g.POST("/bulk/del", a.bulkDel)
}

func (a *HostController) list(c *gin.Context) {
	hosts, err := a.hostService.GetHosts()
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.list"), err)
		return
	}
	jsonObj(c, hosts, nil)
}

// raw lists every host row with its numeric id for id-based pickers such as
// the per-client host rule override.
func (a *HostController) raw(c *gin.Context) {
	hosts, err := a.hostService.GetRawHosts()
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.list"), err)
		return
	}
	jsonObj(c, hosts, nil)
}

func (a *HostController) get(c *gin.Context) {
	groupId := c.Param("groupId")
	h, err := a.hostService.GetHostGroup(groupId)
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.obtain"), err)
		return
	}
	jsonObj(c, h, nil)
}

func (a *HostController) byInbound(c *gin.Context) {
	inboundId, err := strconv.Atoi(c.Param("inboundId"))
	if err != nil {
		jsonMsg(c, I18nWeb(c, "get"), err)
		return
	}
	hosts, err := a.hostService.GetHostsByInbound(inboundId)
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.list"), err)
		return
	}
	jsonObj(c, hosts, nil)
}

func (a *HostController) tags(c *gin.Context) {
	tags, err := a.hostService.GetAllTags()
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.list"), err)
		return
	}
	jsonObj(c, tags, nil)
}

func (a *HostController) add(c *gin.Context) {
	req, ok := middleware.BindJSONAndValidate[entity.HostGroup](c)
	if !ok {
		return
	}
	if err:=validateHostJSONProfile(c.Request.Context(),req);err!=nil{jsonMsg(c,"JSON",err);return}
	created, err := a.hostService.AddHostGroup(req)
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.add"), err)
		return
	}
	jsonMsgObj(c, I18nWeb(c, "pages.hosts.toasts.add"), created, nil)
}

func (a *HostController) update(c *gin.Context) {
	groupId := c.Param("groupId")
	req, ok := middleware.BindJSONAndValidate[entity.HostGroup](c)
	if !ok {
		return
	}
	if err:=validateHostJSONProfile(c.Request.Context(),req);err!=nil{jsonMsg(c,"JSON",err);return}
	updated, err := a.hostService.UpdateHostGroup(groupId, req)
	if err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	jsonMsgObj(c, I18nWeb(c, "pages.hosts.toasts.update"), updated, nil)
}

func (a *HostController) del(c *gin.Context) {
	groupId := c.Param("groupId")
	if err := a.hostService.DeleteHostGroup(groupId); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.delete"), err)
		return
	}
	jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.delete"), nil)
}

func (a *HostController) setEnable(c *gin.Context) {
	groupId := c.Param("groupId")
	body := struct {
		Enable bool `json:"enable" form:"enable"`
	}{}
	if err := c.ShouldBind(&body); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	if err := a.hostService.SetHostGroupEnable(groupId, body.Enable); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), nil)
}

func (a *HostController) reorder(c *gin.Context) {
	var req struct {
		Ids []string `json:"ids" form:"ids"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	if err := a.hostService.ReorderHostGroups(req.Ids); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), nil)
}

func (a *HostController) bulkSetEnable(c *gin.Context) {
	var req struct {
		Ids    []string `json:"ids" form:"ids"`
		Enable bool     `json:"enable" form:"enable"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	if err := a.hostService.SetHostsGroupEnable(req.Ids, req.Enable); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), err)
		return
	}
	jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.update"), nil)
}

func (a *HostController) bulkDel(c *gin.Context) {
	var req struct {
		Ids []string `json:"ids" form:"ids"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.delete"), err)
		return
	}
	if err := a.hostService.DeleteHostsGroup(req.Ids); err != nil {
		jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.delete"), err)
		return
	}
	jsonMsg(c, I18nWeb(c, "pages.hosts.toasts.delete"), nil)
}

func (a *HostController) jsonProfiles(c *gin.Context){
 settings,err:=(&service.SettingService{}).GetAllSetting()
 if err!=nil{jsonMsg(c,"JSON",err);return}
 all,err:=wpoprofile.List(settings.SubWpoProfiles)
 if err!=nil{jsonMsg(c,"JSON",err);return}
 jsonObj(c,all,nil)
}
func validateHostJSONProfile(ctx context.Context, req *entity.HostGroup)error{
 if req.JSONProfile==""{return nil}
 settings,err:=(&service.SettingService{}).GetAllSetting()
 if err!=nil{return err}
 if !settings.SubJsonEnable{return fmt.Errorf("Включите JSON-подписку")}
 p,err:=wpoprofile.Find(settings.SubWpoProfiles,req.JSONProfile);if err!=nil{return err}
 if !p.Warp{return nil}
 mgr:=runtime.GetManager();if mgr==nil{return fmt.Errorf("WARP status unavailable")}
 checked:=map[int]bool{}
 for _,id:=range req.InboundIds{
  var ib model.Inbound
  if err:=database.GetDB().First(&ib,id).Error;err!=nil{return err}
  if ib.NodeID==nil{return fmt.Errorf("WARP требует стандартную удалённую ноду")}
  node,err:=(&service.NodeService{}).GetById(*ib.NodeID)
  if err!=nil||node==nil||!node.Enable||node.Scheme!="https"||node.Port!=2053||node.TlsVerifyMode!="verify"||node.AllowPrivateAddress||node.Transitive||node.OutboundTag!=""||node.Guid==""||node.InboundSyncMode!="all"{return fmt.Errorf("WARP требует активную проверенную ноду")}
  tag:=strings.TrimPrefix(ib.Tag,fmt.Sprintf("n%d-",*ib.NodeID))
  if !slices.Contains(wpoWarpTags,tag){return fmt.Errorf("WARP требует стандартные входящие")}
  if checked[*ib.NodeID]{continue}
  remote,err:=mgr.RemoteFor(node);if err!=nil{return err}
  raw,err:=remote.WPOWarp(ctx,"status",false,"")
  if err!=nil{return err}
  var st wpoWarpStatus
  if json.Unmarshal(raw,&st)!=nil||!st.Enabled||!st.Protected||!slices.Contains(st.Tags,wpoWarpTags[0])||!slices.Contains(st.Tags,wpoWarpTags[1]){return fmt.Errorf("Включите WARP для обоих протоколов на выбранной ноде")}
  checked[*ib.NodeID]=true
 }
 return nil
}
