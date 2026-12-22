import { describe, expect, it } from 'vitest';

import { isAppPath, setAppPages } from '@/hooks/useOpenHref';

describe('isAppPath', () => {
  it('routes the client pages and the app pages, loads the server paths', () => {
    setAppPages(['tariffs']);
    expect(isAppPath('/')).toBe(true);
    expect(isAppPath('/account/profile')).toBe(true);
    expect(isAppPath('/thread/t1')).toBe(true);
    expect(isAppPath('/tariffs#start')).toBe(true);
    expect(isAppPath('/billing/buy')).toBe(false);
    expect(isAppPath('//evil.example/x')).toBe(false);
    expect(isAppPath('https://lago.example/portal')).toBe(false);
  });
});
