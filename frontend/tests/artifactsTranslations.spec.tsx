import { render } from '@testing-library/react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { MemoryRouter } from 'react-router-dom';
import { RecoilRoot } from 'recoil';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { buildArtifactTree } from '@chainlit/react-client';

import AddressChip from '@/components/artifacts/AddressChip';
import { StatusBadge } from '@/components/artifacts/ArtifactRegistry';
import LimitBar from '@/components/artifacts/LimitBar';
import LimitCounters from '@/components/artifacts/LimitCounters';
import { ThreadArtifactTreeView } from '@/components/artifacts/ThreadArtifactTree';

import en from '../../backend/chainlit/translations/en-US.json';
import ru from '../../backend/chainlit/translations/ru.json';
import { purchase } from './artifactsFixture';

/**
 * The words, from the catalogs the server serves.
 *
 * Every other spec runs on an empty i18n and reads the components' English
 * `defaultValue`s, so a key misspelt in a component -- or missing from
 * `ru.json` -- would put English into the Russian interface with every
 * spec green. This one loads the real catalogs and reads the Russian, the
 * plural forms included.
 */

const mockState = vi.fn();

vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@chainlit/react-client')>()),
  useArtifacts: () => {
    const state = mockState();
    return {
      state,
      address: state.active,
      tree: buildArtifactTree(state),
      select: vi.fn(),
      clear: vi.fn(),
      open: vi.fn()
    };
  },
  useArtifactsPulse: () => ({ pulse: 0 }),
  useChatInteract: () => ({ clear: vi.fn() }),
  useConfig: () => ({ config: {} })
}));

const at = (lng: string) => i18n.changeLanguage(lng);

beforeAll(async () => {
  await i18n.use(initReactI18next).init({
    lng: 'ru',
    fallbackLng: false,
    resources: {
      'en-US': { translation: en },
      ru: { translation: ru }
    }
  });
});

beforeEach(async () => {
  mockState.mockReturnValue(purchase());
  await at('ru');
});

describe('the artifacts words in Russian', () => {
  it('the quiet chip', () => {
    mockState.mockReturnValue({ ...purchase(), active: null });

    render(<AddressChip />);

    expect(document.querySelector('[data-chip-open]')!.textContent).toBe(
      'Всё в этом чате · 4'
    );
  });

  it('the cross', () => {
    render(<AddressChip />);

    expect(
      document.querySelector('[data-chip-clear]')!.getAttribute('aria-label')
    ).toBe('Ни к чему не привязывать');
  });

  it('the counters, with and without a ceiling', () => {
    const { container, rerender } = render(
      <LimitCounters limits={purchase().limits!} />
    );
    expect(container.textContent).toBe('Поисков 2 из 6 · тем 2 из 3');

    rerender(
      <LimitCounters
        limits={{ ...purchase().limits!, searches: { used: 2 } }}
      />
    );
    expect(container.textContent).toBe('Поисков 2 · тем 2 из 3');
  });

  it('the limit bar', () => {
    const state = purchase();
    mockState.mockReturnValue({
      ...state,
      limits: { ...state.limits!, searches: { used: 6, max: 6 } }
    });

    render(
      <RecoilRoot>
        <MemoryRouter>
          <LimitBar />
        </MemoryRouter>
      </RecoilRoot>
    );

    const bar = document.querySelector('#artifact-limit-bar')!;
    expect(bar.textContent).toContain(
      'Поисков 6 из 6 · в этом чате больше не ищем'
    );
    expect(bar.textContent).toContain('Новый чат');
  });

  it('the statuses', () => {
    const { container } = render(
      <>
        <StatusBadge status="running" />
        <StatusBadge status="ready" />
        <StatusBadge status="partial" />
        <StatusBadge status="failed" />
      </>
    );

    expect(
      Array.from(container.querySelectorAll('[data-status]')).map(
        (badge) => badge.textContent
      )
    ).toEqual(['ищу…', 'готово', 'частично', 'ошибка']);
  });

  it.each([
    [1, '1 тема'],
    [2, '2 темы'],
    [5, '5 тем'],
    [21, '21 тема']
  ])('%i topics: «%s»', (count, words) => {
    const state = {
      ...purchase(),
      topics: Array.from({ length: count }, (_, i) => ({
        id: `T${i + 1}`,
        title: `тема ${i + 1}`,
        related: []
      })),
      artifacts: []
    };

    const { container } = render(
      <ThreadArtifactTreeView
        threadId="t-1"
        state={state}
        tree={buildArtifactTree(state)}
        current={false}
        topicsOnly={false}
        onTopic={() => {}}
        onArtifact={() => {}}
      />
    );

    expect(container.querySelector('[data-tree-toggle]')!.textContent).toBe(
      words
    );
  });

  it('English has the same keys under artifacts', () => {
    // The plural forms differ by language; everything else is one set.
    const keys = (tree: object, prefix = ''): string[] =>
      Object.entries(tree).flatMap(([key, value]) =>
        typeof value === 'object'
          ? keys(value, `${prefix}${key}.`)
          : [`${prefix}${key.replace(/_(one|few|many|other)$/, '')}`]
      );
    const unique = (list: string[]) => Array.from(new Set(list)).sort();

    expect(unique(keys(ru.artifacts))).toEqual(unique(keys(en.artifacts)));
    expect(unique(keys(ru.components.artifacts))).toEqual(
      unique(keys(en.components.artifacts))
    );
  });
});
