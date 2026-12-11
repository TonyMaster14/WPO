import { createRoot } from 'react-dom/client';
import { ConfigProvider } from 'antd';
import 'antd/dist/reset.css';
import { readyI18n } from '@/i18n/react';
import { AntdRootConfig } from '@/i18n/AntdRootConfig';
import { ThemeProvider,useTheme } from '@/hooks/useTheme';
import { panelPath } from '@/migration/engine';
import Sidebar from '@/migration/EngineSidebar';
import Dashboard from '@/migration/EngineDashboard';
import './engine-panel.css';

function Root({dashboard=false}:{dashboard?:boolean}){
  const {antdThemeConfig}=useTheme();
  return <ConfigProvider theme={antdThemeConfig}>{dashboard?<Dashboard/>:<Sidebar/>}</ConfigProvider>;
}
const wrap=(dashboard:boolean)=><AntdRootConfig><ThemeProvider><Root dashboard={dashboard}/></ThemeProvider></AntdRootConfig>;
readyI18n('panel').then(()=>{
  panelPath();
  const sidebar=document.getElementById('wpo-engine-sidebar');
  const dashboard=document.getElementById('wpo-engine-dashboard');
  if(sidebar){createRoot(sidebar).render(wrap(false));document.body.classList.add('wpo-nav-mounted');}
  if(dashboard)createRoot(dashboard).render(wrap(true));
}).catch(console.error);
