import { atom, selector, selectorFamily } from 'recoil';

import type { ArtifactsState as ArtifactsFrame } from './protocol';
import { elementSidebarState } from './state';
import type { IAction, IElementSidebarState } from './types';
import { toAction } from './utils/wire';

/**
 * The thread's topics and artifacts: the projection of `artifacts.state`.
 *
 * The server owns the tree, the active address and the counters; this is
 * what it last said, written whole from each frame. Three places draw it --
 * the registry, a topic's tab and the history tree -- and the feed's
 * artifact cards read their node out of it by id, so an update to a card is
 * a new frame and nothing else: no element rows, no `element.*` frames.
 *
 * The client's view, not the wire's: every field the server omits at its
 * default is filled in here, once, so a reader never writes `?? []`; `null`
 * on an optional id becomes an absent key, like everywhere else in
 * `utils/wire`. `active` and `limits` stay `null` because "nothing chosen"
 * and "the application set no limits" are states the UI draws.
 *
 * Its own file rather than `state.ts`, like `composerState.ts`.
 */

export type IArtifactStatus = 'running' | 'ready' | 'partial' | 'failed';

/** What a message is about: a topic, and optionally one artifact in it. */
export interface IArtifactAddress {
  topic: string;
  aid?: string;
}

export interface IArtifactTopic {
  id: string;
  title: string;
  /** Topics this one was started from ("чехлы к этому телефону"). */
  related: string[];
}

export interface IArtifactFact {
  label: string;
  value: string;
}

export interface IArtifactThumb {
  url: string;
  price: string;
  label: string;
}

/** The feed card of an artifact. The node around it says id, title, status. */
export interface IArtifactCard {
  /** The human name of the node's `kind`: «Поиск по фото». */
  kindLabel: string;
  /** 0…1 while running; absent means no bar. */
  progress?: number;
  progressText: string;
  facts: IArtifactFact[];
  thumbs: IArtifactThumb[];
  /** The «+N» after the thumbnails. */
  more: number;
  actions: IAction[];
}

export interface IArtifactNode {
  id: string;
  topic: string;
  /** The application's own word for it (`search_photo`, `shortlist`). */
  kind: string;
  title: string;
  parent?: string;
  status: IArtifactStatus;
  summary: string;
  /** The panel slot that shows it, when one does. */
  slot?: string;
  badge?: string;
  /** When it was made, ISO 8601 UTC. */
  created?: string;
  card?: IArtifactCard;
  /** The feed step that draws `card`. */
  cardStep?: string;
}

export interface IArtifactCount {
  used: number;
  /** Absent: no ceiling on this one. */
  max?: number;
}

export interface IArtifactLimits {
  topics: IArtifactCount;
  searches: IArtifactCount;
  artifacts: IArtifactCount;
}

export interface IArtifactsState {
  topics: IArtifactTopic[];
  /** In creation order; the tree is built from `parent`. */
  artifacts: IArtifactNode[];
  active: IArtifactAddress | null;
  /** `null`: the application set no limits, so there is no counter to draw. */
  limits: IArtifactLimits | null;
  rev: number;
}

/** What the atom holds before a server has said anything, and after `clear`. */
export const EMPTY_ARTIFACTS: IArtifactsState = {
  topics: [],
  artifacts: [],
  active: null,
  limits: null,
  rev: 0
};

export const artifactsState = atom<IArtifactsState>({
  key: 'ArtifactsState',
  default: EMPTY_ARTIFACTS
});

/**
 * Whose `artifacts.state` frames the atom holds: the session id of the last
 * frame applied. A frame from any other session is that session's first --
 * the one a pending focus request waits for (`resolveArtifactFocus`).
 */
export const artifactsSessionState = atom<string | undefined>({
  key: 'ArtifactsSession',
  default: undefined
});

