import { useCallback, useMemo } from 'react';
import {
  RecoilState,
  useRecoilCallback,
  useRecoilValue,
  useSetRecoilState
} from 'recoil';
import { elementSidebarNewsState, elementSidebarState } from 'src/state';
import { IElementSidebarState } from 'src/types';

import {
  EMPTY_ARTIFACTS,
  IArtifactAddress,
  IArtifactFocusRequest,
  IArtifactNode,
  IArtifactTopic,
  IArtifactsState,
  artifactFocusRequestState,
  artifactNodeState,
  artifactsState,
  sameAddress
} from './artifactsState';
import { useChatTransport } from './context';
import { EMPTY_SIDEBAR, applySidebarOp } from './useElementSidebar';

/**
 * The two things a person does to the thread's address, and the tree the
 * registry, the topic tab and the history list draw.
 *
 * There is no chip and no "clear" (owner's decision 23.12): the address is
 * the thread's inner state, a hint to the agent of what the person is
 * looking at. A topic tapped in the history moves it quietly and opens the
 * topic's tab; an artifact opened from the registry or its card moves it
 * and brings its tab forward.
 *
 * A thin client, like the panel's: the operation is applied here at once and
 * `artifacts.user` tells the server which `rev` it was done against. The
 * server answers a matching `rev` with silence and anything else with a full
 * `artifacts.state`, which overwrites the guess.
 *
 * The panel half of a choice is done here too, with the panel's own
 * reducer and frames (`followInPanel`), and not by the server: its answer
 * to `artifacts.user` never carries `sidebar.state`, and a server frame
 * that raised the panel would be
 * dropped on a phone anyway -- so "open A2" from the registry sheet would
 * open nothing there. `select` switches the tab without raising the panel,
 * `open` raises it. A slot the panel does not hold is left to the
 * application's `on_artifact_select` hook, which refills it.
 */

export type ArtifactsOperation =
  | { op: 'select'; topic: string; aid?: string }
  | { op: 'open'; aid: string };

/**
 * Apply one operation to the address.
 *
 * Pure, exported and tested on its own. Never moves `rev`: that is the
 * server's count of its own mutations, and the next `artifacts.user` must
 * quote the one this guess was made against. A choice the tree cannot back
 * -- an unknown topic, an artifact in another topic -- changes nothing; the
 * server's answer to it is a full frame anyway. Returns `state` itself when
 * nothing moved.
 */
export const applyArtifactsOp = (
  state: IArtifactsState,
  operation: ArtifactsOperation
): IArtifactsState => {
  let active: IArtifactAddress;
  switch (operation.op) {
    case 'select': {
      if (!state.topics.some((topic) => topic.id === operation.topic)) {
        return state;
      }
      if (operation.aid !== undefined) {
        const node = state.artifacts.find((n) => n.id === operation.aid);
        if (!node || node.topic !== operation.topic) return state;
      }
      active = {
        topic: operation.topic,
        ...(operation.aid !== undefined ? { aid: operation.aid } : {})
      };
      break;
    }
    case 'open': {
      const node = state.artifacts.find((n) => n.id === operation.aid);
      if (!node) return state;
      active = { topic: node.topic, aid: node.id };
      break;
    }
  }
  return sameAddress(state.active, active) ? state : { ...state, active };
};

/**
 * What the first frames of a session do to a pending focus request.
 *
 * `keep` is false once the request has had its answer, applied or not.
 * Only the first frame of a session decides: a later one is the tail of the
 * session the tap was made in, still talking until `clear()` detaches it,
 * and must neither apply the request there nor throw it away. A first frame
 * from a thread other than the request's drops it (see
 * `artifactFocusRequestState`); in the right thread the topic, when it is
 * still there, is chosen -- which opens its tab, as a tap in place would.
 */
