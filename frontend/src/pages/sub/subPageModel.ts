const DAY_MS = 86_400_000;

export type SubStatus = 'active' | 'unlimited' | 'expired' | 'depleted' | 'disabled';

export interface SubUsage {
  enabled: boolean;
  usedByte: number;
  totalByte: number;
  expireMs: number;
}

export function resolveSubStatus(sub: SubUsage, now: number): SubStatus {
  if (!sub.enabled) return 'disabled';
  if (sub.expireMs > 0 && now >= sub.expireMs) return 'expired';
  if (sub.totalByte > 0 && sub.usedByte >= sub.totalByte) return 'depleted';
  if (sub.totalByte <= 0 && sub.expireMs === 0) return 'unlimited';
  return 'active';
}

export function daysUntil(expireMs: number, now: number): number | null {
  if (expireMs <= 0) return null;
  return Math.max(0, Math.ceil((expireMs - now) / DAY_MS));
}

export function usagePercent(usedByte: number, totalByte: number): number {
  if (totalByte <= 0) return 0;
  const pct = (usedByte / totalByte) * 100;
  return Number.isFinite(pct) ? Math.min(100, Math.max(0, pct)) : 0;
}

export type AppPlatform = 'android' | 'ios';

export function detectPlatform(userAgent: string): AppPlatform {
  // iPadOS sends a Macintosh UA, and App Store clients also run on Apple-silicon Macs.
  if (/iphone|ipad|ipod|macintosh/i.test(userAgent)) return 'ios';
  return 'android';
}

export interface SubApp {
  name: string;
  url: string;
}

export interface SubAppSource {
  subUrl: string;
  sId: string;
  subTitle: string;
}

export function buildSubApps({
  subUrl,
  sId,
  subTitle,
}: SubAppSource): Record<AppPlatform, SubApp[]> {
  const encSub = encodeURIComponent(subUrl);
  const profileName = encodeURIComponent(subTitle || sId);

  const v2box = {
    name: 'V2Box',
    url: `v2box://install-sub?url=${encSub}&name=${encodeURIComponent(sId)}`,
  };
  const singBox = {
    name: 'Sing-box',
    url: `sing-box://import-remote-profile?url=${encSub}#${profileName}`,
  };
  const v2raytun = { name: 'V2RayTun', url: `v2raytun://import/${subUrl}` };
  const happ = { name: 'Happ', url: `happ://add/${subUrl}` };
  const incy = { name: 'Incy', url: `incy://add/${subUrl}` };
  const rocketSource = `${subUrl}${subUrl.includes('?') ? '&' : '?'}flag=shadowrocket`;
  const rocketRemark = encodeURIComponent(subTitle || sId || 'Subscription');

  return {
    android: [
      v2box,
      { name: 'V2RayNG', url: `v2rayng://install-config?url=${encSub}` },
      singBox,
      v2raytun,
      happ,
      incy,
    ],
    ios: [
      {
        name: 'Shadowrocket',
        url: `shadowrocket://add/sub://${btoa(rocketSource)}?remark=${rocketRemark}`,
      },
      v2box,
      { name: 'Streisand', url: `streisand://import/${encSub}` },
      v2raytun,
      happ,
      incy,
    ],
  };
}


// A metered plan uses its real quota. Unlimited plans use a labelled, adaptive
// display range (not a quota): 1, 10, 100, 1000 GiB, and so on.
export function sapphireGauge(used: number, quota: number) {
  const bytes = Number.isFinite(used) ? Math.max(0, used) : 0;
  let scale = Number.isFinite(quota) && quota > 0 ? quota : 1024 ** 3;
  const limited = Number.isFinite(quota) && quota > 0;
  if (!limited) {
    while (bytes > scale && scale < Number.MAX_VALUE / 10) scale *= 10;
  }
  return { percent: usagePercent(bytes, scale), scale, limited };
}

export const sapphirePlatforms = ['Windows', 'Android', 'iOS', 'macOS', 'Apple TV', 'Android TV'] as const;
export type SapphirePlatform = typeof sapphirePlatforms[number];
export type SapphireApp = 'Happ' | 'INCY';

export function sapphirePlatform(ua: string): SapphirePlatform {
  if (/apple ?tv|tvos/i.test(ua)) return 'Apple TV';
  if (/android.*(?:tv|aft)|google tv/i.test(ua)) return 'Android TV';
  if (/android/i.test(ua)) return 'Android';
  if (/iphone|ipad|ipod/i.test(ua)) return 'iOS';
  if (/macintosh|mac os/i.test(ua)) return 'macOS';
  return 'Windows';
}

type Download = { label: string; url: string };
const happApple = { label: 'App Store', url: 'https://apps.apple.com/us/app/happ-proxy-utility/id6504287215' };
const happPlay = { label: 'Google Play', url: 'https://play.google.com/store/apps/details?id=com.happproxy' };
const happAPK = { label: 'APK', url: 'https://github.com/Happ-proxy/happ-android/releases/latest/download/Happ.apk' };
const happDesktop = 'https://github.com/Happ-proxy/happ-desktop/releases/latest/download/';
const incyApple = { label: 'App Store', url: 'https://apps.apple.com/app/incy/id6756943388' };
const incyPlay = { label: 'Google Play', url: 'https://play.google.com/store/apps/details?id=llc.itdev.incy' };
const incyDesktop = 'https://github.com/INCY-DEV/incy-platforms/releases/download/latest/';
const incyAPK = { label: 'APK', url: incyDesktop + 'Incy.apk' };

// Official developer download tables: HappDev/happ_su and INCY-DEV/incy-platforms.
export const sapphireDownloads: Record<SapphireApp, Record<SapphirePlatform, Download[]>> = {
  Happ: {
    Windows: [{ label: 'Windows x64', url: happDesktop + 'setup-Happ.x64.exe' }, { label: 'Windows ARM64', url: happDesktop + 'setup-Happ.arm64.exe' }],
    Android: [happPlay, happAPK],
    iOS: [happApple],
    macOS: [happApple, { label: 'DMG', url: happDesktop + 'Happ.macOS.universal.dmg' }],
    'Apple TV': [{ label: 'App Store', url: 'https://apps.apple.com/us/app/happ-proxy-utility-for-tv/id6748297274' }],
    'Android TV': [happPlay, happAPK],
  },
  INCY: {
    Windows: [{ label: 'Windows x64', url: incyDesktop + 'incy-windows-setup.exe' }, { label: 'Windows ARM64', url: incyDesktop + 'incy-windows-arm64-setup.exe' }],
    Android: [incyPlay, incyAPK],
    iOS: [incyApple],
    macOS: [incyApple, { label: 'Apple Silicon', url: incyDesktop + 'incy-macos-arm64.dmg' }, { label: 'Mac Intel', url: incyDesktop + 'incy-macos-intel.dmg' }],
    'Apple TV': [incyApple],
    'Android TV': [incyPlay, incyAPK],
  },
};

export function sapphireImport(app: SapphireApp, subUrl: string) {
  try {
    const url = new URL(subUrl);
    if (!['https:', 'http:'].includes(url.protocol)) return '';
    return (app === 'Happ' ? 'happ://add/' : 'incy://add/') + subUrl;
  } catch {
    return '';
  }
}
