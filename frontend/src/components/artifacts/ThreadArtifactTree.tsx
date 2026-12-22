import { cn } from '@/lib/utils';
import { ChevronDown, ChevronRight, Link2 } from 'lucide-react';
import { type ReactElement, useEffect, useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { useSetRecoilState } from 'recoil';

import {
  ARTIFACTS_META_KEY,
  type IArtifactTreeNode,
  type IArtifactTreeTopic,
  type IArtifactsState,
  buildArtifactTree,
  parseArtifactsMeta,
  threadHistoryState,
  useArtifactFocusRequest,
  useArtifacts
} from '@chainlit/react-client';

import { useSidebar } from '@/components/ui/sidebar';

import { useIsMobile } from '@/hooks/use-mobile';

import { nodeLabel } from './ArtifactRegistry';
import LimitCounters from './LimitCounters';

/**
 * A thread's topics and artifacts, under its row in the chat history.
 *
 * Where the tree comes from is the one decision here. The thread the session
 * is in reads the live atom: its record in the history list went stale with
 * the first change after the list was fetched. Every other thread reads the
 * record the list already carries in its metadata -- the engine's key, cut
 * down to the tree by the server -- through the same converter the frame
 * goes through, so a node looks the same in both. No request of its own: the
 * other threads' trees change only in their own sessions.
 *
 * Three levels and no more: chat → topic → artifacts. A topic's artifacts
 * are one flat list in creation-tree order; a node made from another (the
 * shortlist A1.1 from the search A1) stands on the same level as its source
 * with a grey «из A1» -- the lineage is read, not indented. Flat is also
 * what lets a phone show the same tree as a computer: nothing walks right
 * with every step, so «A1.2 Проверка продавца» reads whole at 380 px.
 *
 * Folding belongs to the chat row, not to the tree: the row in `ThreadList`
 * carries the chevron (`ThreadTreeToggle`), and opening it shows the topics
 * at once -- there is no «2 темы» fold between the chat and its topics. The
 * thread you are in opens expanded, with the searches counter on one line
 * at the bottom; the others start folded.
 *
 * A tap in the current thread chooses (a topic) or opens (an artifact), the
 * same as in the registry, and on a phone closes the history sheet so the
 * chip's flash is seen. In another thread a tap is a way into that thread,
 * on the node tapped: it leaves a focus request and navigates, and the
 * session that opens there applies it to its first frame
 * (`artifactFocusRequestState`) -- or drops it, when the node is no longer
 * there, and the thread opens where it was. The sheet closes on a phone
 * here too: the tap has left this list.
 *
 * Draws nothing for a thread without topics, so a history of ordinary chats
 * is the list it always was.
 */

export interface ThreadArtifactTreeViewProps {
  threadId: string;
  state: IArtifactsState;
  tree: IArtifactTreeTopic[];
  /** The thread the session is in: counters, choices in place. */
  current: boolean;
  /** Folded by the chevron on the chat row. */
  expanded: boolean;
  onTopic: (topic: string) => void;
  onArtifact: (aid: string) => void;
}

/** A topic's artifacts flattened, each with the node it was made from. */
const flatten = (
  items: IArtifactTreeNode[],
  from?: string
): { item: IArtifactTreeNode; from?: string }[] =>
  items.flatMap((item) => [
    { item, from },
    ...flatten(item.children, item.node.id)
  ]);

export function ThreadArtifactTreeView({
  threadId,
  state,
  tree,
  current,
  expanded,
  onTopic,
  onArtifact
}: ThreadArtifactTreeViewProps) {
  const { t } = useTranslation();

  if (!tree.length || !expanded) return null;

  const active = current ? state.active : null;

  const node = (item: IArtifactTreeNode, from?: string): ReactElement => {
    const on = !!active && active.aid === item.node.id;
    return (
      <button
        key={item.node.id}
        type="button"
        data-tree-artifact={item.node.id}
        data-active={on || undefined}
        onClick={() => onArtifact(item.node.id)}
        title={item.node.summary || undefined}
        className={cn(
          'ml-2.5 flex min-w-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-left text-[11px] text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground',
          on && 'bg-primary/10 text-primary ring-1 ring-inset ring-primary/40'
        )}
      >
        <span className="min-w-0 flex-1 truncate">
          <span
            className={cn(
              'mr-1 font-mono text-[10px] font-bold',
              on ? 'text-primary' : 'text-sidebar-foreground'
            )}
          >
            {item.node.id}
          </span>
          {nodeLabel(item.node)}
          {item.node.badge ? ` · ${item.node.badge}` : ''}
        </span>
        {from ? (
          <span
            data-tree-from={from}
            className="shrink-0 text-[10px] text-muted-foreground/80"
          >
            {t('artifacts.tree.from', {
              parent: from,
              defaultValue: 'from {{parent}}'
            })}
          </span>
        ) : null}
      </button>
    );
  };

  return (
    <div
      data-thread-tree={threadId}
      data-current={current || undefined}
      className="ml-3 flex min-w-0 flex-col gap-0.5 border-l border-sidebar-border pl-1.5"
    >
      {tree.map(({ topic, roots }) => {
        const on = !!active && active.topic === topic.id && !active.aid;
        return (
          <div
            key={topic.id}
            data-tree-topic-group={topic.id}
            className="flex min-w-0 flex-col gap-0.5"
          >
            <button
              type="button"
              data-tree-topic={topic.id}
              data-active={on || undefined}
              onClick={() => onTopic(topic.id)}
              className={cn(
                'flex min-w-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-left text-[11px] font-semibold text-sidebar-foreground hover:bg-sidebar-accent',
                on &&
                  'bg-primary/10 text-primary ring-1 ring-inset ring-primary/40'
              )}
            >
              <span className="min-w-0 flex-1 truncate">
                <span className="mr-1 font-mono text-[10px] font-bold">
                  {topic.id}
                </span>
                · {topic.title}
              </span>
              {topic.related.length ? (
                <span
                  className="flex shrink-0 items-center gap-0.5 font-mono text-[9px] font-normal text-muted-foreground"
                  title={t('artifacts.registry.related', {
                    topics: topic.related.join(', '),
                    defaultValue: 'related to {{topics}}'
                  })}
                >
                  <Link2 className="size-2.5" />
                  {topic.related.join(',')}
                </span>
              ) : null}
            </button>
            {flatten(roots).map(({ item, from }) => node(item, from))}
          </div>
        );
      })}
      {current && state.limits ? (
        <LimitCounters
          limits={state.limits}
          topics={false}
          className="px-1.5 pt-0.5 text-[11px]"
        />
      ) : null}
    </div>
  );
}

type HistoryThread = { id: string; metadata?: Record<string, unknown> };

/** A thread's record, read the way the frame is read. */
const useStoredTree = (thread: HistoryThread) => {
  const record = thread.metadata?.[ARTIFACTS_META_KEY];
  return useMemo(() => {
    const state = parseArtifactsMeta(record);
    return { state, tree: buildArtifactTree(state) };
  }, [record]);
};

/** Close the history sheet on a phone, so the chip's flash is seen. */
const useDone = () => {
  const isMobile = useIsMobile();
  const { setOpenMobile } = useSidebar();
  return () => {
    if (isMobile) setOpenMobile(false);
  };
};

/**
 * Any thread but the session's: its record, and a tap is a way into it.
 *
 * No subscription to the live tree: with one per row, every frame -- each
 * tick of a running card's progress -- would redraw the whole history. The
 * request is a setter only, for the same reason.
 *
 * The request before the navigation: the navigation is what clears this
 * session and opens the next, and the next one's first frame must find the
 * request already waiting.
 */
function StoredThreadArtifactTree({
  thread,
  expanded
}: {
  thread: HistoryThread;
  expanded: boolean;
}) {
  const navigate = useNavigate();
  const focus = useArtifactFocusRequest();
  const done = useDone();
  const { state, tree } = useStoredTree(thread);
  const go = (topic: string, aid?: string) => {
    focus(thread.id, topic, aid);
    navigate(`/thread/${thread.id}`);
    done();
  };
  const topicOf = (aid: string) =>
    state.artifacts.find((node) => node.id === aid)?.topic;
  return (
    <ThreadArtifactTreeView
      threadId={thread.id}
      state={state}
      tree={tree}
      current={false}
      expanded={expanded}
      onTopic={(topic) => go(topic)}
      onArtifact={(aid) => {
        // Drawn from this record, so the node is in it; the topic travels
        // with the request so a node that moved since is not opened blind.
        const topic = topicOf(aid);
        if (topic) go(topic, aid);
      }}
    />
  );
}

/**
 * The session's thread: the live tree, and a tap chooses or opens in place.
 *
 * Until the session's first frame the record stands in, rather than an
 * empty row that fills a moment later. When the session leaves the thread
 * the last live tree is written into the thread's record in the list: the
 * list was fetched when the thread was new, before any of its topics
 * existed, and is not fetched again on a switch -- without this the row
 * just left would show no tree at all.
 */
function LiveThreadArtifactTree({
  thread,
  expanded
}: {
  thread: HistoryThread;
  expanded: boolean;
}) {
  const live = useArtifacts();
  const done = useDone();
  const stored = useStoredTree(thread);
  const setThreadHistory = useSetRecoilState(threadHistoryState);
  const last = useRef<IArtifactsState | null>(null);

  const useLive = live.state.topics.length > 0;

  useEffect(() => {
    // Only a tree worth keeping: `clear()` empties the atom on the way out,
    // and that empty state is the next thread's, not this one's.
    if (live.state.topics.length) last.current = live.state;
  }, [live.state]);

  useEffect(
    () => () => {
      const kept = last.current;
      if (!kept) return;
      const { rev: _rev, ...record } = kept;
      setThreadHistory((prev) =>
        prev?.threads
          ? {
              ...prev,
              threads: prev.threads.map((item) =>
                item.id === thread.id
                  ? {
                      ...item,
                      metadata: {
                        ...item.metadata,
                        [ARTIFACTS_META_KEY]: record
                      }
                    }
                  : item
              )
            }
          : prev
      );
    },
    [thread.id, setThreadHistory]
  );

  return (
    <ThreadArtifactTreeView
      threadId={thread.id}
      state={useLive ? live.state : stored.state}
      tree={useLive ? live.tree : stored.tree}
      current
      expanded={expanded}
      onTopic={(topic) => {
        live.select(topic);
        done();
      }}
      onArtifact={(aid) => {
        live.open(aid);
        done();
      }}
    />
  );
}

/**
 * The tree under one row of the history list. `current` is "the session is
 * in this thread" -- `useChatMessages().threadId` -- because that is whose
 * tree the atom holds. Two components rather than one with a branch, so only
 * the current row subscribes to the live tree. `expanded` is the chat row's
 * chevron, which `ThreadList` owns.
 */
export default function ThreadArtifactTree({
  thread,
  current,
  expanded = current
}: {
  thread: HistoryThread;
  current: boolean;
  expanded?: boolean;
}) {
  return current ? (
    <LiveThreadArtifactTree thread={thread} expanded={expanded} />
  ) : (
    <StoredThreadArtifactTree thread={thread} expanded={expanded} />
  );
}

interface ToggleProps {
  expanded: boolean;
  onToggle: () => void;
}

/** The chevron itself; drawn only for a thread that has a tree to fold. */
function Chevron({ expanded, onToggle }: ToggleProps) {
  const { t } = useTranslation();
  return (
    <span
      role="button"
      tabIndex={0}
      data-tree-toggle=""
      aria-expanded={expanded}
      aria-label={t(
        expanded ? 'artifacts.tree.collapse' : 'artifacts.tree.expand',
        { defaultValue: expanded ? 'Collapse' : 'Expand' }
      )}
      // Inside the row's link: the chevron folds, it must not also navigate.
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onToggle();
      }}
      onKeyDown={(e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        e.stopPropagation();
        onToggle();
      }}
      className="-ml-1 flex size-4 shrink-0 items-center justify-center rounded text-muted-foreground hover:text-foreground"
    >
      {expanded ? (
        <ChevronDown className="size-3.5" />
      ) : (
        <ChevronRight className="size-3.5" />
      )}
    </span>
  );
}

function StoredToggle({
  thread,
  ...props
}: ToggleProps & { thread: HistoryThread }) {
  const { tree } = useStoredTree(thread);
  return tree.length ? <Chevron {...props} /> : null;
}

function LiveToggle({
  thread,
  ...props
}: ToggleProps & { thread: HistoryThread }) {
  const live = useArtifacts();
  const stored = useStoredTree(thread);
  return live.tree.length || stored.tree.length ? <Chevron {...props} /> : null;
}

/**
 * The chevron on a chat row of the history: folds the row's tree. Split the
 * same way as the tree, so only the current row subscribes to the live atom.
 */
export function ThreadTreeToggle({
  thread,
  current,
  ...props
}: ToggleProps & { thread: HistoryThread; current: boolean }) {
  return current ? (
    <LiveToggle thread={thread} {...props} />
  ) : (
    <StoredToggle thread={thread} {...props} />
  );
}
