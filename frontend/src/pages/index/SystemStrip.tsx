import { useTranslation } from 'react-i18next';
import { Card } from 'antd';
import {
  ClockCircleOutlined,
  DatabaseOutlined,
  GlobalOutlined,
} from '@ant-design/icons';

import { SizeFormatter, TimeFormatter } from '@/utils';
import type { Status } from '@/models/status';

interface SystemStripProps {
  status: Status;
}

function displayIP(value: string | number): string {
  if (typeof value !== 'string') return '';
  const address = value.trim();
  return /^(?:n\/?a|unknown|none|null|undefined|0|[-—])$/i.test(address) ? '' : address;
}

export default function SystemStrip({ status }: SystemStripProps) {
  const { t } = useTranslation();
  const ipv4 = displayIP(status.publicIP.ipv4);
  const ipv6 = displayIP(status.publicIP.ipv6);

  return (
    <Card hoverable styles={{ body: { padding: 0 } }}>
      <div className="ov-strip-grid">
        <div className="ov-strip-cell">
          <div className="ov-kicker ov-kicker-icon">
            <ClockCircleOutlined aria-hidden />
            {t('pages.index.uptime')}
          </div>
          <div className="ov-strip-split">
            <div>
              <div className="ov-strip-sub">Xray</div>
              <div className="ov-strip-value">
                {TimeFormatter.formatSecond(status.appStats.uptime)}
              </div>
            </div>
            <span className="ov-strip-split-sep" />
            <div>
              <div className="ov-strip-sub">
                {status.resourceScope === 'container' ? 'CT' : 'OS'}
              </div>
              <div className="ov-strip-value">
                {status.metricAvailable('uptime') ? TimeFormatter.formatSecond(status.uptime) : '—'}
              </div>
            </div>
          </div>
        </div>

        <div className="ov-strip-cell">
          <div className="ov-kicker ov-kicker-icon">
            <DatabaseOutlined aria-hidden />
            {t('pages.index.panel')}
          </div>
          <div className="ov-strip-split">
            <div>
              <div className="ov-strip-sub">{t('pages.index.memory')}</div>
              <div className="ov-strip-value">{SizeFormatter.sizeFormat(status.appStats.mem)}</div>
            </div>
            <span className="ov-strip-split-sep" />
            <div>
              <div className="ov-strip-sub">{t('pages.index.threads')}</div>
              <div className="ov-strip-value">{status.appStats.threads}</div>
            </div>
          </div>
        </div>

        <div className="ov-strip-cell">
          <div className="ov-kicker ov-kicker-icon">
            <GlobalOutlined aria-hidden />
            {t('pages.index.ipAddresses')}
          </div>
          <div className="ov-ip">
            {ipv4 && <div className="ov-mono">{ipv4}</div>}
            {ipv6 && <div className="ov-mono ov-ip-v6">{ipv6}</div>}
          </div>
        </div>
      </div>
    </Card>
  );
}
