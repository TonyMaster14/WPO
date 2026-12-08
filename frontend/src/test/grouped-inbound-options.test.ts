import { describe, expect, it } from 'vitest';
import { groupInboundOptions, groupedInboundValues, expandInboundValues } from '@/lib/inbounds/grouped-options';

const groups = groupInboundOptions([
  { id: 11, remark: 'VLESS Reality', protocol: 'vless', security: 'reality', network: 'tcp', nodeId: 1 },
  { id: 12, remark: 'Hysteria 2', protocol: 'hysteria', nodeId: 1 },
  { id: 21, remark: 'VLESS Reality', protocol: 'vless', security: 'reality', network: 'tcp', nodeId: 2 },
  { id: 22, remark: 'Hysteria 2', protocol: 'hysteria', nodeId: 2 },
]);

describe('WPO grouped inbound choices', () => {
  it('shows one option per matching protocol and retains real IDs', () => {
    expect(groups.map(g => g.label)).toEqual(['VLESS Reality', 'Hysteria 2']);
    expect(expandInboundValues(groups, [11, 12])).toEqual([11, 21, 12, 22]);
    expect(groupedInboundValues(groups, [11, 21, 22])).toEqual([11, 12]);
  });

  it('preserves an existing partial selection when adding another group', () => {
    expect(groupedInboundValues(groups, [21])).toEqual([11]);
    expect(expandInboundValues(groups, [11, 12], [21])).toEqual([21, 12, 22]);
    expect(expandInboundValues(groups, [12], [21, 12, 22])).toEqual([12, 22]);
  });

  it('does not group unrelated protocols or different security modes', () => {
    expect(groupInboundOptions([
      { id: 1, remark: 'same', protocol: 'vless', security: 'reality' },
      { id: 2, remark: 'same', protocol: 'vless', security: 'tls' },
      { id: 3, remark: 'same', protocol: 'trojan' },
    ])).toHaveLength(3);
  });
});
