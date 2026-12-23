import { act, render } from '@testing-library/react';
import { useEffect } from 'react';
import { RecoilRoot, useRecoilValue, useSetRecoilState } from 'recoil';
import { beforeEach, describe, expect, it } from 'vitest';

// Sources, not the bundle -- see elementSidebarFrame.spec.tsx.
import { ChatTransportContext } from '../../libs/react-client/src/context';
import type { ServerMsg } from '../../libs/react-client/src/protocol';
import {
  type ThreadHistory,
  threadHistoryState,
  threadResumedState
} from '../../libs/react-client/src/state';
import type { SessionSink } from '../../libs/react-client/src/transport';
import { useChatSession } from '../../libs/react-client/src/useChatSession';

/**
 * `cl.name_thread` on an opened thread: the history row takes the name where
 * it stands. The old answer -- `thread.first_interaction` again -- refetched
 * the history, which put the list back to its first page.
 */

let sink: SessionSink | undefined;

const transport = {
  setSink: (next: SessionSink | undefined) => {
    sink = next;
  },
  attach: () => undefined,
  detach: () => undefined,
  send: () => undefined,
  subscribe: () => () => undefined,
  getSnapshot: () => ({
    phase: 'ready' as const,
    connected: true,
    error: false,
    superseded: false
  }),
  onMessage: () => () => undefined
};

let history: ThreadHistory | undefined;
let resumed = false;
let seed: (value: ThreadHistory) => void;

const Probe = () => {
  const { attach } = useChatSession();
  history = useRecoilValue(threadHistoryState);
  resumed = useRecoilValue(threadResumedState);
  seed = useSetRecoilState(threadHistoryState);
  useEffect(() => {
    attach({});
  }, [attach]);
  return null;
};

const mount = () =>
  render(
    <RecoilRoot>
      <ChatTransportContext.Provider value={transport as never}>
        <Probe />
      </ChatTransportContext.Provider>
    </RecoilRoot>
  );

const deliver = (...frames: ServerMsg[]) =>
  act(() => {
    for (const frame of frames) sink!.onFrame(frame);
  });

const row = (id: string, name: string) =>
  ({ id, name, createdAt: '2026-12-24T00:00:00Z' }) as never;

beforeEach(() => {
  sink = undefined;
});

describe('thread.renamed', () => {
  it('renames the row in place and keeps every loaded line', () => {
    mount();
    const loaded = Array.from({ length: 50 }, (_, i) => row(`t${i}`, `n${i}`));
    act(() =>
      seed({ threads: loaded, pageInfo: { hasNextPage: true } } as never)
    );

    deliver({ t: 'thread.renamed', threadId: 't7', name: 'Кружка 350 мл' });

    expect(history?.threads).toHaveLength(50);
    expect(history?.threads?.[7].name).toBe('Кружка 350 мл');
    expect(history?.threads?.[6].name).toBe('n6');
  });

  it('is a no-op before the history has loaded', () => {
    mount();
    deliver({ t: 'thread.renamed', threadId: 't7', name: 'x' });
    expect(history?.threads).toBeUndefined();
  });
});

describe('thread.first_interaction', () => {
  it('says a resume, not the name', () => {
    mount();
    deliver({
      t: 'thread.first_interaction',
      interaction: 'resume',
      threadId: 't1'
    });
    // A thread opened under the name "resume" is not a resume.
    expect(resumed).toBe(false);

    deliver({
      t: 'thread.first_interaction',
      interaction: 'Кружка',
      threadId: 't1',
      resume: true
    });
    expect(resumed).toBe(true);
  });
});
