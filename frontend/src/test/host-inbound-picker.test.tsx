import { useState } from 'react';
import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from './test-utils';
import HostInboundPicker from '@/pages/hosts/HostInboundPicker';
import { inferHostScope, restrictHostIds, scopedHostGroups, toggleHostGroup } from '@/lib/inbounds/host-scope';

const rows = [
  { id: 11, nodeId: 1, remark: 'VLESS Reality', protocol: 'vless', security: 'reality' },
  { id: 12, nodeId: 1, remark: 'Hysteria 2', protocol: 'hysteria' },
  { id: 21, nodeId: 2, remark: 'VLESS Reality', protocol: 'vless', security: 'reality' },
  { id: 22, nodeId: 2, remark: 'Hysteria 2', protocol: 'hysteria' },
  { id: 31, remark: 'Local VLESS', protocol: 'vless' },
];
const nodes = [{ id: 1, name: 'Москва' }, { id: 2, name: 'Финляндия' }];

function Harness({ initial }: { initial: number[] }) {
  const [value, setValue] = useState(initial);
  return <><HostInboundPicker rows={rows} nodes={nodes} value={value} onChange={setValue} label="Подключения" />
    <output data-testid="ids">{JSON.stringify(value)}</output></>;
}
describe('Host node scope', () => {
  it('requires an explicit node choice for a new host', () => {
    renderWithProviders(<Harness initial={[]} />);
    expect(screen.getByText('Выберите ноду')).toBeTruthy();
    const protocol = screen.getByRole('combobox', {name:'Подключения'});
    expect(protocol.hasAttribute('disabled') || protocol.getAttribute('aria-disabled') === 'true' || Boolean(protocol.closest('.ant-select-disabled'))).toBe(true);
    expect(screen.getByTestId('ids').textContent).toBe('[]');
  });
  it('restores a saved second node scope rather than the first node', () => {
    renderWithProviders(<Harness initial={[21,22]} />);
    expect(screen.getByText('Финляндия')).toBeTruthy();
    expect(screen.getByText('🔐 ⚡ VLESS Reality + Hysteria 2')).toBeTruthy();
    expect(screen.getByTestId('ids').textContent).toBe('[21,22]');
  });
  it('scopes both protocols to one node without synthetic IDs', () => {
    const groups = scopedHostGroups(rows, 'node:1');
    expect(groups.map(g => g.ids)).toEqual([[11], [12]]);
    expect(toggleHostGroup(toggleHostGroup([], groups[0]), groups[1])).toEqual([11,12]);
  });
  it('preserves mixed and unavailable existing IDs until explicitly changed', () => {
    expect(inferHostScope(rows, [11,21,99])).toBe('all');
    expect(restrictHostIds(rows,[11,21,99],'all')).toEqual([11,21,99]);
    expect(restrictHostIds(rows,[11,21,99],'node:2')).toEqual([21]);
    expect(inferHostScope(rows,[31])).toBe('local');
    expect(scopedHostGroups(rows,'local').map(g=>g.ids)).toEqual([[31]]);
  });
  it('all nodes retains the existing grouped selection behaviour', () => {
    const groups = scopedHostGroups(rows,'all');
    expect(toggleHostGroup([],groups[0])).toEqual([11,21]);
    expect(toggleHostGroup([11,99],groups[1])).toEqual([11,99,12,22]);
  });
  it('selects either protocol or both, replacing the previous selection', () => {
    renderWithProviders(<Harness initial={[11]} />);
    const choose = (label: string) => {
      const select = screen.getByRole('combobox', {name:'Подключения'}).closest('.ant-select')!;
      fireEvent.mouseDown(select.querySelector('.ant-select-selector') ?? select);
      const option = Array.from(document.querySelectorAll('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')).find(el=>el.textContent===label);
      if(!option) throw Error('missing protocol option '+label);
      fireEvent.click(option);
    };
    choose('🔐 ⚡ VLESS Reality + Hysteria 2');
    expect(screen.getByTestId('ids').textContent).toBe('[11,12]');
    choose('⚡ Hysteria 2');
    expect(screen.getByTestId('ids').textContent).toBe('[12]');
    choose('🔐 VLESS Reality');
    expect(screen.getByTestId('ids').textContent).toBe('[11]');
  });
});
