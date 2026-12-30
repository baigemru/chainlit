/**
 * A click with no session to address (stand 759d4bdf, 23.12): the handle
 * `session.ready` brings was not there yet, and the button returned without
 * a word -- no request, no toast, a dead click. It now waits for the handle;
 * none in time and the person is told. What waits never outlives its
 * screen, never crosses into another thread, and never multiplies.
 */
import { ReadOnlyContext } from '@/contexts/ReadOnlyContext';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MessageContext, defaultMessageContext } from 'contexts/MessageContext';
import type { ReactNode } from 'react';
import { RecoilRoot, useSetRecoilState } from 'recoil';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  type ChainlitAPI,
  ChainlitContext,
  type ICustomElement,
  currentThreadIdState,
  sessionIdState
} from '@chainlit/react-client';

import CustomElement from '@/components/Elements/CustomElement';
import { resetElementSourceCache } from '@/components/Elements/CustomElement/source';
import { ActionButton } from '@/components/chat/Messages/Message/Buttons/Actions/ActionButton';

const spies = vi.hoisted(() => ({
  toasts: [] as string[],
  superseded: false
}));

vi.mock('@chainlit/react-client', async () => {
  const { atom } = await import('recoil');
  const { createContext } = await import('react');
  return {
    MOBILE_BREAKPOINT: 768,
    sessionIdState: atom<string | undefined>({
      key: 'no-session/SessionId',
      default: undefined
    }),
    currentThreadIdState: atom<string | undefined>({
      key: 'no-session/ThreadId',
      default: 'thread-A'
    }),
    askUserState: atom<unknown>({
      key: 'no-session/AskUser',
      default: undefined
    }),
    ChainlitContext: createContext(undefined),
    useChatTransport: () => ({
      getSnapshot: () => ({ superseded: spies.superseded })
    }),
    useAuth: () => ({ user: { identifier: 'alice' } }),
    useChatInteract: () => ({ sendMessage: () => undefined })
  };
});

vi.mock('sonner', () => ({
  toast: {
    error: (text: string) => spies.toasts.push(text),
    info: (text: string) => spies.toasts.push(text)
  }
}));

vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({ t: (key: string) => key })
}));

const ELEMENT_SOURCE = `
import { useEffect } from 'react';

export default function More() {
  useEffect(() => { if (props.selfUpdate) updateElement({ ...props, seen: true }); }, []);
  return <button data-testid="more" onClick={() => callAction({ id: 'act-more', name: 'more', payload: {} })}>more</button>;
}
`;

const posts: Array<[string, string]> = [];
const updates: string[] = [];
const apiClient = {
  httpEndpoint: 'http://test',
  buildEndpoint: (path: string) => path,
  get: async () => ({ text: async () => ELEMENT_SOURCE }),
  callAction: async (
    action: { id?: string; name: string },
    session: string
  ) => {
    posts.push([action.id ?? action.name, session]);
  },
  updateElement: async (_element: unknown, session: string) => {
    updates.push(session);
  }
} as unknown as ChainlitAPI;

let setSession: (id: string | undefined) => void = () => undefined;
let setThread: (id: string | undefined) => void = () => undefined;
const Handles = () => {
  setSession = useSetRecoilState(sessionIdState);
  setThread = useSetRecoilState(currentThreadIdState);
  return null;
};

const Shell = ({ children }: { children: ReactNode }) => (
  <RecoilRoot>
    <Handles />
    <ChainlitContext.Provider value={apiClient as never}>
      <MessageContext.Provider value={defaultMessageContext}>
        {children}
      </MessageContext.Provider>
    </ChainlitContext.Provider>
  </RecoilRoot>
);

const action = {
  id: 'more',
  name: 'more',
  label: 'More',
  forId: 'm1',
  payload: {}
} as any;

const element = (props: Record<string, unknown> = {}): ICustomElement => ({
  id: 'el-more',
  type: 'custom',
  name: 'More',
  display: 'inline',
  forId: 'step-1',
  props
});

const settle = async () => {
  await act(async () => {
    for (let i = 0; i < 6; i++) await Promise.resolve();
  });
};

const elapse = async (ms: number) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};

