import { cn } from '@/lib/utils';
import { ChevronLeft, ChevronRight } from 'lucide-react';
// The raw hook, for the reason spelled out in OpenParentThreadButton.tsx: the
// local Translator wrapper answers '...' for a key it has not loaded yet,
// which would defeat the defaultValue below.
import { useTranslation } from 'react-i18next';

import { useElementSidebar, useSidebarNews } from '@chainlit/react-client';

import { useIsMobile } from '@/hooks/use-mobile';

/**
 * The handle of the element panel: a tab stuck to the right edge of the
 * feed, which is the panel's own edge while it is open. It opens the panel
 * and puts it away again, contents intact.
 *
 * Half-transparent at rest, so it does not pull the eye from the
 * conversation. It flashes three times when something lands behind it
 * (`useSidebarNews`); after the flashes it stays lit, with a dot, until the
 * panel is opened.
 *
 * Shown empty panel or not: an empty panel is a legal state, and a control
 * that comes and goes teaches nobody it exists. On a phone it only opens:
 * the panel is a sheet over the feed, with a "×" of its own.
 *
 * `closeOnly` is for a page that is not the live chat -- a shared or
 * read-only transcript, an element on its own page: a `show` from there
 * would open the live session's panel over something else, but a panel that
 * is up still needs a way to be put away.
 *
 * Where it sits is the caller's (`className`): on a phone it rides on top of
 * the composer, so a grown textarea pushes it up instead of sliding under it.
 *
 * `key={pulse}` on the flashing layer is what restarts the flashes on the
 * next change: a CSS animation that has run its three iterations does not
 * run again because a class is still there.
 */
export default function SidebarHandle({
  className,
  closeOnly = false
}: {
  className?: string;
  closeOnly?: boolean;
}) {
  const { state, dispatch } = useElementSidebar();
  const news = useSidebarNews();
  const { t } = useTranslation();

  const isMobile = useIsMobile();
  const drawn = state.visible ? !isMobile : !closeOnly;
  const Chevron = state.visible ? ChevronRight : ChevronLeft;
  const label = state.visible
    ? t('chat.input.actions.closeSidePanel', {
        defaultValue: 'Close the side panel'
      })
    : t('chat.input.actions.openSidePanel', {
        defaultValue: 'Open the side panel'
      });

  const announcement = news.title
    ? t('chat.input.actions.sidePanelUpdated', {
        title: news.title,
        defaultValue: 'Something new in the side panel: {{title}}'
      })
    : t('chat.input.actions.sidePanelUpdatedUntitled', {
        defaultValue: 'Something new in the side panel'
      });

  return (
    <>
      {drawn ? (
        <button
          id="sidebar-handle"
          type="button"
          data-hot={news.hot || undefined}
          onClick={() => dispatch({ op: state.visible ? 'hide' : 'show' })}
          aria-expanded={state.visible}
          aria-label={label}
          title={label}
          className={cn(
            'absolute right-0 z-20 flex items-center justify-center overflow-hidden',
            'h-16 w-7 max-md:h-14 max-md:w-[22px]',
            'rounded-l-[10px] border border-r-0 bg-card text-foreground shadow-sm',
            'transition-opacity duration-150 hover:opacity-100 focus-visible:opacity-100',
            'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary',
            news.hot
              ? 'border-control opacity-100'
              : 'border-control opacity-45',
            className
          )}
        >
          {news.hot ? (
            <span
              key={news.pulse}
              aria-hidden
              data-handle-flash
              className="pointer-events-none absolute inset-0 animate-handle-flash motion-reduce:animate-none"
            />
          ) : null}
          <Chevron className="relative size-[18px] max-md:size-[14px]" />
          {news.hot ? (
            <span
              aria-hidden
              data-handle-dot
              className="absolute left-1/2 top-[7px] size-1.5 -translate-x-1/2 rounded-full bg-primary"
            />
          ) : null}
        </button>
      ) : null}
      {/* Said once per change, in words, for whoever cannot see the flash.
          Mounted whether or not the button is, so the region exists before
          the text to announce lands in it; the trailing space alternates with
          `pulse` so a second change to the same tab is a new text, which a
          screen reader would otherwise keep quiet about. */}
      <span className="sr-only" aria-live="polite">
        {news.hot && !closeOnly
          ? announcement + (news.pulse % 2 ? '\u00a0' : '')
          : ''}
      </span>
    </>
  );
}
