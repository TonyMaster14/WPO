import { describe, expect, it } from 'vitest';
import { PANEL_ROUTES } from '@/routes/panelRoutes';

describe('Independent WPO nodes', () => {
  it('keeps Hosts and Nodes, without a cascade route', () => {
    const paths = PANEL_ROUTES.map(route => route.path);
    expect(paths).toContain('/hosts');
    expect(paths).toContain('/nodes');
    expect(paths).not.toContain('/cascade');
  });
});
