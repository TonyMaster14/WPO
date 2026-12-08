import { useMemo } from 'react';
import type { ReactNode } from 'react';
import { Card, theme } from 'antd';

import { Sparkline } from '@/components/viz';
import { mean, peak } from './useOverviewHistory';

interface VitalTileProps {
  available?: boolean;
  icon: ReactNode;
  label: string;
  percent: number;
  statusColor: string;
  detail: string;
  footLeft: string;
  footRight: string;
  data: number[];
  isMobile: boolean;
}

export default function VitalTile({
  available = true,
  icon,
  label,
  percent,
  statusColor,
  detail,
  footLeft,
  footRight,
  data,
  isMobile,
}: VitalTileProps) {
  const { token } = theme.useToken();
  const meanColor = token.colorTextTertiary;

  const referenceLines = useMemo(
    () => (data.length > 1 ? [{ y: mean(data), dash: '3 4', color: meanColor }] : []),
    [data, meanColor],
  );

  const usage = available && Number.isFinite(percent) ? Math.min(100, Math.max(0, percent)) : 0;
  const detailParts = detail.includes(' · ') ? detail.split(' · ') : detail.split(' / ');
  const primaryDetail = detailParts[0];
  const secondaryDetail = detailParts.slice(1).join(' / ');

  return (
    <Card hoverable className="ov-tile" styles={{ body: { padding: 0 } }}>
      <div className="ov-tile-head">
        <span className="ov-tile-icon">{icon}</span>
        <span className="ov-kicker">{label}</span>
      </div>

      <div className="ov-vital-body">
        <div className="ov-vital-ring">
          <svg viewBox="0 0 100 100" aria-hidden="true">
            <circle className="ov-ring-track" cx="50" cy="50" r="43" strokeWidth="6" />
            {usage > 0 && (
              <circle cx="50" cy="50" r="43" pathLength="100" fill="none"
                stroke={statusColor} strokeWidth="6" strokeLinecap="round"
                strokeDasharray={usage + ' 100'} transform="rotate(-90 50 50)" />
            )}
          </svg>
          <div className="ov-ring-value">
            <span>{available && Number.isFinite(percent) ? percent.toFixed(1) : '—'}</span>
            {available && Number.isFinite(percent) && <span className="ov-ring-percent">%</span>}
          </div>
        </div>
        <div className="ov-vital-detail">
          <div className="ov-vital-detail-primary">{available ? primaryDetail : '—'}</div>
          {available && secondaryDetail && <div className="ov-vital-detail-secondary">{secondaryDetail}</div>}
        </div>
      </div>

      <div className="ov-tile-foot">
        <span>{available ? footLeft : '—'}</span>
        <span>{available ? footRight : '—'}</span>
      </div>

      <div className="ov-tile-chart">
        <Sparkline
          data={data}
          height={isMobile ? 28 : 32}
          strokeWidth={1.5}
          fillOpacity={0.3}
          showGrid={false}
          showMarker={false}
          valueMax={peak(data) > 0 ? null : 100}
          stroke={statusColor}
          referenceLines={referenceLines}
          yFormatter={(v) => `${v.toFixed(0)}%`}
          name1={label}
        />
      </div>
    </Card>
  );
}
