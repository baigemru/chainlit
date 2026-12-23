import { cn } from '@/lib/utils';
import { useTranslation } from 'react-i18next';

import {
  type IAction,
  type IArtifactThumb,
  useArtifactNode,
  useArtifacts
} from '@chainlit/react-client';

import { Loader } from '@/components/Loader';
import { ActionButton } from '@/components/chat/Messages/Message/Buttons/Actions/ActionButton';
import { Progress } from '@/components/ui/progress';

import { useIsMobile } from '@/hooks/use-mobile';

/**
 * An artifact's card in the feed.
 *
 * The feed step only marks the place (`step.artifact`); what the card says
 * lives in the artifact's node, which every `artifacts.state` frame replaces
 * whole. So the card reads the node by `aid` and re-renders in place: a
 * search that goes from "searching" to "20 cards" is the same DOM node, not a
 * second message. The step's `output` is drawn only where there is no node
 * at all -- a shared thread, or the moment before the first frame -- because
 * there it is the only thing that can be said.
 *
 * "Open" is not one of the three actions: a tap on the title or on a
 * thumbnail opens the artifact, so all three buttons stay the application's.
 */

const STATUS_CLASS = {
  running: 'bg-muted text-muted-foreground',
  ready: 'bg-success/10 text-success',
  partial: 'bg-warning/10 text-warning',
  failed: 'bg-destructive/10 text-destructive'
} as const;

const STATUS_DEFAULT = {
  running: 'In progress',
  ready: 'Ready',
  partial: 'Partial',
  failed: 'Failed'
} as const;

type Status = keyof typeof STATUS_CLASS;

interface Props {
  aid: string;
  /** The feed step's id: the `forId` of the card's buttons. */
  stepId: string;
  /** The step's text, said instead of the card when there is no node. */
  output: string;
}

/**
 * The card's buttons arrive inside the node, not as `action.add` frames, so
 * the application may not have said which message they belong to; the card's
 * own step is the honest answer for `POST /project/action`.
 */
const withStep = (action: IAction, stepId: string): IAction =>
  action.forId ? action : { ...action, forId: stepId };

