import { describe, expect, it } from 'vitest';

import { firstOpen } from '@/components/AccountPage/pages';

const tab = (name: string, soon = false) => ({ name, soon }) as never;

describe('firstOpen', () => {
  it('skips a section marked soon, so the group link opens a served page', () => {
    expect(
      firstOpen({
        group: 'Настройки модулей',
        layout: 'list',
        sections: [tab('search_settings', true), tab('calculation')]
      })
    ).toBe('calculation');
  });

  it('falls back to the first section when every one is soon', () => {
    expect(
      firstOpen({ group: 'g', layout: 'list', sections: [tab('a', true)] })
    ).toBe('a');
  });
});
