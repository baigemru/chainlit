import { cn } from '@/lib/utils';
// The raw hook, as in SidebarHandle.tsx: the local Translator wrapper answers
// '...' for a key it has not loaded yet, which would defeat the defaultValue.
import { useTranslation } from 'react-i18next';

import type { IArtifactCount, IArtifactLimits } from '@chainlit/react-client';

/** A ceiling the application set, and that the thread has reached. */
export const isAtLimit = (count: IArtifactCount | undefined): boolean =>
  count?.max !== undefined && count.used >= count.max;

/**
 * «Поисков 2 из 6 · тем 2 из 3» -- the counters the registry heads with and
 * the history tree ends with.
 *
 * The numbers are the server's: it counts roots as searches and topics as
 * topics, once, in the model. Nothing here recounts the tree, so the limit
 * bar, the registry and the history cannot disagree about what a search is.
 * A count the application gave no ceiling is said without "из"; a thread
 * whose application set no limits at all has no counters, and the caller
 * draws nothing.
 *
 * `used > max` is legal -- the limits are configuration and may have been
 * lowered after the thread was started -- and is drawn as full, not as an
 * error.
 */
export default function LimitCounters({
  limits,
  topics = true,
  className
}: {
  limits: IArtifactLimits;
  /** The history tree says only searches: the topics are right above it. */
  topics?: boolean;
  className?: string;
}) {
  const { t } = useTranslation();

  const say = (
    count: IArtifactCount,
    key: 'searches' | 'topics',
    fallback: [string, string]
  ) =>
    count.max === undefined
      ? t(`artifacts.registry.${key}Unlimited`, {
          used: count.used,
          defaultValue: fallback[1]
        })
      : t(`artifacts.registry.${key}`, {
          used: count.used,
          max: count.max,
          defaultValue: fallback[0]
        });

  const parts = [
    {
      key: 'searches',
      full: isAtLimit(limits.searches),
      text: say(limits.searches, 'searches', [
        'Searches {{used}} of {{max}}',
        'Searches {{used}}'
      ])
    },
    ...(topics
      ? [
          {
            key: 'topics',
            full: isAtLimit(limits.topics),
            text: say(limits.topics, 'topics', [
              'topics {{used}} of {{max}}',
              'topics {{used}}'
            ])
          }
        ]
      : [])
  ];

  return (
    <p
      data-artifact-counters
      className={cn('text-xs text-muted-foreground tabular-nums', className)}
    >
      {parts.map((part, index) => (
        <span key={part.key}>
          {index > 0 ? ' · ' : null}
          <span
            data-full={part.full || undefined}
            className={cn(part.full && 'font-medium text-destructive')}
          >
            {part.text}
          </span>
        </span>
      ))}
    </p>
  );
}
