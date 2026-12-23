import { cn } from '@/lib/utils';
import { ChevronRight } from 'lucide-react';
import type { ReactElement } from 'react';
import { useTranslation } from 'react-i18next';

import type {
  IArtifactNode,
  IArtifactStatus,
  IArtifactTreeNode,
  IArtifactTreeTopic,
  IArtifactsState
} from '@chainlit/react-client';

import LimitCounters from './LimitCounters';

/**
 * Topics and their artifacts, drawn from the tree: the pinned «Всё в этом
 * чате» tab, and -- read-only, one topic -- a topic's tab.
 *
 * Presentational: what a tap means is the caller's, and a place that passes
 * no handler gets text, not buttons (`docs/ui_affordance_rules`: what cannot
 * be pressed must not look pressable). The registry passes both: a topic's
 * heading opens the topic's tab, an artifact's row opens its result. The
 * topic tab passes neither -- it is information about what the topic holds,
 * with at most a link to a result tab already open (`resultLink`). The tree
 * comes in already built (`buildArtifactTree`), because the history list
 * builds the same one from another thread's metadata and two builders would
 * disagree about a stray node.
 */

export interface ArtifactRegistryProps {
  state: IArtifactsState;
  tree: IArtifactTreeTopic[];
  /** A tap on a topic's heading. Without it the heading is text. */
  onTopic?: (topic: string) => void;
  /** A tap on an artifact's row. Without it the row is text. */
  onOpen?: (aid: string) => void;
  /** «Open result» under a row, when the caller has one to bring forward. */
  resultLink?: (node: IArtifactNode) => (() => void) | undefined;
  /** The searches/topics counters on top. */
  counters?: boolean;
  className?: string;
}

export const STATUS_DEFAULTS: Record<IArtifactStatus, string> = {
  running: 'searching…',
  ready: 'ready',
  partial: 'partial',
  failed: 'failed'
};

/** The badge a status is drawn with, for the registry and the history tree. */
export function StatusBadge({ status }: { status: IArtifactStatus }) {
  const { t } = useTranslation();
  return (
    <span
      data-status={status}
      className={cn(
        'shrink-0 rounded-full border px-1.5 text-[10.5px] leading-4',
        status === 'ready' && 'border-success/40 text-success',
        status === 'running' && 'border-border text-foreground',
        status === 'partial' && 'border-warning/40 text-warning',
        status === 'failed' && 'border-destructive/50 text-destructive'
      )}
    >
      {t(`artifacts.status.${status}`, {
        defaultValue: STATUS_DEFAULTS[status]
      })}
    </span>
  );
}

/** «Поиск по фото» when the card names the kind, the node's title when not. */
export const nodeLabel = (node: IArtifactNode): string =>
  node.card?.kindLabel || node.title;

/** «23 дек., 14:05» -- when an artifact was made, in the reader's language. */
export const createdLabel = (created: string, locale: string): string => {
  const date = new Date(created);
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleString(locale, {
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit'
      });
};

// Indentation by depth under the topic. Spelled out rather than computed:
// Tailwind only ships the classes it can find in the source.
const INDENT = ['ml-3', 'ml-6', 'ml-9', 'ml-12'];

const FOCUS =
  'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary';

export default function ArtifactRegistry({
  state,
  tree,
  onTopic,
  onOpen,
  resultLink,
  counters = true,
  className
}: ArtifactRegistryProps) {
  const { t, i18n } = useTranslation();

  const row = (item: IArtifactTreeNode, depth: number): ReactElement[] => {
    const { node } = item;
    // The summary is the line that says what the artifact found; a card
    // that names the kind already took the title's place above it.
    const second =
      node.summary || (node.card?.kindLabel ? node.title : undefined);
    const created = node.created
      ? createdLabel(node.created, i18n.language)
      : '';
    const showResult = resultLink?.(node);
    const body = (
      <>
        <span className="shrink-0 rounded bg-muted px-1 font-mono text-[10.5px] font-semibold">
          {node.id}
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-xs font-medium">
            {nodeLabel(node)}
            {node.badge ? (
              <span className="font-normal text-muted-foreground">
                {' · '}
                {node.badge}
              </span>
            ) : null}
          </span>
          {second ? (
            <span
              data-artifact-summary
              className={cn(
                'text-[11px] text-muted-foreground',
                onOpen ? 'truncate' : 'whitespace-normal'
              )}
            >
              {second}
            </span>
          ) : null}
          {created || showResult ? (
            <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
              {created ? <span data-artifact-created>{created}</span> : null}
              {showResult ? (
                <button
                  type="button"
                  data-artifact-result={node.id}
                  onClick={showResult}
                  className={cn(
                    'text-primary underline-offset-2 hover:underline',
                    FOCUS
                  )}
                >
                  {t('artifacts.topic.openResult', {
                    defaultValue: 'Open result'
                  })}
                </button>
              ) : null}
            </span>
          ) : null}
        </span>
        <StatusBadge status={node.status} />
        {onOpen ? (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
        ) : null}
      </>
    );
    const frame = cn(
      'flex min-w-0 items-center gap-2 rounded-lg border border-border bg-card px-2 py-1.5 text-left',
      INDENT[Math.min(depth, INDENT.length - 1)]
    );
    return [
      onOpen ? (
        <button
          key={node.id}
          type="button"
          data-artifact-row={node.id}
          data-artifact-open={node.id}
          onClick={() => onOpen(node.id)}
          aria-label={t('artifacts.registry.open', {
            id: node.id,
            defaultValue: 'Open {{id}}'
          })}
          className={cn(frame, 'hover:bg-accent', FOCUS)}
        >
          {body}
        </button>
      ) : (
        <div key={node.id} data-artifact-row={node.id} className={frame}>
          {body}
        </div>
      ),
      ...item.children.flatMap((child) => row(child, depth + 1))
    ];
  };

  return (
    <div
      data-artifact-registry
      className={cn('flex min-w-0 flex-col gap-1.5', className)}
    >
      {counters && state.limits ? (
        <LimitCounters limits={state.limits} />
      ) : null}
      {tree.map(({ topic, roots }) => {
        const heading = (
          <>
            <span className="shrink-0 rounded bg-muted px-1 font-mono text-[10.5px] text-foreground">
              {topic.id}
            </span>
            <span className="truncate">{topic.title}</span>
            {topic.related.length ? (
              <span className="ml-auto shrink-0 text-[11px] font-normal text-muted-foreground">
                {t('artifacts.registry.related', {
                  topics: topic.related.join(', '),
                  defaultValue: 'related to {{topics}}'
                })}
              </span>
            ) : null}
          </>
        );
        const headingClass =
          'flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-left text-sm font-semibold';
        return (
          <section
            key={topic.id}
            data-topic-row={topic.id}
            className="flex min-w-0 flex-col gap-1 border-t pt-1.5 first-of-type:border-t-0 first-of-type:pt-0"
          >
            {onTopic ? (
              <button
                type="button"
                data-topic-select={topic.id}
                onClick={() => onTopic(topic.id)}
                className={cn(headingClass, 'hover:bg-accent', FOCUS)}
              >
                {heading}
              </button>
            ) : (
              <div data-topic-heading={topic.id} className={headingClass}>
                {heading}
              </div>
            )}
            {roots.flatMap((root) => row(root, 0))}
          </section>
        );
      })}
    </div>
  );
}
