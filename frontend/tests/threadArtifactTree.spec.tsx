import { act, fireEvent, render as renderBase } from '@testing-library/react';
import i18n from 'i18next';
import { ReactElement } from 'react';
import { initReactI18next } from 'react-i18next';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { useRecoilState } from 'recoil';
import { RecoilRoot } from 'recoil';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  ARTIFACTS_META_KEY,
  type IArtifactsState,
  buildArtifactTree,
  threadHistoryState
} from '@chainlit/react-client';

import ThreadArtifactTree, {
  ThreadTreeToggle
} from '@/components/artifacts/ThreadArtifactTree';
import { SidebarProvider, useSidebar } from '@/components/ui/sidebar';

import { purchase } from './artifactsFixture';

const mockLive = vi.fn();
const mockSelect = vi.fn();
const mockOpen = vi.fn();
const mockMobile = vi.fn();
const mockFocus = vi.fn();

// `parseArtifactsMeta` and `buildArtifactTree` are the real ones: the other
// threads' trees go through exactly the converter the frame goes through.
vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@chainlit/react-client')>()),
  // The package's atom belongs to the package's own recoil, not to the one
  // the RecoilRoot below comes from.
  threadHistoryState: (await import('recoil')).atom<any>({
    key: 'testThreadHistory',
    default: undefined
  }),
  useArtifactFocusRequest: () => mockFocus,
  useArtifacts: () => {
    const state = mockLive();
    return {
      state,
      address: state.active,
      tree: buildArtifactTree(state),
      select: mockSelect,
      open: mockOpen
    };
  }
}));

vi.mock('@/hooks/use-mobile', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/use-mobile')>()),
  useIsMobile: () => mockMobile()
}));

const EMPTY: IArtifactsState = {
  topics: [],
  artifacts: [],
  active: null,
  limits: null,
  rev: 0
};

/** Another thread's record, as the history list carries it: no rev. */
const record = (state: IArtifactsState) => {
  const { rev: _rev, ...meta } = state;
  return { [ARTIFACTS_META_KEY]: meta };
};

const lamp = (): IArtifactsState => ({
  topics: [
    { id: 'T1', title: 'Ночник капибара', related: [] },
    { id: 'T2', title: 'Абажур', related: [] }
  ],
  artifacts: [
    {
      id: 'A1',
      topic: 'T1',
      kind: 'search_text',
      title: 'Ночник',
      status: 'ready',
      summary: ''
    }
  ],
  active: { topic: 'T1', aid: 'A1' },
  limits: null,
  rev: 0
});

const render = (ui: ReactElement) =>
  renderBase(
    <RecoilRoot>
      <MemoryRouter initialEntries={['/thread/t-1']}>
        <SidebarProvider>
          <Routes>
            <Route path="/thread/t-1" element={ui} />
            <Route path="/thread/:id" element={<p id="elsewhere">away</p>} />
          </Routes>
        </SidebarProvider>
      </MemoryRouter>
    </RecoilRoot>
  );

const tree = (id: string) =>
  document.querySelector<HTMLElement>(`[data-thread-tree="${id}"]`);
const ids = (selector: string) =>
  Array.from(document.querySelectorAll(selector)).map(
    (el) =>
      el.getAttribute('data-tree-artifact') ??
      el.getAttribute('data-tree-topic')
  );

beforeAll(async () => {
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  mockLive.mockReturnValue(purchase());
  mockMobile.mockReturnValue(false);
});