/**
 * "Open thread X on this topic": a tap on a topic in another thread's tree.
 *
 * The tap happens in one session and is answered in the next: the history
 * row navigates, the address sync clears this session and opens one for X,
 * and only that session's first `artifacts.state` says whether the node is
 * there at all. So the request waits in an atom of its own, which `clear()`
 * deliberately does not reset -- it is the one thing meant to cross the
 * switch. The frame handler consumes it (`resolveArtifactFocus`): on the
 * first frame of the session in X it is applied or, when the topic is gone,
 * dropped without a word; on the first frame of a session in any other
 * thread -- a resume the server refused, a second tap elsewhere -- dropped,
 * so a stale request cannot fire the next time X is opened by hand.
 */
export interface IArtifactFocusRequest {
  threadId: string;
  topic: string;
}

export const artifactFocusRequestState = atom<IArtifactFocusRequest | null>({
  key: 'ArtifactFocusRequest',
  default: null
});

/**
 * One node by id, for the feed card.
 *
 * One subscription per card instead of each card searching the whole
 * state. Every frame rebuilds every node, so every card still redraws on
 * every frame; at twenty nodes that is not worth keeping identities for.
 */
export const artifactNodeState = selectorFamily<
  IArtifactNode | undefined,
  string
>({
  key: 'ArtifactNode',
  get:
    (aid) =>
    ({ get }) =>
      get(artifactsState).artifacts.find((node) => node.id === aid)
});

/** One topic, for the title of its tab. `undefined` until a frame names it. */
export const artifactTopicState = selectorFamily<
  IArtifactTopic | undefined,
  string
>({
  key: 'ArtifactTopic',
  get:
    (topic) =>
    ({ get }) =>
      get(artifactsState).topics.find((item) => item.id === topic)
});

/**
 * A topic's tab: `__topic:T1`, the engine's, drawn from the artifact tree.
 * Named the same on both sides (`ws/sidebar.TOPIC_SLOT_PREFIX`).
 */
export const TOPIC_SLOT_PREFIX = '__topic:';

export const topicSlot = (topic: string): string =>
  `${TOPIC_SLOT_PREFIX}${topic}`;

/** The topic whose tab the panel holds, if it holds one. */
export const topicOfPanel = (state: IElementSidebarState): string | null => {
  const slot = state.slots.find((s) => s.id.startsWith(TOPIC_SLOT_PREFIX));
  return slot ? slot.id.slice(TOPIC_SLOT_PREFIX.length) : null;
};

/**
 * The title of the topic whose tab the panel holds -- what the composer's
 * placeholder asks about (owner's decision 23.12). A string, so a frame that
 * restates the same tree does not redraw the composer. `null` with no topic
 * tab: closed by the person, or a session that has none.
 */
export const panelTopicTitleState = selector<string | null>({
  key: 'PanelTopicTitle',
  get: ({ get }) => {
    const topic = topicOfPanel(get(elementSidebarState));
    if (topic === null) return null;
    return (
      get(artifactsState).topics.find((t) => t.id === topic)?.title ?? null
    );
  }
});

/** Where thread metadata keeps the tree: the engine's key, not the app's. */
export const ARTIFACTS_META_KEY = '__artifacts';

// ---- conversion ------------------------------------------------------------
//
// One converter for the frame and for the record in thread metadata: the
// record *is* the frame less `rev` (`artifacts_meta` on the server), and the
// history list reads other threads' records with it. Defensive, because a
// record may have been written by an older engine and a bad one must cost a
// tree, not the history list: an entry that is not the shape is dropped,
// a record that is not an object is the empty state.

type Loose = Record<string, unknown>;

const isObject = (value: unknown): value is Loose =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const str = (value: unknown, fallback = ''): string =>
  typeof value === 'string' ? value : fallback;

const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** `{key: value}` when the value is a string, `{}` otherwise. */
const maybe = (key: string, value: unknown): Record<string, string> =>
  typeof value === 'string' ? { [key]: value } : {};

const STATUSES: readonly IArtifactStatus[] = [
  'running',
  'ready',
  'partial',
  'failed'
];

const toAddress = (value: unknown): IArtifactAddress | null =>
  isObject(value) && typeof value.topic === 'string'
    ? { topic: value.topic, ...maybe('aid', value.aid) }
    : null;

