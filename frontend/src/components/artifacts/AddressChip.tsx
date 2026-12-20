import { cn } from '@/lib/utils';
import { X } from 'lucide-react';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type IArtifactsState,
  useArtifacts,
  useArtifactsPulse
} from '@chainlit/react-client';

import RegistrySheet from './RegistrySheet';

/**
 * «→ T2 · Чехлы · A2»: what the next message is about.
 *
 * The one indicator of the active topic (owner's decision 20.12): there is no
 * pill in the header to agree with it. It stays over the composer, so on a
 * phone it rides above the keyboard with the field it addresses. The label
 * opens the registry, the cross sends the next messages to nothing in
 * particular -- after it the chip goes quiet, «Всё в этом чате · N», with no
 * cross, still opening the registry to choose again.
 *
 * Two sibling buttons, not one inside the other: a button in a button is
 * invalid markup, and a cross that also opened the sheet would answer "not
 * about this" with a list of what it could be about.
 *
 * It flashes when the address changes, whoever changed it -- the agent's
 * switch and the person's own tap alike (decision 20.12, p. 3). The counter
 * is the client's (`useArtifactsPulse`): the wire has no "flash" field, so a
 * frame replayed after a reload cannot flash. The pulse the chip was mounted
 * with is a baseline too: a chat that remounts (a route change, a resume)
 * must not replay a flash it already showed. The baseline only ever comes
 * down to meet the counter -- were the counter ever reset under a mounted
 * chip, a baseline left above it would swallow the next flash or fire one
 * for nothing. `key={pulse}` on the layer is what restarts the animation,
 * as on the side panel's handle.
 *
 * The container does not clip: the flash's ring sits outside the chip's
 * edge, and an `overflow-hidden` would cut it to a tint nobody notices --
 * the label's own `truncate` is what keeps a long title on one line.
 *
 * Draws nothing while the thread has no topics: the chip is about a tree,
 * and every application that never calls `cl.Artifacts` must keep its
 * composer exactly as it was.
 */

/** The chip's text for an address, or `null` when it points at nothing known. */
export const chipLabel = (state: IArtifactsState): string | null => {
  const active = state.active;
  if (!active) return null;
  const topic = state.topics.find((item) => item.id === active.topic);
  if (!topic) return null;
  return `→ ${topic.id} · ${topic.title}${active.aid ? ` · ${active.aid}` : ''}`;
};

export default function AddressChip({ className }: { className?: string }) {
  const { state, clear } = useArtifacts();
  const { pulse } = useArtifactsPulse();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const baseline = useRef(pulse);
  if (pulse < baseline.current) baseline.current = pulse;

  if (!state.topics.length) return null;

  const label = chipLabel(state);
  const flashing = pulse > baseline.current;
  const all = t('artifacts.chip.all', {
    count: state.artifacts.length,
    defaultValue: 'Everything in this chat · {{count}}'
  });

  return (
    <div className={cn('flex min-w-0', className)}>
      <div
        id="address-chip"
        data-address={label ? 'set' : 'none'}
        className={cn(
          'relative inline-flex h-7 min-w-0 max-w-full items-center rounded-full border text-xs',
          label
            ? 'border-primary/40 bg-primary/10 font-medium text-primary'
            : 'border-border bg-transparent text-muted-foreground'
        )}
      >
        {flashing ? (
          <span
            key={pulse}
            aria-hidden
            data-chip-flash={pulse}
            className="pointer-events-none absolute inset-0 rounded-full animate-chip-flash motion-reduce:animate-none"
          />
        ) : null}
        <RegistrySheet
          open={open}
          onOpenChange={setOpen}
          trigger={
            <button
              type="button"
              data-chip-open
              aria-haspopup="dialog"
              title={t('artifacts.chip.open', {
                defaultValue: 'Everything in this chat: topics and results'
              })}
              className={cn(
                'relative min-w-0 truncate py-1 pl-3 text-left focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-primary',
                label ? 'pr-1' : 'pr-3'
              )}
            >
              {label ?? all}
            </button>
          }
        />
        {label ? (
          <button
            type="button"
            data-chip-clear
            onClick={clear}
            aria-label={t('artifacts.chip.clear', {
              defaultValue: 'Not about any topic'
            })}
            className="relative flex h-full shrink-0 items-center pl-1 pr-2 opacity-70 hover:opacity-100 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-primary"
          >
            <X className="size-3.5" />
          </button>
        ) : null}
      </div>
      {/* Said once per change, in words, for whoever cannot see the flash;
          the trailing space alternates with `pulse` so the same address
          chosen twice is still a new text to a screen reader. */}
      <span className="sr-only" aria-live="polite">
        {flashing
          ? (label
              ? t('artifacts.chip.changed', {
                  label,
                  defaultValue: 'Messages now go to {{label}}'
                })
              : t('artifacts.chip.cleared', {
                  defaultValue: 'Messages are not about any topic'
                })) + (pulse % 2 ? '\u00a0' : '')
          : ''}
      </span>
    </div>
  );
}
