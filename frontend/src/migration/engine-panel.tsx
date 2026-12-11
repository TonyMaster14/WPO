import { createRoot } from 'react-dom/client';
import { createPortal } from 'react-dom';
import { useEffect } from 'react';
import { ConfigProvider } from 'antd';
import 'antd/dist/reset.css';
import { readyI18n } from '@/i18n/react';
import { AntdRootConfig } from '@/i18n/AntdRootConfig';
import { ThemeProvider,useTheme } from '@/hooks/useTheme';
import { panelPath } from '@/migration/engine';
import Sidebar from '@/migration/EngineSidebar';
import Dashboard from '@/migration/EngineDashboard';
import {localizeNative} from './nativeLocalization';
import './engine-panel.css';

function Root({dashboard}:{dashboard:HTMLElement|null}){
  const {antdThemeConfig,isDark,isUltra}=useTheme();
  useEffect(()=>{
    document.body.classList.add('wpo-nav-mounted');
    return ()=>document.body.classList.remove('wpo-nav-mounted');
  },[]);
  useEffect(()=>{
    // The engine also uses data-theme=light for its native pages.
    if(!isDark)document.documentElement.dataset.theme='light';
    else if(!isUltra)delete document.documentElement.dataset.theme;
  },[isDark,isUltra]);
  return <ConfigProvider theme={antdThemeConfig}><Sidebar/>{dashboard&&createPortal(<Dashboard/>,dashboard)}</ConfigProvider>;
}
readyI18n('panel').then(i18n=>{
  localizeNative(i18n);
  panelPath();
  const sidebar=document.getElementById('wpo-engine-sidebar');
  const dashboard=document.getElementById('wpo-engine-dashboard');
  if(sidebar)createRoot(sidebar).render(<AntdRootConfig><ThemeProvider><Root dashboard={dashboard}/></ThemeProvider></AntdRootConfig>);
}).catch(console.error);
