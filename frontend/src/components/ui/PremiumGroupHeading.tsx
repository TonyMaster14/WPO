import type { ReactNode } from 'react';
import { ApartmentOutlined, BellOutlined, CloudServerOutlined, GlobalOutlined, IdcardOutlined, MailOutlined, SafetyOutlined, SettingOutlined } from '@ant-design/icons';

const icons = {
  network: GlobalOutlined,
  settings: SettingOutlined,
  security: SafetyOutlined,
  directory: ApartmentOutlined,
  server: CloudServerOutlined,
  identity: IdcardOutlined,
  mail: MailOutlined,
  notifications: BellOutlined,
};

export default function PremiumGroupHeading({ title, icon = 'settings' }: { title: ReactNode; icon?: keyof typeof icons }) {
  const Icon = icons[icon];
  return <h3 className="wpo-section-heading"><Icon aria-hidden />{title}</h3>;
}
