import {createRoot} from 'react-dom/client';
import 'antd/dist/reset.css';
import '@/styles/utils.css';
import {readyI18n} from '@/i18n/react';
import {AntdRootConfig} from '@/i18n/AntdRootConfig';
import {ThemeProvider} from '@/hooks/useTheme';
import LoginPage from '@/pages/login/LoginPage';
import {panelPath} from './engine';
readyI18n().then(()=>{
 const root=document.getElementById('app');
 if(root)createRoot(root).render(<AntdRootConfig><ThemeProvider><LoginPage enginePath={panelPath()}/></ThemeProvider></AntdRootConfig>);
});
