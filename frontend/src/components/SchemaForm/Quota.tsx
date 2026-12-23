import { cn } from '@/lib/utils';

import { useTranslation } from '@/components/i18n/Translator';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';

import { asText } from './Cards';

/**
 * One element of an `x-widget: "quota"` list, as the application sent it.
 *
 * Fixed keys rather than resolved fields: a quota is a read-out the
 * application recomputes on every load (the list is `readOnly`), and which
 * rows there are and what they are called changes with the plan -- «Быстрые
 * поиски (Free)», «в тарифах», «не входит» -- which a field per row could not
 * say. Anything not of the expected type is treated as absent.
 */
interface QuotaRow {
  label?: unknown;
  left?: unknown;
  total?: unknown;
  text?: unknown;
  note?: unknown;
  badge?: unknown;
}

const asCount = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null;

/**
 * A row draws a bar only when it has both numbers and a positive total: the
 * bar is what is left of the total, and a row with nothing to count -- «скоро»,
 * a price in credits, «не входит» -- shows its `text` instead, muted.
 * Nothing left is the one state the eye must catch, so the count and the note
 * under it turn to the warning tone.
 */
const QuotaLine = ({ row }: { row: QuotaRow }) => {
  const { t } = useTranslation();
  const left = asCount(row.left);
  const total = asCount(row.total);
  const bar = left !== null && total !== null && total > 0;
  const empty = bar && left <= 0;
  // A quota is information, not an action: its bar is the text colour, and
  // amber only once a fifth or less is left (panda's affordance rules --
  // colour for the one main action and for warnings).
  const low = bar && left <= total * 0.2;
  const badge = asText(row.badge);
  const note = asText(row.note);

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3 text-sm">
        {/* Not flex: a label that wraps keeps the chip after its last word
            instead of centring it beside two lines. A div, because `Badge`
            is one. */}
        <div className={cn('min-w-0', !bar && 'text-muted-foreground')}>
          {asText(row.label)}
          {badge ? (
            <Badge
              variant="outline"
              className="ml-1.5 px-1.5 py-0 align-middle font-normal"
            >
              {badge}
            </Badge>
          ) : null}
        </div>
        <span
          className={cn(
            'shrink-0 text-right tabular-nums',
            bar ? 'font-medium' : 'text-muted-foreground',
            empty && 'text-warning'
          )}
        >
          {bar ? t('account.quota.of', { left, total }) : asText(row.text)}
        </span>
      </div>
      {bar ? (
        <Progress
          className="h-1 bg-muted"
          indicatorClassName={low ? 'bg-warning' : 'bg-foreground/70'}
          value={Math.min(100, Math.max(0, (left / total) * 100))}
        />
      ) : null}
      {note ? (
        <p
          className={cn(
            'text-xs text-muted-foreground',
            empty && 'text-warning'
          )}
        >
          {note}
        </p>
      ) : null}
    </div>
  );
};

interface Props {
  /** The field's title, drawn as a caption over the bars; empty draws none. */
  title: string;
  value: unknown;
}

/** `x-widget: "quota"` on a `readOnly` `list[Struct]`: one bar per element. */
export default function Quota({ title, value }: Props) {
  const rows = Array.isArray(value) ? (value as QuotaRow[]) : [];
  if (rows.length === 0) return null;
  return (
    <div className="flex flex-col gap-3">
      {title ? <p className="text-xs text-muted-foreground">{title}</p> : null}
      {rows.map((row, index) => (
        <QuotaLine key={index} row={row ?? {}} />
      ))}
    </div>
  );
}
