import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ComponentType, CSSProperties } from 'react';

import { useTranslation } from 'react-i18next';
import { Drawer, Layout, Menu } from 'antd';
import type { MenuProps } from 'antd';
import {
  ApartmentOutlined,
  CloseOutlined,
  CloudServerOutlined,
  ClusterOutlined,
  CodeOutlined,
  DatabaseOutlined,
  LogoutOutlined,
  MailOutlined,
  MenuOutlined,
  MoonFilled,
  MoonOutlined,
  PushpinFilled,
  PushpinOutlined,
  SafetyOutlined,
  SettingOutlined,
  SunOutlined,
  TelegramFilled,
} from '@ant-design/icons';


import { pauseAnimationsUntilLeave, useTheme } from '@/hooks/useTheme';

import { AppstoreOutlined, ImportOutlined, TeamOutlined, SwapOutlined, AreaChartOutlined, SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import { LanguageManager } from '@/utils';
import { panelPath } from '@/migration/engine';
import '@/layouts/AppSidebar.css';

const LOGOUT_KEY = '__logout__';
const RAIL_WIDTH = 72;
const SIDER_WIDTH = 256;
const SIDEBAR_PINNED_KEY = 'sidebar-pinned';

let hoveredAcrossRemounts = false;

function ThemeCycleButton({
  id,
  isDark,
  isUltra,
  onCycle,
  ariaLabel,
}: {
  id: string;
  isDark: boolean;
  isUltra: boolean;
  onCycle: () => void;
  ariaLabel: string;
}) {
  const icon = !isDark ? (
    <SunOutlined aria-hidden />
  ) : !isUltra ? (
    <MoonOutlined aria-hidden />
  ) : (
    <MoonFilled aria-hidden />
  );
  return (
    <button
      id={id}
      type="button"
      className="sidebar-theme-cycle"
      aria-label={ariaLabel}
      title={ariaLabel}
      onClick={onCycle}
    >
      {icon}
    </button>
  );
}

function readSidebarPinned() {
  try {
    return localStorage.getItem(SIDEBAR_PINNED_KEY) !== 'false';
  } catch {
    return false;
  }
}

function saveSidebarPinned(pinned: boolean) {
  try {
    localStorage.setItem(SIDEBAR_PINNED_KEY, String(pinned));
  } catch {}
}

export default function AppSidebar({ overlayOpen = false }: { overlayOpen?: boolean } = {}) {
  const { t } = useTranslation();
  const { isDark, isUltra, toggleTheme, toggleUltra } = useTheme();
  const pathname = window.location.pathname.slice(panelPath().length) || '/dashboard';

  const [hovered, setHovered] = useState(() => hoveredAcrossRemounts);
  const [pinned, setPinned] = useState(readSidebarPinned);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const railCollapsed = (!hovered || overlayOpen) && !pinned;
  const railStyle = useMemo(
    () => ({ '--sider-rail': `${pinned ? SIDER_WIDTH : RAIL_WIDTH}px` }) as CSSProperties,
    [pinned],
  );
  const rootRef = useRef<HTMLDivElement>(null);

  const updateHovered = useCallback((value: boolean) => {
    hoveredAcrossRemounts = value;
    setHovered(value);
  }, []);

  useEffect(() => {
    if (overlayOpen) {
      updateHovered(false);
      setDrawerOpen(false);
    }
  }, [overlayOpen, updateHovered]);

  const togglePinned = useCallback(() => {
    const next = !pinned;
    saveSidebarPinned(next);
    setPinned(next);
  }, [pinned]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const el = rootRef.current;
      if (el) updateHovered(el.matches(':hover'));
    }, 150);
    return () => window.clearTimeout(timer);
  }, [updateHovered]);

  const currentTheme: 'light' | 'dark' = isDark ? 'dark' : 'light';

  const tabs = useMemo<{ key: string; icon: ComponentType; title: string }[]>(() => [
      {key:'/dashboard',icon:AppstoreOutlined,title:t('menu.dashboard')},
      {key:'/connections',icon:ImportOutlined,title:t('menu.inbounds')},
      {key:'/users',icon:TeamOutlined,title:t('menu.clients')},
      {key:'/monitoring',icon:AreaChartOutlined,title:t('engine.monitoring')},
      {key:'/cascade',icon:ClusterOutlined,title:t('engine.cascade')},
      {key:'/nodes',icon:CloudServerOutlined,title:t('menu.nodes')},
      {key:'/routing',icon:SwapOutlined,title:t('menu.routing')},
      {key:'/updates',icon:ReloadOutlined,title:t('engine.updates')},
      {key:'/settings',icon:SettingOutlined,title:t('menu.settings')},
      {key:LOGOUT_KEY,icon:LogoutOutlined,title:t('logout')},
    ],[t]);
  const navItems=tabs.filter(tab=>tab.key!==LOGOUT_KEY);
  const utilItems=tabs.filter(tab=>tab.key===LOGOUT_KEY);
  const selectedKey=pathname;
  const [openKeys,setOpenKeys]=useState<string[]>([]);
  const toMenuItems=useCallback((items: typeof tabs):MenuProps['items']=>items.map(tab=>{
    const Icon=tab.icon;
    return {key:tab.key,icon:<Icon aria-hidden/>,label:tab.title,title:''};
  }),[]);
  const openLink=useCallback((key:string)=>{
    const allowed=tabs.some(tab=>tab.key===key);
    if(allowed) window.location.assign(panelPath()+(key===LOGOUT_KEY?'/logout':key));
  },[tabs]);

  const onMenuClick = useCallback<NonNullable<MenuProps['onClick']>>(
    ({ key }) => {
      openLink(String(key));
    },
    [openLink],
  );

  const cycleTheme = useCallback(
    (id: string) => {
      pauseAnimationsUntilLeave(id);
      if (!isDark) {
        toggleTheme();
        if (isUltra) toggleUltra();
      } else if (!isUltra) {
        toggleUltra();
      } else {
        toggleUltra();
        toggleTheme();
      }
    },
    [isDark, isUltra, toggleTheme, toggleUltra],
  );

  return (
    <div
      ref={rootRef}
      className={`ant-sidebar${pinned ? ' sidebar-pinned' : ''}`}
      style={railStyle}
      onMouseEnter={() => { if (!overlayOpen) updateHovered(true); }}
      onMouseLeave={() => updateHovered(false)}
    >
      <Layout.Sider
        theme={currentTheme}
        width={SIDER_WIDTH}
        collapsedWidth={RAIL_WIDTH}
        collapsed={railCollapsed}
      >
        <div className="sider-brand">
          <div className="brand-block">
            <img className="wpo-brand-icon" src={"/wpp-sub/_sapphire/assets/wpo-logo.svg"} alt="" />
            <span className="brand-text">{'WPO'}</span>
          </div>
          {!railCollapsed && (
            <div className="brand-actions">
              <button
                type="button"
                className="sidebar-pin"
                aria-label={t('menu.pinSidebar')}
                aria-pressed={pinned}
                title={t(pinned ? 'menu.unpinSidebar' : 'menu.pinSidebar')}
                onClick={togglePinned}
              >
                {pinned ? <PushpinFilled aria-hidden /> : <PushpinOutlined aria-hidden />}
              </button>
              <ThemeCycleButton
                id="theme-cycle"
                isDark={isDark}
                isUltra={isUltra}
                onCycle={() => cycleTheme('theme-cycle')}
                ariaLabel={t('menu.theme')}
              />
            </div>
          )}
        </div>
        <Menu
          theme={currentTheme}
          mode="inline"
          selectedKeys={[selectedKey]}
          openKeys={railCollapsed ? undefined : openKeys}
          onOpenChange={(keys) => setOpenKeys(keys as string[])}
          className="sider-nav"
          items={toMenuItems(navItems)}
          onClick={onMenuClick}
        />
        {!railCollapsed&&<select className="wpo-engine-language" aria-label={t('pages.settings.language')} value={LanguageManager.getLanguage()} onChange={event=>LanguageManager.setLanguage(event.target.value)}>{LanguageManager.supportedLanguages.map(lang=><option key={lang.value} value={lang.value}>{lang.name}</option>)}</select>}
        <Menu
          theme={currentTheme}
          mode="inline"
          selectedKeys={[selectedKey]}
          className="sider-utility"
          items={toMenuItems(utilItems)}
          onClick={onMenuClick}
        />
      </Layout.Sider>

      <Drawer
        placement="left"
        closable={false}
        open={drawerOpen && !overlayOpen}
        rootClassName={currentTheme}
        size="min(82vw, 320px)"
        styles={{
          wrapper: { padding: 0 },
          body: { padding: 0, display: 'flex', flexDirection: 'column', height: '100%' },
          header: { display: 'none' },
        }}
        onClose={() => setDrawerOpen(false)}
      >
        <div className="drawer-header">
          <div className="brand-block">
            <img className="wpo-brand-icon" src={"/wpp-sub/_sapphire/assets/wpo-logo.svg"} alt="" />
            <span className="drawer-brand">WPO</span>
          </div>
          <div className="drawer-header-actions">
            <ThemeCycleButton
              id="theme-cycle-drawer"
              isDark={isDark}
              isUltra={isUltra}
              onCycle={() => cycleTheme('theme-cycle-drawer')}
              ariaLabel={t('menu.theme')}
            />
            <button
              className="drawer-close"
              type="button"
              aria-label={t('close')}
              onClick={() => setDrawerOpen(false)}
            >
              <CloseOutlined aria-hidden />
            </button>
          </div>
        </div>
        <Menu
          theme={currentTheme}
          mode="inline"
          selectedKeys={[selectedKey]}
          openKeys={openKeys}
          onOpenChange={(keys) => setOpenKeys(keys as string[])}
          className="drawer-menu drawer-nav"
          items={toMenuItems(navItems)}
          onClick={(info) => {
            onMenuClick(info);
            setDrawerOpen(false);
          }}
        />
        <select className="wpo-engine-language" aria-label={t('pages.settings.language')} value={LanguageManager.getLanguage()} onChange={event=>LanguageManager.setLanguage(event.target.value)}>{LanguageManager.supportedLanguages.map(lang=><option key={lang.value} value={lang.value}>{lang.name}</option>)}</select>
        <Menu
          theme={currentTheme}
          mode="inline"
          selectedKeys={[selectedKey]}
          className="drawer-menu drawer-utility"
          items={toMenuItems(utilItems)}
          onClick={(info) => {
            onMenuClick(info);
            setDrawerOpen(false);
          }}
        />
      </Drawer>

      {!drawerOpen && !overlayOpen && (
        <button
          className="drawer-handle"
          type="button"
          aria-label={t('menu.openMenu')}
          onClick={() => setDrawerOpen(true)}
        >
          <MenuOutlined aria-hidden />
        </button>
      )}
    </div>
  );
}