const toTopic = (value: unknown): IArtifactTopic | undefined =>
  isObject(value) &&
  typeof value.id === 'string' &&
  typeof value.title === 'string'
    ? {
        id: value.id,
        title: value.title,
        related: list(value.related).filter(
          (id): id is string => typeof id === 'string'
        )
      }
    : undefined;

const toCard = (value: unknown): IArtifactCard | undefined => {
  if (!isObject(value)) return undefined;
  const progress =
    typeof value.progress === 'number' ? { progress: value.progress } : {};
  return {
    kindLabel: str(value.kindLabel),
    ...progress,
    progressText: str(value.progressText),
    facts: list(value.facts)
      .filter(isObject)
      .map((fact) => ({ label: str(fact.label), value: str(fact.value) })),
    thumbs: list(value.thumbs)
      .filter((thumb): thumb is Loose => isObject(thumb) && !!thumb.url)
      .map((thumb) => ({
        url: str(thumb.url),
        price: str(thumb.price),
        label: str(thumb.label)
      })),
    more: typeof value.more === 'number' ? value.more : 0,
    actions: list(value.actions)
      .filter(
        (action): action is Loose =>
          isObject(action) && typeof action.name === 'string'
      )
      .map((action) =>
        toAction(action as unknown as Parameters<typeof toAction>[0])
      )
  };
};

const toNode = (value: unknown): IArtifactNode | undefined => {
  if (
    !isObject(value) ||
    typeof value.id !== 'string' ||
    typeof value.topic !== 'string' ||
    typeof value.kind !== 'string' ||
    typeof value.title !== 'string'
  ) {
    return undefined;
  }
  const card = toCard(value.card);
  return {
    id: value.id,
    topic: value.topic,
    kind: value.kind,
    title: value.title,
    ...maybe('parent', value.parent),
    status: STATUSES.includes(value.status as IArtifactStatus)
      ? (value.status as IArtifactStatus)
      : 'running',
    summary: str(value.summary),
    ...maybe('slot', value.slot),
    ...maybe('badge', value.badge),
    ...(card ? { card } : {}),
    ...maybe('cardStep', value.cardStep)
  };
};

const toCount = (value: unknown): IArtifactCount => {
  const count = isObject(value) ? value : {};
  return {
    used: typeof count.used === 'number' ? count.used : 0,
    ...(typeof count.max === 'number' ? { max: count.max } : {})
  };
};

const toLimits = (value: unknown): IArtifactLimits | null =>
  isObject(value)
    ? {
        topics: toCount(value.topics),
        searches: toCount(value.searches),
        artifacts: toCount(value.artifacts)
      }
    : null;

const defined = <T>(item: T | undefined): item is T => item !== undefined;

/**
 * The tree a thread's metadata remembers, as the atom would hold it.
 *
 * Pass the value under `ARTIFACTS_META_KEY`, not the whole metadata:
 * `parseArtifactsMeta(thread.metadata?.[ARTIFACTS_META_KEY])`. Anything that
 * is not a record -- absent, `null`, garbage -- is the empty state. `rev` is
 * always 0: it counts one session's mutations and is not stored.
 */
export const parseArtifactsMeta = (meta: unknown): IArtifactsState => {
  if (!isObject(meta)) return EMPTY_ARTIFACTS;
  return {
    topics: list(meta.topics).map(toTopic).filter(defined),
    artifacts: list(meta.artifacts).map(toNode).filter(defined),
    active: toAddress(meta.active),
    limits: toLimits(meta.limits),
    rev: 0
  };
};

/** A frame as the atom stores it: the same conversion, plus its `rev`. */
export const artifactsFromFrame = (
  frame: Omit<ArtifactsFrame, 't'>
): IArtifactsState => ({
  ...parseArtifactsMeta(frame),
  rev: typeof frame.rev === 'number' ? frame.rev : 0
});

/** Two addresses name the same thing. `null` equals only `null`. */
export const sameAddress = (
  a: IArtifactAddress | null | undefined,
  b: IArtifactAddress | null | undefined
): boolean =>
  !a || !b ? !a === !b : a.topic === b.topic && (a.aid ?? '') === (b.aid ?? '');
