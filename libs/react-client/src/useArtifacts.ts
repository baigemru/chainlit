import { useCallback, useMemo } from 'react';
import { useRecoilCallback, useRecoilValue } from 'recoil';
import { elementSidebarState, sessionIdState } from 'src/state';

import {
  EMPTY_ARTIFACTS,
  IArtifactAddress,
  IArtifactNode,
  IArtifactTopic,
  IArtifactsPulse,
  IArtifactsState,
  artifactNodeState,
  artifactsPulseState,
  artifactsState,
  sameAddress
} from './artifactsState';
import { useChatTransport } from './context';
import { useElementSidebar } from './useElementSidebar';

/**
 * The three things a person does to the thread's address, and the tree the
 * chip, the registry and the history list draw.
 *
 * A thin client, like the panel's: the operation is applied here at once and
 * `artifacts.user` tells the server which `rev` it was done against. The
 * server answers a matching `rev` with silence and anything else with a full
 * `artifacts.state`, which overwrites the guess.
 *
 * The panel half of a choice is done here too, through the panel's own
 * dispatcher, and not by the server: its answer to `artifacts.user` never
 * carries `sidebar.state`, and a server frame that raised the panel would be
 * dropped on a phone anyway -- so "open A2" from the registry sheet would
 * open nothing there. `select` switches the tab without raising the panel,
 * `open` raises it. A slot the panel does not hold is left to the
 * application's `on_artifact_select` hook, which refills it.
 */

export type ArtifactsOperation =
  | { op: 'select'; topic: string; aid?: string }
  | { op: 'clear' }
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
  let active: IArtifactAddress | null;
  switch (operation.op) {
    case 'clear':
      active = null;
      break;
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
 * Fold one change of the tree into the chip's flash counter.
 *
 * The flash says "what you are writing about just changed", so it follows
 * `active` and nothing else: a card filling in, a new artifact in the same
 * topic, a frame restating the same address after a reconnect -- quiet. Who
 * changed it does not matter: the agent's switch and the person's own tap
 * both flash (owner's decision 20.12, as the brief says "человеком или
 * агентом").
 *
 * The first frame of a session is a baseline: the handshake restates the
 * address the server holds, and flashing for it would flash on every page
 * load. `pulse` survives the session change so the next flash gets a key the
 * chip has not used yet.
 *
 * Returns `pulse` itself when nothing changed.
 */
export const noteArtifactsPulse = (
  pulse: IArtifactsPulse,
  previous: IArtifactsState,
  next: IArtifactsState,
  session: string | undefined
): IArtifactsPulse => {
  if (pulse.session !== session) return { session, pulse: pulse.pulse };
  if (sameAddress(previous.active, next.active)) return pulse;
  return { session, pulse: pulse.pulse + 1 };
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
  const { dispatch: dispatchSidebar } = useElementSidebar();

  const tree = useMemo(() => buildArtifactTree(state), [state]);

  /**
   * Apply here, tell the server, and return the slot to bring forward.
   *
   * `rev` is read out of the snapshot, not off this render: a tap can land
   * in the same tick as a frame, and a stale quote would earn a redraw that
   * was not needed.
   */
  const apply = useRecoilCallback(
    ({ set, snapshot }) =>
      (operation: ArtifactsOperation): string | undefined => {
        const previous =
          snapshot.getLoadable(artifactsState).valueMaybe() ?? EMPTY_ARTIFACTS;
        const session = snapshot.getLoadable(sessionIdState).valueMaybe();
        switch (operation.op) {
          case 'clear':
            transport.send({
              t: 'artifacts.user',
              op: 'clear',
              rev: previous.rev
            });
            break;
          case 'select':
            transport.send({
              t: 'artifacts.user',
              op: 'select',
              topic: operation.topic,
              aid: operation.aid,
              rev: previous.rev
            });
            break;
          case 'open':
            transport.send({
              t: 'artifacts.user',
              op: 'open',
              topic: previous.artifacts.find((n) => n.id === operation.aid)
                ?.topic,
              aid: operation.aid,
              rev: previous.rev
            });
            break;
        }
        const next = applyArtifactsOp(previous, operation);
        set(artifactsState, next);
        set(artifactsPulseState, (pulse) =>
          noteArtifactsPulse(pulse, previous, next, session)
        );

        const aid = operation.op === 'clear' ? undefined : operation.aid;
        const slot = aid
          ? previous.artifacts.find((n) => n.id === aid)?.slot
          : undefined;
        const panel = snapshot.getLoadable(elementSidebarState).valueMaybe();
        return slot && panel?.slots.some((s) => s.id === slot)
          ? slot
          : undefined;
      },
    [transport]
  );

  // Stable, like the panel's `dispatch`: a component may well list them in
  // an effect's dependencies.
  const select = useCallback(
    (topic: string, aid?: string) => {
      const slot = apply({ op: 'select', topic, aid });
      // The tab only: on a phone the panel is a sheet over the feed, and a
      // choice made in the chip must not bury the conversation it was for.
      if (slot) dispatchSidebar({ op: 'activate', slot });
    },
    [apply, dispatchSidebar]
  );

  const open = useCallback(
    (aid: string) => {
      const slot = apply({ op: 'open', aid });
      if (slot) {
        dispatchSidebar({ op: 'activate', slot });
        dispatchSidebar({ op: 'show' });
      }
    },
    [apply, dispatchSidebar]
  );

  const clear = useCallback(() => {
    apply({ op: 'clear' });
  }, [apply]);

  return {
    state,
    /** What the chip shows, and what the next message is sent about. */
    address: state.active,
    tree,
    select,
    clear,
    open
  };
};

/** The chip's flash key. Use it as `key={pulse}` on the flashing layer. */
const useArtifactsPulse = (): { pulse: number } => ({
  pulse: useRecoilValue(artifactsPulseState).pulse
});

/** One artifact's node, for its feed card. `undefined` until a frame names it. */
const useArtifactNode = (aid: string): IArtifactNode | undefined =>
  useRecoilValue(artifactNodeState(aid));

export { useArtifacts, useArtifactsPulse, useArtifactNode };
