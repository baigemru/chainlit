import { act, render } from '@testing-library/react';
import { useEffect } from 'react';
import { RecoilRoot, useRecoilValue } from 'recoil';
import { beforeEach, describe, expect, it } from 'vitest';

// The package's *sources*, not its bundle -- see `elementSidebarFrame.spec`:
// the bundle's `react` and `recoil` are second copies under this react-dom.
import {
  type IArtifactFocusRequest,
  type IArtifactsPulse,
  type IArtifactsState,
  artifactFocusRequestState,
  artifactsPulseState,
  artifactsState
} from '../../libs/react-client/src/artifactsState';
import { ChatTransportContext } from '../../libs/react-client/src/context';
import type {
  ClientMsg,
  ServerMsg
} from '../../libs/react-client/src/protocol';
import { elementSidebarState } from '../../libs/react-client/src/state';
import type { SessionSink } from '../../libs/react-client/src/transport';
import type { IElementSidebarState } from '../../libs/react-client/src/types';
import {
  useArtifactFocusRequest,
  useArtifacts
} from '../../libs/react-client/src/useArtifacts';
import { useChatInteract } from '../../libs/react-client/src/useChatInteract';
import { useChatSession } from '../../libs/react-client/src/useChatSession';

/**
 * A tap in another thread's tree, carried across the switch.
 *
 * Against the real frame handler and the real `clear()`: what is under test
 * is that the request survives the switch that wipes everything else, waits
 * for the *next* session's first frame, and is answered there and nowhere
 * else -- which is a property of the wiring, not of the decision function
 * (that one is `libs/react-client/tests/artifactFocus.spec.ts`).
 */

const sent: ClientMsg[] = [];
let sink: SessionSink | undefined;

const transport = {
  setSink: (next: SessionSink | undefined) => {
    sink = next;
  },
  attach: () => undefined,
  detach: () => undefined,
  send: (message: ClientMsg) => {
    sent.push(message);
  },
  subscribe: () => () => undefined,
  getSnapshot: () => ({
    phase: 'ready' as const,
    connected: true,
    error: false,
    superseded: false
  }),
  onMessage: () => () => undefined
};

let request: IArtifactFocusRequest | null;
let tree: IArtifactsState;
let pulse: IArtifactsPulse;
let panel: IElementSidebarState;
let ask: ReturnType<typeof useArtifactFocusRequest>;
let live: ReturnType<typeof useArtifacts>;
let clear: ReturnType<typeof useChatInteract>['clear'];

