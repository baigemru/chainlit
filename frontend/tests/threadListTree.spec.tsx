import { fireEvent, render } from '@testing-library/react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { MemoryRouter } from 'react-router-dom';
import { RecoilRoot } from 'recoil';
import { beforeAll, describe, expect, it, vi } from 'vitest';

import { ARTIFACTS_META_KEY, buildArtifactTree } from '@chainlit/react-client';

import { ThreadList } from '@/components/LeftSidebar/ThreadList';
import { SidebarProvider } from '@/components/ui/sidebar';

import { purchase } from './artifactsFixture';

/**
 * Which row of the history reads the live tree.
 *
 * The atom holds the tree of the thread the *session* is in, so that is the
 * row that draws it -- every other row draws the record its own metadata
 * carries, even when the live tree is right there.
 */

vi.mock('@chainlit/react-client', async (importOriginal) => {
  const { purchase: live } = await import('./artifactsFixture');
  const actual =
    await importOriginal<typeof import('@chainlit/react-client')>();
  const { atom } = await import('recoil');
  return {
    ...actual,
    // The list writes this atom; the package's copy belongs to the package's
    // own recoil, not the one the RecoilRoot below comes from.
    threadHistoryState: atom({ key: 'testThreadHistory', default: undefined }),
    useArtifacts: () => {
      const state = live();
      return {
        state,
        address: state.active,
        tree: actual.buildArtifactTree(state),
        select: vi.fn(),
        clear: vi.fn(),
        open: vi.fn()
      };
    },
    // A setter into the package's own recoil, like the atom above.
    useArtifactFocusRequest: () => vi.fn(),
    useChatInteract: () => ({ clear: vi.fn() }),
    useChatMessages: () => ({ threadId: 't-live' }),
    useChatSession: () => ({ idToResume: undefined }),
    useConfig: () => ({ config: {} })
  };
});

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));
vi.mock('@/components/share/ShareDialog', () => ({ default: () => null }));
vi.mock('@/components/LeftSidebar/ThreadOptions', () => ({
  default: () => null
}));

const lamp = {
  [ARTIFACTS_META_KEY]: {
    topics: [{ id: 'T1', title: 'Ночник капибара', related: [] }],
    artifacts: [],
    active: null,
    limits: null
  }
};

beforeAll(async () => {
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

describe('the history list', () => {
  it('gives the live tree to the session’s thread and records to the rest', () => {
    const history = {
      threads: [],
      currentThreadId: 't-live',
      timeGroupedThreads: {
        Today: [
          // The live thread's own record is stale on purpose.
          {
            id: 't-live',
            name: 'phones',
            createdAt: '2026-12-20',
            metadata: lamp
          },
          {
            id: 't-old',
            name: 'lamps',
            createdAt: '2026-12-20',
            metadata: lamp
          },
          { id: 't-plain', name: 'a chat', createdAt: '2026-12-20' }
        ]
      }
    } as any;

    render(
      <RecoilRoot>
        <MemoryRouter>
          <SidebarProvider>
            <ThreadList
              threadHistory={history}
              isFetching={false}
              isLoadingMore={false}
            />
          </SidebarProvider>
        </MemoryRouter>
      </RecoilRoot>
    );

    const live = document.querySelector('[data-thread-tree="t-live"]')!;
    expect(live.hasAttribute('data-current')).toBe(true);
    expect(live.textContent).toContain(
      buildArtifactTree(purchase())[0].topic.title
    );
    expect(live.textContent).not.toContain('Ночник');

    // Another thread starts folded; its row carries the chevron, and
    // opening it shows the topics at once.
    expect(document.querySelector('[data-thread-tree="t-old"]')).toBeNull();
    const chevron = document.querySelector('#thread-t-old [data-tree-toggle]')!;
    expect(chevron.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(chevron);
    const old = document.querySelector('[data-thread-tree="t-old"]')!;
    expect(old.hasAttribute('data-current')).toBe(false);
    expect(old.querySelector('[data-tree-topic="T1"]')).not.toBeNull();
    // The click folded the row; it did not navigate the link it sits in.
    expect(
      document
        .querySelector('#thread-t-live [data-tree-toggle]')!
        .getAttribute('aria-expanded')
    ).toBe('true');
    // A chat without topics has nothing to fold.
    expect(
      document.querySelector('#thread-t-plain [data-tree-toggle]')
    ).toBeNull();

    // Beside the link, not inside it: a tap on a topic must not navigate.
    expect(live.closest('a')).toBeNull();
    expect(document.querySelector('[data-thread-tree="t-plain"]')).toBeNull();
  });
});
