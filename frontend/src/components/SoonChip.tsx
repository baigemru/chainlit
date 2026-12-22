import { cn } from '@/lib/utils';

import { Translator } from '@/components/i18n';

/** The "soon" chip of a section, a button or a row that is announced, not served. */
export default function SoonChip({ className }: { className?: string }) {
  return (
    <span
      data-soon-chip=""
      className={cn(
        'shrink-0 rounded-full border border-border px-2 text-[11px] font-medium leading-[18px] text-muted-foreground',
        className
      )}
    >
      <Translator path="account.soon" />
    </span>
  );
}