export const resolveArtifactFocus = (
  request: IArtifactFocusRequest,
  sessionThread: string | undefined,
  first: boolean,
  state: IArtifactsState
): { keep: boolean; operation?: ArtifactsOperation } => {
  if (!first) return { keep: true };
  if (sessionThread !== request.threadId) return { keep: false };
  return state.topics.some((topic) => topic.id === request.topic)
    ? { keep: false, operation: { op: 'select', topic: request.topic } }
    : { keep: false };
};

type SetRecoil = <T>(
  atom: RecoilState<T>,
  value: T | ((previous: T) => T)
) => void;

/**
 * Say one operation to the server, quoting the `rev` of `state`.
 *
 * `state` is passed in rather than read: the tap reads the atom, the focus
 * request answers a frame that is being written in the same callback, and
 * a snapshot taken before that write would quote the previous session's
 * `rev`.
 */
const sendArtifactsOp = (
  transport: ReturnType<typeof useChatTransport>,
  state: IArtifactsState,
  operation: ArtifactsOperation
): void => {
  switch (operation.op) {
    case 'select':
      transport.send({
        t: 'artifacts.user',
        op: 'select',
        topic: operation.topic,
        aid: operation.aid,
        rev: state.rev
      });
      return;
    case 'open':
      transport.send({
        t: 'artifacts.user',
        op: 'open',
        topic: state.artifacts.find((n) => n.id === operation.aid)?.topic,
        aid: operation.aid,
        rev: state.rev
      });
      return;
  }
};

/**
 * The panel half of a choice. A topic alone opens the topic's tab -- the
 * engine's, drawn from the tree (`topicSlot`), structural, so the server
 * answers with the panel. An artifact brings its tab forward, and for
 * `open` raises the panel. The same operations `useElementSidebar().dispatch`
 * would make, written into the same atom and said with the same frames;
 * spelled out here because the focus request is answered from the frame
 * handler, which must not subscribe every caller of `useChatSession` to the
 * panel. An artifact slot the panel does not hold is left alone: the server
 * calls the application's `on_artifact_select`, which refills it.
 */
const followInPanel = (
  set: SetRecoil,
  transport: ReturnType<typeof useChatTransport>,
  panel: IElementSidebarState,
  state: IArtifactsState,
  operation: ArtifactsOperation
): void => {
  if (operation.op === 'select' && operation.aid === undefined) {
    transport.send({
      t: 'sidebar.user',
      op: 'topic',
      topic: operation.topic,
      rev: panel.rev
    });
    set(
      elementSidebarState,
      applySidebarOp(panel, { op: 'topic', topic: operation.topic })
    );
    return;
  }
  const aid = operation.aid!;
  const slot = state.artifacts.find((n) => n.id === aid)?.slot;
  if (!slot || !panel.slots.some((s) => s.id === slot)) return;
  transport.send({ t: 'sidebar.user', op: 'activate', slot, rev: panel.rev });
  let next = applySidebarOp(panel, { op: 'activate', slot });
  // `select` switches the tab only: on a phone the panel is a sheet over the
  // feed. `open` is a request to see it.
  if (operation.op === 'open') {
    transport.send({ t: 'sidebar.user', op: 'show', rev: panel.rev });
    next = applySidebarOp(next, { op: 'show' });
    set(elementSidebarNewsState, (news) =>
      news.hot ? { ...news, hot: false } : news
    );
  }
  set(elementSidebarState, next);
};

/**
 * Do one operation: tell the server, follow in the panel, and return the
 * address it leaves. The tap and the focus request go through this one
 * function, so a node opened from another thread's tree lands exactly as it
 * would from this one's.
 */
export const performArtifactsOp = (
  set: SetRecoil,
  transport: ReturnType<typeof useChatTransport>,
  state: IArtifactsState,
  panel: IElementSidebarState,
  operation: ArtifactsOperation
): IArtifactsState => {
  sendArtifactsOp(transport, state, operation);
  followInPanel(set, transport, panel, state, operation);
  return applyArtifactsOp(state, operation);
};

