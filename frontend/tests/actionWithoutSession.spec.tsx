import { act, fireEvent, render } from '@testing-library/react';
import { MessageContext, defaultMessageContext } from 'contexts/MessageContext';
import { createContext } from 'react';
import { RecoilRoot, atom, useSetRecoilState } from 'recoil';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { IAction } from '@chainlit/react-client';

import { ActionButton } from '@/components/chat/Messages/Message/Buttons/Actions/ActionButton';

import { useSessionHandle } from '@/hooks/useSessionHandle';

/**
 * A click with no session to address (stand 759d4bdf, 23.12): the handle
 * `session.ready` brings was not there yet, and the button returned without
 * a word -- no request, no toast, a dead click. It now waits for the handle
 * and, when none comes in time, says the server could not be reached.
 */

const calls: Array<[string, string]> = [];
const toasts: string[] = [];

const sessionId = atom<string | undefined>({
  key: 'ActionWithoutSessionId',
  default: undefined
});

vi.mock('@chainlit/react-client', () => ({
  MOBILE_BREAKPOINT: 768,
  ChainlitContext: createContext<any>({
    buildEndpoint: (path: string) => path,
    callAction: async (action: IAction, session: string) => {
      calls.push([action.id, session]);
    }
  }),
  get sessionIdState() {
    return sessionId;
  }
}));

vi.mock('sonner', () => ({
  toast: { error: (text: string) => toasts.push(text) }
}));

vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({ t: (key: string) => key })
}));

const action = {
  id: 'more',
  name: 'more',
  label: 'More',
  forId: 'm1',
  payload: {}
} as any;

let setSession: (id: string | undefined) => void = () => undefined;
const Handle = () => {
  setSession = useSetRecoilState(sessionId);
  return null;
};

const renderButton = () =>
  render(
    <RecoilRoot>
      <Handle />
      <MessageContext.Provider value={defaultMessageContext}>
        <ActionButton action={action} />
      </MessageContext.Provider>
    </RecoilRoot>
  );

beforeEach(() => {
  calls.length = 0;
  toasts.length = 0;
  vi.useFakeTimers();
});

afterEach(() => vi.useRealTimers());

describe('a click before the session is there', () => {
  it('waits for the handshake and then reaches the server', async () => {
    renderButton();
    fireEvent.click(document.getElementById('more')!);
    expect(calls).toEqual([]);

    await act(async () => setSession('session-2'));

    expect(calls).toEqual([['more', 'session-2']]);
    expect(toasts).toEqual([]);
  });

  it('says the server could not be reached instead of dropping the click', async () => {
    renderButton();
    fireEvent.click(document.getElementById('more')!);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });

    expect(calls).toEqual([]);
    expect(toasts).toEqual(['common.status.error.serverConnection']);
  });
});

describe('the hook under the custom element', () => {
  const Probe = ({ onReady }: { onReady: (run: any) => void }) => {
    onReady(useSessionHandle());
    return null;
  };

  const mount = () => {
    let run: any;
    const view = render(
      <RecoilRoot>
        <Handle />
        <Probe onReady={(r) => (run = r)} />
      </RecoilRoot>
    );
    return { view, run: (...args: any[]) => run(...args) };
  };

  it('sends one request for a press repeated while waiting', async () => {
    const { run } = mount();
    const sent: string[] = [];
    const press = () => run((id: string) => sent.push(id), 'action:more:{}');
    press();
    press();
    await act(async () => setSession('session-3'));
    expect(sent).toEqual(['session-3']);
  });

  it('drops a waiting call without a word when its screen goes away', async () => {
    const { view, run } = mount();
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const sent: string[] = [];
    run((id: string) => sent.push(id));
    view.unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(sent).toEqual([]);
    expect(toasts).toEqual([]);
    expect(warn).not.toHaveBeenCalled();
    warn.mockRestore();
  });
});
