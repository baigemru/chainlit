import { cn } from '@/lib/utils';

import { useConfig } from '@chainlit/react-client';

/**
 * The app's name as its mark, in the theme's heading face. `wordmark_accent`
 * is the tail of the name drawn in the brand colour ("Панда" + "Поиск").
 * The theme may colour the two parts with `--wordmark-head` /
 * `--wordmark-tail` (corporate colours); otherwise text and `--brand`.
 */
export default function Wordmark({
  id,
  className
}: {
  id: string;
  className?: string;
}) {
  const { config } = useConfig();
  const name = config?.ui?.name ?? '';
  const accent = config?.ui?.wordmark_accent;
  const split =
    accent && name.endsWith(accent) ? name.length - accent.length : -1;
  return (
    <span
      id={id}
      className={cn(
        'truncate font-heading text-[17px] font-bold tracking-tight',
        className
      )}
    >
      {split >= 0 ? (
        <>
          <span
            style={{ color: 'hsl(var(--wordmark-head, var(--foreground)))' }}
          >
            {name.slice(0, split)}
          </span>
          <span
            style={{
              color: 'hsl(var(--wordmark-tail, var(--brand, var(--primary))))'
            }}
          >
            {accent}
          </span>
        </>
      ) : (
        name
      )}
    </span>
  );
}