export interface IArtifactTreeNode {
  node: IArtifactNode;
  children: IArtifactTreeNode[];
}

export interface IArtifactTreeTopic {
  topic: IArtifactTopic;
  /** The topic's searches: nodes without a parent, and their descendants. */
  roots: IArtifactTreeNode[];
}

/**
 * Topics → roots → children, each level in the order of the arrays.
 *
 * A node whose parent is missing or sits in another topic is drawn as a
 * root of its own topic rather than lost: the server forbids both, but a
 * record from an older engine read off another thread is not the server's
 * live model. A node of an unknown topic has nowhere to go and is skipped.
 */
export const buildArtifactTree = (
  state: Pick<IArtifactsState, 'topics' | 'artifacts'>
): IArtifactTreeTopic[] => {
  const byId = new Map(state.artifacts.map((node) => [node.id, node]));
  const isRoot = (node: IArtifactNode) => {
    const parent = node.parent ? byId.get(node.parent) : undefined;
    return !parent || parent.topic !== node.topic || parent.id === node.id;
  };
  const children = new Map<string, IArtifactNode[]>();
  for (const node of state.artifacts) {
    if (isRoot(node)) continue;
    const siblings = children.get(node.parent!) ?? [];
    siblings.push(node);
    children.set(node.parent!, siblings);
  }
  // A walk from the roots only, so a parent cycle -- which no root can be
  // part of -- is never entered: its nodes are simply not drawn.
  const grow = (node: IArtifactNode): IArtifactTreeNode => ({
    node,
    children: (children.get(node.id) ?? []).map(grow)
  });
  return state.topics.map((topic) => ({
    topic,
    roots: state.artifacts
      .filter((node) => node.topic === topic.id && isRoot(node))
      .map(grow)
  }));
};

const useArtifacts = () => {
  const state = useRecoilValue(artifactsState);
  const transport = useChatTransport();

  const tree = useMemo(() => buildArtifactTree(state), [state]);

  /**
   * Apply here, tell the server, follow in the panel.
   *
   * `rev` is read out of the snapshot, not off this render: a tap can land
   * in the same tick as a frame, and a stale quote would earn a redraw that
   * was not needed.
   */
  const apply = useRecoilCallback(
    ({ set, snapshot }) =>
      (operation: ArtifactsOperation): void => {
        const previous =
          snapshot.getLoadable(artifactsState).valueMaybe() ?? EMPTY_ARTIFACTS;
        const panel =
          snapshot.getLoadable(elementSidebarState).valueMaybe() ??
          EMPTY_SIDEBAR;
        set(
          artifactsState,
          performArtifactsOp(set, transport, previous, panel, operation)
        );
      },
    [transport]
  );

  // Stable, like the panel's `dispatch`: a component may well list them in
  // an effect's dependencies.
  const select = useCallback(
    (topic: string, aid?: string) => apply({ op: 'select', topic, aid }),
    [apply]
  );

  const open = useCallback(
    (aid: string) => apply({ op: 'open', aid }),
    [apply]
  );

  return {
    state,
    /** The thread's address: what the next message carries as a hint. */
    address: state.active,
    tree,
    select,
    open
  };
};

/**
 * Ask for another thread to open on one of its topics.
 *
 * Only the request: the caller navigates, and the frame handler of the
 * session that opens there does the rest (`artifactFocusRequestState`).
 * A setter and no subscription, so a history row that offers the tap does
 * not redraw on every frame of the live thread.
 */
const useArtifactFocusRequest = () => {
  const set = useSetRecoilState(artifactFocusRequestState);
  return useCallback(
    (threadId: string, topic: string) => set({ threadId, topic }),
    [set]
  );
};

/** One artifact's node, for its feed card. `undefined` until a frame names it. */
const useArtifactNode = (aid: string): IArtifactNode | undefined =>
  useRecoilValue(artifactNodeState(aid));

export { useArtifacts, useArtifactNode, useArtifactFocusRequest };
