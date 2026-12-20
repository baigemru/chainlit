import type { IArtifactsState } from '@chainlit/react-client';

/**
 * The thread the mockup draws (W2, M4): a phone with a shortlist and a
 * seller check under its search, and covers for it as a second, related
 * topic. The chip stands on the covers' search.
 */
export const purchase = (): IArtifactsState => ({
  topics: [
    { id: 'T1', title: 'Смартфон Xiaomi', related: [] },
    { id: 'T2', title: 'Чехлы', related: ['T1'] }
  ],
  artifacts: [
    {
      id: 'A1',
      topic: 'T1',
      kind: 'search_photo',
      title: 'Смартфон',
      status: 'ready',
      summary: '20 карточек, ¥410–980',
      badge: '20',
      slot: 'art-A1',
      card: {
        kindLabel: 'Поиск по фото',
        progressText: '',
        facts: [],
        thumbs: [],
        more: 0,
        actions: []
      }
    },
    {
      id: 'A1.1',
      topic: 'T1',
      parent: 'A1',
      kind: 'shortlist',
      title: 'Шорт-лист',
      status: 'ready',
      summary: '7 кандидатов'
    },
    {
      id: 'A1.2',
      topic: 'T1',
      parent: 'A1',
      kind: 'supplier_check',
      title: 'Проверка продавца',
      status: 'failed',
      summary: ''
    },
    {
      id: 'A2',
      topic: 'T2',
      kind: 'search_text',
      title: 'Чехлы',
      status: 'running',
      summary: ''
    }
  ],
  active: { topic: 'T2', aid: 'A2' },
  limits: {
    topics: { used: 2, max: 3 },
    searches: { used: 2, max: 6 },
    artifacts: { used: 4, max: 20 }
  },
  rev: 3
});

/** jsdom has no ResizeObserver, and Radix's popper measures with one. */
export const polyfillResizeObserver = () => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
};
