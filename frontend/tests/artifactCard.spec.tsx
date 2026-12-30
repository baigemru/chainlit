import { act, fireEvent, render } from '@testing-library/react';
import { MessageContext, defaultMessageContext } from 'contexts/MessageContext';
import i18n from 'i18next';
import { createContext, useSyncExternalStore } from 'react';
import { initReactI18next } from 'react-i18next';
import { RecoilRoot, atom } from 'recoil';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi
} from 'vitest';

import type {
  IAction,
  IArtifactCard,
  IArtifactNode,
  IStep
} from '@chainlit/react-client';

import { Message } from '@/components/chat/Messages/Message';

/**
 * The artifact card in the feed, drawn through the real `Message`.
 *
 * The node store below stands in for the artifacts atom the way Recoil
 * behaves: a hook subscribed to it re-renders on its own when a frame
 * lands, while the memoised `Message` above it does not. That is what makes
 * "updated in place" a claim about the DOM and not about a re-render the
 * test forced.
 */
let nodes: Record<string, IArtifactNode> = {};
const listeners = new Set<() => void>();
const frame = (next: Record<string, IArtifactNode>) => {
  nodes = next;
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

const mockOpen = vi.fn();
const mockCallAction = vi.fn(async () => undefined);

vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  MOBILE_BREAKPOINT: 768,
  // The package's atoms are built by the bundle's own `recoil`; an atom from
  // that copy is not an atom to the `RecoilRoot` here.
  sessionIdState: atom<string | undefined>({
    key: 'ArtifactCardSessionId',
    default: 'session-1'
  }),
  currentThreadIdState: atom<string | undefined>({
    key: 'ArtifactCardSessionId-thread',
    default: undefined
  }),
  useChatTransport: () => ({ getSnapshot: () => ({ superseded: false }) }),
  ChainlitContext: createContext<any>({
    buildEndpoint: (path: string) => path,
    callAction: (...args: unknown[]) => mockCallAction(...(args as []))
  }),
  useArtifactNode: (aid: string) =>
    useSyncExternalStore(subscribe, () => nodes[aid]),
  useArtifacts: () => ({
    open: mockOpen,
    state: { topics: [{ id: 'T1', title: 'Смартфон Xiaomi', related: [] }] }
  })
}));

vi.mock('@/components/chat/Messages/Message/Content', () => ({
  MessageContent: ({ message }: { message: IStep }) => (
    <div data-test="message-content">{`content:${message.output}`}</div>
  )
}));

vi.mock('@/components/chat/Messages/Message/Avatar', () => ({
  MessageAvatar: () => null
}));

// The plain message's own buttons read config and history; the card's do not
// go through them, so they are switched off for the one test that needs the
// plain branch.
vi.mock('@/components/chat/Messages/Message/Buttons', () => ({
  MessageButtons: () => null
}));

vi.mock('@/components/chat/Messages/Message/AskActionButtons', () => ({
  AskActionButtons: () => null
}));

vi.mock('@/components/chat/Messages/Message/AskFileButton', () => ({
  AskFileButton: () => null
}));

vi.mock('hooks/useLayoutMaxWidth', () => ({
  useLayoutMaxWidth: () => '48rem'
}));

const OUTPUT = 'A1 · Поиск по фото · Смартфон — 20 карточек, ¥410–980';

const step: IStep = {
  id: 'card-step-1',
  name: 'PANDAPOISK',
  type: 'assistant_message',
  output: OUTPUT,
  createdAt: '2026-12-20T00:00:00',
  artifact: 'A1'
} as IStep;

// The client's shape, defaults filled in: what `useArtifactNode` hands over.
const emptyCard: IArtifactCard = {
  kindLabel: 'Поиск по фото',
  progressText: '',
  facts: [],
  thumbs: [],
  more: 0,
  actions: []
};

// As `toAction` leaves it: no `forId`, which the application need not say.
const action = (id: string, name: string, label: string): IAction =>
  ({ id, name, label, payload: { aid: 'A1' } }) as unknown as IAction;

const running: IArtifactNode = {
  id: 'A1',
  topic: 'T1',
  kind: 'search_photo',
  title: 'Смартфон',
  status: 'running',
  summary: '',
  card: { ...emptyCard, progress: 0.3, progressText: 'Ищу в каталоге 1688' }
};

const ready: IArtifactNode = {
  ...running,
  status: 'ready',
  summary: '20 карточек, ¥410–980, 8 фабрик',
  card: {
    ...emptyCard,
    facts: [{ label: 'карточек', value: '20' }],
    thumbs: [
      { url: 'https://img/1.jpg', price: '¥410', label: '' },
      { url: 'https://img/2.jpg', price: '¥455', label: '' },
      { url: 'https://img/3.jpg', price: '¥590', label: '' },
      { url: 'https://img/4.jpg', price: '¥980', label: '' }
    ],
    more: 16,
    actions: [
      {
        ...action('act-1', 'analyze', 'Давай я разберу выдачу'),
        variant: 'primary'
      },
      action('act-2', 'shortlist', 'Собрать шорт-лист')
    ]
  }
};

const setWidth = (width: number) =>
  Object.defineProperty(window, 'innerWidth', {
    value: width,
    configurable: true,
    writable: true
  });

const renderStep = (s: IStep = step) =>
  render(
    <RecoilRoot>
      <MessageContext.Provider value={defaultMessageContext}>
        <Message message={s} elements={[]} actions={[]} indent={0} />
      </MessageContext.Provider>
    </RecoilRoot>
  );

const card = () =>
  document.querySelector<HTMLElement>('[data-artifact-card="A1"]');

beforeAll(async () => {
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  nodes = {};
  setWidth(1024);
});

