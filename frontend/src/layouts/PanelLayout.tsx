import { Outlet } from 'react-router';
import { OverviewHistoryProvider } from '@/pages/index/useOverviewHistory';

import { useWebSocketBridge } from '@/api/websocketBridge';
import { usePageTitle } from '@/hooks/usePageTitle';
import CommandPalette from '@/components/command-palette/CommandPalette';

export default function PanelLayout() {
  useWebSocketBridge();
  usePageTitle();
  return (
    <OverviewHistoryProvider>
      <Outlet />
      <CommandPalette />
    </OverviewHistoryProvider>
  );
}