describe('the tree under a thread in the history', () => {
  it('draws the current thread from the live state, expanded to artifacts', () => {
    // The record in the list is stale: it says another tree entirely.
    render(
      <ThreadArtifactTree
        thread={{ id: 't-1', metadata: record(lamp()) }}
        current
      />
    );

    expect(tree('t-1')!.hasAttribute('data-current')).toBe(true);
    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);
    expect(ids('[data-tree-artifact]')).toEqual(['A1', 'A1.1', 'A1.2', 'A2']);
    // Three levels: the shortlist stands beside its search, not under it,
    // and says where it came from.
    const indents = new Set(
      ['A1', 'A1.1', 'A1.2'].map(
        (id) =>
          document.querySelector(`[data-tree-artifact="${id}"]`)!.className
      )
    );
    expect(indents.size).toBe(1);
    expect(
      document.querySelector('[data-tree-artifact="A1.1"] [data-tree-from]')!
        .textContent
    ).toBe('from A1');
    expect(
      document.querySelector('[data-tree-artifact="A1"] [data-tree-from]')
    ).toBeNull();
    expect(tree('t-1')!.textContent).toContain('Смартфон Xiaomi');
    expect(tree('t-1')!.textContent).not.toContain('Ночник');
    // The focused topic is marked; an artifact never is -- it is information.
    expect(
      document
        .querySelector('[data-tree-topic="T2"]')!
        .hasAttribute('data-active')
    ).toBe(true);
    expect(
      document.querySelector('[data-tree-artifact][data-active]')
    ).toBeNull();
    // The searches counter closes the current thread's tree.
    expect(
      tree('t-1')!.querySelector('[data-artifact-counters]')!.textContent
    ).toBe('Searches 2 of 6');
  });

  it('draws another thread from its metadata, folded until its row opens', () => {
    const { rerender } = render(
      <ThreadArtifactTree
        thread={{ id: 't-2', metadata: record(lamp()) }}
        current={false}
      />
    );

    // Folded by default, and no «2 topics» fold in between once open.
    expect(tree('t-2')).toBeNull();

    rerender(
      <RecoilRoot>
        <MemoryRouter initialEntries={['/thread/t-1']}>
          <SidebarProvider>
            <ThreadArtifactTree
              thread={{ id: 't-2', metadata: record(lamp()) }}
              current={false}
              expanded
            />
          </SidebarProvider>
        </MemoryRouter>
      </RecoilRoot>
    );

    expect(tree('t-2')!.hasAttribute('data-current')).toBe(false);
    expect(document.querySelector('[data-tree-toggle]')).toBeNull();
    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);
    expect(ids('[data-tree-artifact]')).toEqual(['A1']);
    // Another thread's address is not this chat's focus, and has no counter.
    expect(document.querySelector('[data-active]')).toBeNull();
    expect(tree('t-2')!.querySelector('[data-artifact-counters]')).toBeNull();
  });

  it('shows a phone the same three levels as a computer', () => {
    mockMobile.mockReturnValue(true);

    render(<ThreadArtifactTree thread={{ id: 't-1' }} current />);

    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);
    expect(ids('[data-tree-artifact]')).toEqual(['A1', 'A1.1', 'A1.2', 'A2']);
    expect(
      document.querySelector('[data-tree-topic="T2"]')!.className
    ).toContain('bg-sidebar-accent');
  });

  it('in the current thread a topic opens its tab; an artifact is not pressable', () => {
    render(<ThreadArtifactTree thread={{ id: 't-1' }} current />);

    fireEvent.click(document.querySelector('[data-tree-topic="T1"]')!);
    // Topic alone: `useArtifacts().select` opens the topic tab and moves
    // the address quietly.
    expect(mockSelect).toHaveBeenCalledWith('T1');

    // An artifact row: no button, no pointer, no hover -- and a click on it
    // does nothing (owner 23.12, docs/ui_affordance_rules).
    const row = document.querySelector('[data-tree-artifact="A1.1"]')!;
    expect(row.tagName).toBe('DIV');
    expect(row.closest('button')).toBeNull();
    expect(row.className).not.toMatch(/hover:|cursor-pointer/);
    fireEvent.click(row);
    expect(mockOpen).not.toHaveBeenCalled();
    expect(mockSelect).toHaveBeenCalledTimes(1);
    expect(document.querySelector('#elsewhere')).toBeNull();
  });

  it('names a node by its kind in another thread too, from the projection', () => {
    // `list_threads` cuts the card down to its kind label; the row must
    // read the same as the live tree does, not fall back to the title.
    const state = lamp();
    state.artifacts[0] = {
      ...state.artifacts[0],
      card: { kindLabel: 'Поиск по описанию' } as any
    };
    render(
      <ThreadArtifactTree
        thread={{ id: 't-2', metadata: record(state) }}
        current={false}
        expanded
      />
    );

    expect(
      document.querySelector('[data-tree-artifact="A1"]')!.textContent
    ).toBe('A1Поиск по описанию');
  });

  it('in another thread a tap on a topic is the way into it', () => {
    render(
      <ThreadArtifactTree
        thread={{ id: 't-2', metadata: record(lamp()) }}
        current={false}
        expanded
      />
    );

    fireEvent.click(document.querySelector('[data-tree-topic="T2"]')!);

    expect(mockSelect).not.toHaveBeenCalled();
    expect(mockFocus).toHaveBeenCalledWith('t-2', 'T2');
    expect(document.querySelector('#elsewhere')).not.toBeNull();
  });

  it('an artifact of another thread is not a way into it either', () => {
    render(
      <ThreadArtifactTree
        thread={{ id: 't-2', metadata: record(lamp()) }}
        current={false}
        expanded
      />
    );

    fireEvent.click(document.querySelector('[data-tree-artifact="A1"]')!);

    expect(mockOpen).not.toHaveBeenCalled();
    expect(mockFocus).not.toHaveBeenCalled();
    expect(document.querySelector('#elsewhere')).toBeNull();
  });

  it('closes the history sheet on a phone, as in the current thread', () => {
    mockMobile.mockReturnValue(true);
    let sheet: ReturnType<typeof useSidebar> | undefined;
    const Sheet = () => {
      sheet = useSidebar();
      return null;
    };
    // The sheet's state lives in the provider, outside the routes: the tap
    // navigates away from the row that made it.
    renderBase(
      <RecoilRoot>
        <MemoryRouter initialEntries={['/thread/t-1']}>
          <SidebarProvider>
            <Sheet />
            <Routes>
              <Route
                path="/thread/t-1"
                element={
                  <ThreadArtifactTree
                    thread={{ id: 't-2', metadata: record(lamp()) }}
                    current={false}
                    expanded
                  />
                }
              />
              <Route path="/thread/:id" element={<p id="elsewhere">away</p>} />
            </Routes>
          </SidebarProvider>
        </MemoryRouter>
      </RecoilRoot>
    );
    act(() => sheet!.setOpenMobile(true));

    fireEvent.click(document.querySelector('[data-tree-topic="T2"]')!);

    expect(mockFocus).toHaveBeenCalledWith('t-2', 'T2');
    expect(document.querySelector('#elsewhere')).not.toBeNull();
    expect(sheet!.openMobile).toBe(false);
  });

  it('falls back to the record while the session has said nothing yet', () => {
    mockLive.mockReturnValue(EMPTY);

    render(
      <ThreadArtifactTree
        thread={{ id: 't-1', metadata: record(lamp()) }}
        current
      />
    );

    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);
  });

  it('draws nothing for a thread without topics, or with a bad record', () => {
    mockLive.mockReturnValue(EMPTY);

    const { container } = render(
      <>
        <ThreadArtifactTree thread={{ id: 't-1' }} current />
        <ThreadArtifactTree
          thread={{ id: 't-3', metadata: { [ARTIFACTS_META_KEY]: 'garbage' } }}
          current={false}
        />
      </>
    );

    expect(container.querySelector('[data-thread-tree]')).toBeNull();
  });

  it('keeps the tree of the thread it leaves, for the row it leaves behind', () => {
    // The list was fetched while the thread was new: its record has no
    // tree, and a switch does not fetch it again.
    const Row = ({ current }: { current: boolean }) => {
      const [history] = useRecoilState(threadHistoryState);
      return (
        <ThreadArtifactTree
          thread={history!.threads![0]}
          current={current}
          expanded
        />
      );
    };
    const app = (current: boolean) => (
      <RecoilRoot
        initializeState={({ set }) =>
          set(threadHistoryState, {
            threads: [{ id: 't-1', name: 'phones', createdAt: '' }]
          })
        }
      >
        <MemoryRouter>
          <SidebarProvider>
            <Row current={current} />
          </SidebarProvider>
        </MemoryRouter>
      </RecoilRoot>
    );
    const { rerender } = renderBase(app(true));
    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);

    // `clear()` on the way out: the atom is the next thread's, and empty.
    mockLive.mockReturnValue(EMPTY);
    rerender(app(false));

    expect(tree('t-1')!.hasAttribute('data-current')).toBe(false);
    expect(ids('[data-tree-topic]')).toEqual(['T1', 'T2']);
    expect(ids('[data-tree-artifact]')).toEqual(['A1', 'A1.1', 'A1.2', 'A2']);
  });
});

describe('the chevron on a chat row', () => {
  it('is drawn only for a thread with a tree, and folds it', () => {
    const onToggle = vi.fn();
    render(
      <>
        <ThreadTreeToggle
          thread={{ id: 't-2', metadata: record(lamp()) }}
          current={false}
          expanded={false}
          onToggle={onToggle}
        />
        <ThreadTreeToggle
          thread={{ id: 't-3' }}
          current={false}
          expanded={false}
          onToggle={onToggle}
        />
      </>
    );

    const toggles = document.querySelectorAll('[data-tree-toggle]');
    expect(toggles).toHaveLength(1);
    expect(toggles[0].getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggles[0]);
    expect(onToggle).toHaveBeenCalledTimes(1);
  });
});