afterEach(() => {
  setWidth(1024);
});

describe('ArtifactCard in the feed', () => {
  it('draws the card from the node, not the step text', () => {
    frame({ A1: ready });
    renderStep();

    expect(card()).not.toBeNull();
    const typeLine = card()!.querySelector('[data-artifact-type-line]')!;
    expect(typeLine.textContent).toBe('A1 · Поиск по фото · T1');
    expect(typeLine.getAttribute('title')).toBe('T1 · Смартфон Xiaomi');
    expect(card()!.textContent).toContain('Смартфон');
    expect(card()!.textContent).toContain('карточек 20');
    expect(document.querySelector('[data-test="message-content"]')).toBeNull();
    expect(document.body.textContent).not.toContain(OUTPUT);
  });

  it('says the summary only when the card has no facts of its own', () => {
    // The facts are the card's short version of the summary; both at once
    // say the same thing twice (owner, 23.12). The summary stays the node's
    // line for the topic tab and the registry.
    frame({ A1: ready });
    renderStep();
    expect(card()!.textContent).not.toContain('¥410–980');

    act(() => frame({ A1: { ...ready, card: { ...ready.card!, facts: [] } } }));
    expect(card()!.textContent).toContain('20 карточек, ¥410–980, 8 фабрик');
  });

  it('updates the same DOM node when a new frame lands', () => {
    frame({ A1: running });
    renderStep();
    const before = card();
    expect(before!.getAttribute('data-status')).toBe('running');

    act(() => frame({ A1: ready }));

    expect(card()).toBe(before);
    expect(card()!.getAttribute('data-status')).toBe('ready');
    expect(document.querySelectorAll('[data-artifact-card]')).toHaveLength(1);
  });

  it('shows a progress bar and its line only while running', () => {
    frame({ A1: running });
    renderStep();

    expect(card()!.querySelector('[data-artifact-progress]')).not.toBeNull();
    expect(card()!.textContent).toContain('Ищу в каталоге 1688');

    // The status decides, not whether the application cleared the fields:
    // a finished search with its last progress still in the card has none.
    act(() =>
      frame({
        A1: {
          ...ready,
          card: {
            ...ready.card!,
            progress: 1,
            progressText: 'Ищу в каталоге 1688'
          }
        }
      })
    );

    expect(card()!.querySelector('[data-artifact-progress]')).toBeNull();
    expect(card()!.textContent).not.toContain('Ищу в каталоге 1688');
  });

  it('marks a failed search with the destructive colour', () => {
    frame({ A1: { ...ready, status: 'failed' } });
    renderStep();

    const badge = card()!.querySelector('[data-artifact-status]')!;
    expect(badge.getAttribute('data-artifact-status')).toBe('failed');
    expect(badge.className).toContain('text-destructive');
  });

  it('shows the thumbnails with prices and "+N" last', () => {
    frame({ A1: ready });
    renderStep();

    const thumbs = card()!.querySelectorAll('[data-artifact-thumb]');
    expect(thumbs).toHaveLength(4);
    expect(thumbs[0].textContent).toBe('¥410');
    const strip = card()!.querySelector('[data-artifact-thumbs]')!;
    expect(strip.lastElementChild!.textContent).toBe('+16');
    expect(strip.className).toContain('overflow-x-auto');
  });

  it('lines the buttons up in a row on a computer', () => {
    frame({ A1: ready });
    renderStep();
    const desktop = card()!.querySelector('[data-artifact-actions]')!;
    expect(desktop.getAttribute('data-artifact-actions')).toBe('row');
    expect(desktop.className).not.toContain('flex-col');
  });

  it('stacks the buttons in a column on a phone', () => {
    setWidth(390);
    frame({ A1: ready });
    renderStep();

    const column = card()!.querySelector('[data-artifact-actions]')!;
    expect(column.getAttribute('data-artifact-actions')).toBe('column');
    expect(column.className).toContain('flex-col');
    expect(column.querySelectorAll('button')).toHaveLength(2);
  });

  it('sends a button to the application with the artifact in its payload', async () => {
    frame({ A1: ready });
    renderStep();

    await act(async () => {
      fireEvent.click(document.getElementById('act-1')!);
    });

    expect(mockCallAction).toHaveBeenCalledTimes(1);
    const [action, session] = mockCallAction.mock.calls[0] as unknown as [
      any,
      string
    ];
    expect(action.name).toBe('analyze');
    expect(action.payload).toEqual({ aid: 'A1' });
    expect(action.forId).toBe('card-step-1');
    expect(session).toBe('session-1');
    expect(mockOpen).not.toHaveBeenCalled();
  });

  it('opens the artifact on a tap at a thumbnail, "+N" or the title', () => {
    frame({ A1: ready });
    renderStep();

    fireEvent.click(card()!.querySelectorAll('[data-artifact-thumb]')[2]);
    fireEvent.click(card()!.querySelector('[data-artifact-more]')!);
    fireEvent.click(card()!.querySelector('[data-artifact-open="title"]')!);

    expect(mockOpen).toHaveBeenCalledTimes(3);
    expect(mockOpen).toHaveBeenNthCalledWith(1, 'A1');
    expect(mockCallAction).not.toHaveBeenCalled();
  });

  it('says the step text where there is no node', () => {
    renderStep();

    expect(card()!.hasAttribute('data-artifact-fallback')).toBe(true);
    expect(card()!.textContent).toBe(OUTPUT);
    expect(card()!.querySelector('button')).toBeNull();
  });

  it('leaves an ordinary assistant message alone', () => {
    renderStep({ ...step, artifact: undefined } as IStep);

    expect(card()).toBeNull();
    expect(
      document.querySelector('[data-test="message-content"]')
    ).not.toBeNull();
  });
});