export default function ArtifactCard({ aid, stepId, output }: Props) {
  const { t } = useTranslation();
  const node = useArtifactNode(aid);
  const { open, state } = useArtifacts();
  const isMobile = useIsMobile();

  if (!node) {
    return (
      <div
        data-artifact-card={aid}
        data-artifact-fallback=""
        className="text-sm whitespace-pre-wrap"
      >
        {output}
      </div>
    );
  }

  const card = node.card;
  const status: Status = node.status;
  const running = status === 'running';
  const facts = card?.facts ?? [];
  const thumbs = card?.thumbs ?? [];
  const more = card?.more ?? 0;
  const actions = (card?.actions ?? []).map((a) => withStep(a, stepId));
  // «A1 · Поиск по фото · T1»: what it is and where it lives, before the
  // title says which one.
  const typeLine = [node.id, card?.kindLabel, node.topic]
    .filter(Boolean)
    .join(' · ');
  // The line keeps the mockup's short «T1»; the topic's name is one hover
  // (or a screen reader) away, so the id is never a riddle.
  const topicTitle = state.topics.find(
    (topic) => topic.id === node.topic
  )?.title;
  const openLabel = t('components.artifacts.card.open', {
    title: node.title,
    defaultValue: 'Open {{title}}'
  });

  return (
    <div
      data-artifact-card={aid}
      data-status={status}
      className={cn(
        'flex w-full flex-col rounded-lg border bg-card',
        status === 'failed' && 'border-destructive/50',
        // The phone's card is the decision screen (the panel is rarely
        // opened there), the computer's a compact line under the dialogue.
        isMobile ? 'gap-2 p-3' : 'max-w-xl gap-1.5 px-3 py-2'
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span
          data-artifact-type-line=""
          title={topicTitle ? `${node.topic} · ${topicTitle}` : undefined}
          className="min-w-0 truncate text-xs text-muted-foreground"
        >
          {typeLine}
        </span>
        <span
          data-artifact-status={status}
          className={cn(
            'ml-auto inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium',
            STATUS_CLASS[status]
          )}
        >
          {running ? <Loader className="size-3" /> : null}
          {t(`components.artifacts.card.status.${status}`, {
            defaultValue: STATUS_DEFAULT[status]
          })}
        </span>
      </div>

      <button
        type="button"
        data-artifact-open="title"
        onClick={() => open(aid)}
        aria-label={openLabel}
        className="min-w-0 truncate text-left text-sm font-semibold hover:underline"
      >
        {node.title}
      </button>

      {running && card && (card.progressText || card.progress != null) ? (
        <div className="flex flex-col gap-1">
          {card.progressText ? (
            <span className="truncate text-xs text-muted-foreground">
              {card.progressText}
            </span>
          ) : null}
          <Progress
            data-artifact-progress=""
            aria-label={t('components.artifacts.card.progress', {
              defaultValue: 'Progress'
            })}
            value={card.progress != null ? card.progress * 100 : undefined}
            className={cn('h-1', card.progress == null && 'animate-pulse')}
          />
        </div>
      ) : null}

      {/* The facts are the card's short summary: with them the summary
          would say the same twice. It stays the node's line elsewhere. */}
      {node.summary && !facts.length ? (
        <p
          className={cn(
            'text-sm text-muted-foreground',
            isMobile ? 'line-clamp-1' : 'line-clamp-2'
          )}
        >
          {node.summary}
        </p>
      ) : null}

      {facts.length ? (
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {facts.map((fact, i) => (
            <span
              key={i}
              data-artifact-fact=""
              // A fact, not a button: plain text, no pill (a pill reads as
              // something to press).
              className="text-xs"
            >
              <span className="text-muted-foreground">{fact.label}</span>{' '}
              <span className="font-medium">{fact.value}</span>
            </span>
          ))}
        </div>
      ) : null}

      {thumbs.length || more > 0 ? (
        <ArtifactCardThumbs
          thumbs={thumbs}
          more={more}
          big={isMobile}
          openLabel={openLabel}
          onOpen={() => open(aid)}
        />
      ) : null}

      {actions.length ? (
        <div
          data-artifact-actions={isMobile ? 'column' : 'row'}
          className={cn(
            'flex gap-1.5',
            // A thumb on a 380px screen: one full-width button per line.
            isMobile ? 'w-full flex-col' : 'flex-row flex-wrap'
          )}
        >
          {actions.map((action) => (
            <ActionButton key={action.id} action={action} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

interface ThumbsProps {
  thumbs: IArtifactThumb[];
  more: number;
  big: boolean;
  openLabel: string;
  onOpen: () => void;
}

/**
 * The best few results with their prices, and "+N" for the rest: a sideways
 * strip, so four photos never push the buttons off a phone's screen.
 */
function ArtifactCardThumbs({
  thumbs,
  more,
  big,
  openLabel,
  onOpen
}: ThumbsProps) {
  const box = big ? 'size-16' : 'size-12';
  return (
    <div
      data-artifact-thumbs=""
      className="flex gap-1.5 overflow-x-auto overscroll-x-contain"
    >
      {thumbs.map((thumb, i) => (
        <button
          key={i}
          type="button"
          data-artifact-thumb=""
          onClick={onOpen}
          aria-label={thumb.label || openLabel}
          title={thumb.label || undefined}
          className={cn(
            'relative shrink-0 overflow-hidden rounded-md bg-muted',
            box
          )}
        >
          <img
            src={thumb.url}
            alt=""
            loading="lazy"
            className="size-full object-cover"
          />
          {thumb.price ? (
            <span className="absolute inset-x-0 bottom-0 truncate bg-background/80 px-1 text-[11px] font-medium tabular-nums">
              {thumb.price}
            </span>
          ) : null}
        </button>
      ))}
      {more > 0 ? (
        <button
          type="button"
          data-artifact-more=""
          onClick={onOpen}
          aria-label={openLabel}
          className={cn(
            'flex shrink-0 items-center justify-center rounded-md border text-xs font-medium text-muted-foreground',
            box
          )}
        >
          +{more}
        </button>
      ) : null}
    </div>
  );
}
