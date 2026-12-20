import { cn } from '@/lib/utils';
import { ChevronRight } from 'lucide-react';
import type { ReactElement } from 'react';
import { useTranslation } from 'react-i18next';

import type {
  IArtifactAddress,
  IArtifactNode,
  IArtifactStatus,
  IArtifactTreeNode,
  IArtifactTreeTopic,
  IArtifactsState
} from '@chainlit/react-client';

import LimitCounters from './LimitCounters';

/**
 * «Всё в этом чате»: every topic of the thread, every artifact under it.
 *
 * One component for every place the registry is drawn -- the sheet the chip
 * opens today, the pinned panel tab later -- so it draws and does not
 * decide: what a tap means (choose, open, close the sheet) is the caller's.
 * Purely presentational for the same reason; the tree comes in already
 * built (`buildArtifactTree`), because the history list builds the same one
 * from another thread's metadata and two builders would disagree about a
 * stray node.
 *
 * A row is two buttons, not one with a button inside: the row chooses (the
 * chip moves, nothing opens), the arrow opens the artifact in the panel. On a
 * phone the panel is a full-screen sheet, and a choice that raised it would
 * bury the conversation the choice was made for.
 */

export interface ArtifactRegistryProps {
  state: IArtifactsState;
  tree: IArtifactTreeTopic[];
  onSelect: (topic: string, aid?: string) => void;
  onOpen: (aid: string) => void;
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
        status === 'running' && 'border-primary/40 text-primary',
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

const isActive = (
  active: IArtifactAddress | null,
  topic: string,
  aid?: string
) => !!active && active.topic === topic && (active.aid ?? '') === (aid ?? '');

// Indentation by depth under the topic. Spelled out rather than computed:
// Tailwind only ships the classes it can find in the source.
const INDENT = ['ml-3', 'ml-6', 'ml-9', 'ml-12'];

export default function ArtifactRegistry({
  state,
  tree,
  onSelect,
  onOpen,
  className
}: ArtifactRegistryProps) {
  const { t } = useTranslation();

  const row = (item: IArtifactTreeNode, depth: number): ReactElement[] => {
    const { node } = item;
    const on = isActive(state.active, node.topic, node.id);
    // The summary is the line that says what the artifact found; a card
    // that names the kind already took the title's place above it.
    const second =
      node.summary || (node.card?.kindLabel ? node.title : undefined);
    return [
      <div
        key={node.id}
        data-artifact-row={node.id}
        data-active={on || undefined}
        className={cn(
          'flex min-w-0 items-center gap-1 rounded-lg border bg-card',
          INDENT[Math.min(depth, INDENT.length - 1)],
          on ? 'border-primary/45 bg-primary/5' : 'border-border'
        )}
      >
        <button
          type="button"
          data-artifact-select={node.id}
          aria-current={on || undefined}
          onClick={() => onSelect(node.topic, node.id)}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-l-lg px-2 py-1.5 text-left hover:bg-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
        >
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
              <span className="truncate text-[11px] text-muted-foreground">
                {second}
              </span>
            ) : null}
          </span>
          <StatusBadge status={node.status} />
        </button>
        <button
          type="button"
          data-artifact-open={node.id}
          onClick={() => onOpen(node.id)}
          aria-label={t('artifacts.registry.open', {
            id: node.id,
            defaultValue: 'Open {{id}}'
          })}
          className="flex h-full shrink-0 items-center self-stretch rounded-r-lg px-2 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
        >
          <ChevronRight className="size-4" />
        </button>
      </div>,
      ...item.children.flatMap((child) => row(child, depth + 1))
    ];
  };

  return (
    <div
      data-artifact-registry
      className={cn('flex min-w-0 flex-col gap-1.5', className)}
    >
      {state.limits ? <LimitCounters limits={state.limits} /> : null}
      {tree.map(({ topic, roots }) => {
        const on = isActive(state.active, topic.id);
        return (
          <section
            key={topic.id}
            data-topic-row={topic.id}
            className="flex min-w-0 flex-col gap-1 border-t pt-1.5 first-of-type:border-t-0 first-of-type:pt-0"
          >
            <button
              type="button"
              data-topic-select={topic.id}
              data-active={on || undefined}
              aria-current={on || undefined}
              onClick={() => onSelect(topic.id)}
              className={cn(
                'flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-left text-sm font-semibold hover:bg-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary',
                on && 'bg-primary/5 text-primary'
              )}
            >
              <span className="shrink-0 rounded bg-primary/10 px-1 font-mono text-[10.5px] text-primary">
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
            </button>
            {roots.flatMap((root) => row(root, 0))}
          </section>
        );
      })}
    </div>
  );
}