const Probe = () => {
  const { attach } = useChatSession();
  request = useRecoilValue(artifactFocusRequestState);
  tree = useRecoilValue(artifactsState);
  pulse = useRecoilValue(artifactsPulseState);
  panel = useRecoilValue(elementSidebarState);
  ask = useArtifactFocusRequest();
  live = useArtifacts();
  clear = useChatInteract().clear;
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

const ready = (sessionId: string, threadId: string): ServerMsg => ({
  t: 'session.ready',
  sessionId,
  threadId
});

/** The thread being left: one topic, nothing open. */
const thread1 = (rev = 1): ServerMsg => ({
  t: 'artifacts.state',
  topics: [{ id: 'T1', title: 'Ночник', related: [] }],
  artifacts: [{ id: 'A1', topic: 'T1', kind: 'search_text', title: 'Ночник' }],
  active: { topic: 'T1' },
  rev
});

/** The thread tapped into, as its session restates it: T1 chosen, A2's tab open behind it. */
const thread2 = (): ServerMsg => ({
  t: 'artifacts.state',
  topics: [
    { id: 'T1', title: 'Смартфон', related: [] },
    { id: 'T2', title: 'Чехлы', related: [] }
  ],
  artifacts: [
    {
      id: 'A1',
      topic: 'T1',
      kind: 'search_photo',
      title: 'Смартфон',
      slot: 'art-A1'
    },
    {
      id: 'A2',
      topic: 'T2',
      kind: 'search_text',
      title: 'Чехлы',
      slot: 'art-A2'
    }
  ],
  active: { topic: 'T1' },
  rev: 7
});

/** The handshake's panel, ahead of the tree as `restore()` sends it. */
const panel2 = (): ServerMsg[] => [
  {
    t: 'element.upsert',
    element: { type: 'text', id: 'el-1', name: 'cards', url: '/x' } as never
  },
  {
    t: 'sidebar.state',
    slots: [
      { id: 'art-A1', elementIds: ['el-1'] },
      { id: 'art-A2', elementIds: ['el-1'] }
    ],
    active: 'art-A1',
    visible: false,
    rev: 3
  }
];

/** Sit in t1, tap a node of t2, and switch: what the history row does. */
const tapIntoThread2 = (topic: string, aid?: string) => {
  mount();
  deliver(ready('s1', 't1'), thread1());
  act(() => ask('t2', topic, aid));
  act(() => clear({ threadId: 't2' }));
  sent.length = 0;
};

const artifactsUser = () => sent.filter((m) => m.t === 'artifacts.user');
const sidebarUser = () => sent.filter((m) => m.t === 'sidebar.user');

beforeEach(() => {
  sent.length = 0;
  sink = undefined;
});

describe('a tap in another thread’s tree', () => {
  it('survives the switch that clears everything else', () => {
    tapIntoThread2('T2', 'A2');

    // clear() emptied the tree: the request is the one thing meant to cross.
    expect(tree.topics).toEqual([]);
    expect(request).toEqual({ threadId: 't2', topic: 'T2', aid: 'A2' });
  });

  it('waits through the tail of the session it was made in', () => {
    mount();
    deliver(ready('s1', 't1'), thread1());
    act(() => ask('t2', 'T2', 'A2'));

    // Still in t1, before clear(): a later frame of the same session.
    deliver(thread1(2));

    expect(request).not.toBeNull();
    expect(artifactsUser()).toEqual([]);
  });

  it('opens the artifact on the first frame of the thread it names', () => {
    tapIntoThread2('T2', 'A2');
    const before = pulse.pulse;

    deliver(ready('s2', 't2'), ...panel2(), thread2());

    expect(request).toBeNull();
    expect(tree.active).toEqual({ topic: 'T2', aid: 'A2' });
    // Quoting the frame's rev, not the empty atom's 0 it replaced.
    expect(artifactsUser()).toEqual([
      { t: 'artifacts.user', op: 'open', topic: 'T2', aid: 'A2', rev: 7 }
    ]);
    // The tab the handshake restored, brought forward and raised.
    expect(panel.active).toBe('art-A2');
    expect(panel.visible).toBe(true);
    expect(sidebarUser()).toEqual([
      { t: 'sidebar.user', op: 'activate', slot: 'art-A2', rev: 3 },
      { t: 'sidebar.user', op: 'show', rev: 3 }
    ]);
    // The focused address is the session's baseline: no flash.
    expect(pulse).toEqual({ session: 's2', pulse: before });
  });

  it('chooses a topic without touching the panel', () => {
    tapIntoThread2('T2');

    deliver(ready('s2', 't2'), ...panel2(), thread2());

    expect(request).toBeNull();
    expect(tree.active).toEqual({ topic: 'T2' });
    expect(artifactsUser()).toEqual([
      { t: 'artifacts.user', op: 'select', topic: 'T2', rev: 7 }
    ]);
    expect(sidebarUser()).toEqual([]);
    expect(panel.active).toBe('art-A1');
  });

  it('never fires in another thread, and is dropped there', () => {
    // The server refused the resume and opened t9 instead.
    tapIntoThread2('T2', 'A2');

    deliver(ready('s2', 't9'), ...panel2(), thread2());

    expect(request).toBeNull();
    expect(tree.active).toEqual({ topic: 'T1' });
    expect(artifactsUser()).toEqual([]);

    // And t2 opened by hand later lands where it was.
    act(() => clear({ threadId: 't2' }));
    deliver(ready('s3', 't2'), thread2());
    expect(tree.active).toEqual({ topic: 'T1' });
    expect(artifactsUser()).toEqual([]);
  });

  it('is dropped without a word when the node is gone', () => {
    tapIntoThread2('T2', 'A9');

    deliver(ready('s2', 't2'), ...panel2(), thread2());

    expect(request).toBeNull();
    expect(tree.active).toEqual({ topic: 'T1' });
    expect(artifactsUser()).toEqual([]);
    expect(sidebarUser()).toEqual([]);
  });
});

describe('a tap in the thread’s own tree', () => {
  it('opens through the same path: tell the server, raise the tab', () => {
    // The shared `performArtifactsOp` the focus request goes through too.
    mount();
    deliver(ready('s2', 't2'), ...panel2(), thread2());
    sent.length = 0;

    act(() => live.open('A2'));

    expect(tree.active).toEqual({ topic: 'T2', aid: 'A2' });
    expect(artifactsUser()).toEqual([
      { t: 'artifacts.user', op: 'open', topic: 'T2', aid: 'A2', rev: 7 }
    ]);
    expect(panel.active).toBe('art-A2');
    expect(panel.visible).toBe(true);
    // A tap in place is news: the chip flashes.
    expect(pulse.pulse).toBe(1);

    act(() => live.select('T1', 'A1'));
    expect(panel.active).toBe('art-A1');
    expect(sidebarUser().at(-1)).toEqual({
      t: 'sidebar.user',
      op: 'activate',
      slot: 'art-A1',
      rev: 3
    });
  });
});
