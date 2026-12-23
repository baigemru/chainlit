import { describe, expect, it } from 'vitest';

import { menuPages, panelPages } from '@/components/AccountPage/pages';

const tab = (name: string, group: string, extra: object = {}) =>
  ({ name, group, layout: 'stack', ...extra }) as never;

const form = {
  tabs: [
    tab('profile', 'Личный кабинет'),
    tab('search', 'Настройки модулей', { layout: 'list', place: 'panel' }),
    tab('calc', 'Настройки модулей'),
    tab('feed', 'Разделы', { layout: 'pages', pinned: true })
  ]
} as never;

describe('x-place: panel', () => {
  it('puts the group in the left panel, not in the avatar menu', () => {
    expect(panelPages(form).map((p) => p.group)).toEqual(['Настройки модулей']);
    expect(menuPages(form).map((p) => p.group)).toEqual(['Личный кабинет']);
  });
});