beforeEach(() => {
  posts.length = 0;
  updates.length = 0;
  spies.toasts.length = 0;
  spies.superseded = false;
  resetElementSourceCache();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.spyOn(console, 'warn').mockImplementation(() => undefined);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('a button pressed before the session is there', () => {
  it('waits for the handshake and then reaches the server', async () => {
    render(
      <Shell>
        <ActionButton action={action} />
      </Shell>
    );
    fireEvent.click(document.getElementById('more')!);
    expect(posts).toEqual([]);

    await act(async () => setSession('session-2'));

    expect(posts).toEqual([['more', 'session-2']]);
    expect(spies.toasts).toEqual([]);
  });

  it('says the server could not be reached instead of dropping the click', async () => {
    render(
      <Shell>
        <ActionButton action={action} />
      </Shell>
    );
    fireEvent.click(document.getElementById('more')!);
    await elapse(10_000);

    expect(posts).toEqual([]);
    expect(spies.toasts).toEqual(['common.status.error.serverConnection']);
  });

  it('is dropped without a word when its screen goes away', async () => {
    const view = render(
      <Shell>
        <ActionButton action={action} />
      </Shell>
    );
    fireEvent.click(document.getElementById('more')!);
    view.unmount();
    await elapse(10_000);

    expect(posts).toEqual([]);
    expect(spies.toasts).toEqual([]);
  });

  it('is not sent once the window speaks for another thread', async () => {
    // clear(): the old thread's handle and address go, the next session
    // brings another thread. The server looks the callback up by name, so
    // the old thread's action would run there.
    render(
      <Shell>
        <ActionButton action={action} />
      </Shell>
    );
    fireEvent.click(document.getElementById('more')!);
    await act(async () => {
      setThread('thread-B');
      setSession('session-B');
    });

    expect(posts).toEqual([]);
    expect(spies.toasts).toEqual([]);
  });
});

describe('a custom element calling before the session is there', () => {
  it('sends one request however many times it is pressed while waiting', async () => {
    render(
      <Shell>
        <CustomElement element={element()} />
      </Shell>
    );
    await settle();
    const more = await screen.findByTestId('more');
    fireEvent.click(more);
    fireEvent.click(more);
    fireEvent.click(more);

    await act(async () => setSession('session-3'));
    await settle();

    expect(posts).toEqual([['act-more', 'session-3']]);
  });

  it('times out with one toast, not one per call', async () => {
    render(
      <Shell>
        <CustomElement element={element({ selfUpdate: true })} />
      </Shell>
    );
    await settle();
    fireEvent.click(await screen.findByTestId('more'));
    await elapse(10_000);

    expect(posts).toEqual([]);
    expect(updates).toEqual([]);
    expect(spies.toasts).toEqual(['common.status.error.serverConnection']);
  });

  it('in a read-only transcript neither waits nor raises a toast', async () => {
    render(
      <Shell>
        <ReadOnlyContext.Provider value={true}>
          <CustomElement element={element({ selfUpdate: true })} />
        </ReadOnlyContext.Provider>
      </Shell>
    );
    await settle();
    fireEvent.click(await screen.findByTestId('more'));
    await elapse(10_000);
    await act(async () => setSession('session-late'));

    expect(posts).toEqual([]);
    expect(updates).toEqual([]);
    expect(spies.toasts).toEqual([]);
  });
});

describe('a button pressed in a window another one took the chat from', () => {
  it('is not sent and says where the chat is, for a button and an element', async () => {
    // The handle outlives the takeover, and so does the session: sent, the
    // action would run -- and charge -- with its answer in the other window.
    spies.superseded = true;
    render(
      <Shell>
        <ActionButton action={action} />
        <CustomElement element={element()} />
      </Shell>
    );
    await act(async () => setSession('session-taken'));
    await settle();
    fireEvent.click(document.getElementById('more')!);
    fireEvent.click(await screen.findByTestId('more'));
    await settle();

    expect(posts).toEqual([]);
    expect(spies.toasts).toEqual([
      'common.status.error.openElsewhere',
      'common.status.error.openElsewhere'
    ]);

    // Attached again (a reload, a return to the chat): the buttons work.
    spies.superseded = false;
    fireEvent.click(document.getElementById('more')!);
    await settle();
    expect(posts).toEqual([['more', 'session-taken']]);
  });
});
