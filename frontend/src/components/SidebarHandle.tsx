import { cn } from '@/lib/utils';
import { ChevronLeft } from 'lucide-react';
// The raw hook, for the reason spelled out in OpenParentThreadButton.tsx: the
// local Translator wrapper answers '...' for a key it has not loaded yet,
// which would defeat the defaultValue below.
import { useTranslation } from 'react-i18next';

import { useElementSidebar, useSidebarNews } from '@chainlit/react-client';

/**
 * The way back to a hidden element panel: a tab stuck to the right edge of
 * the feed.
 *
 * It replaces the chevron that sat in the composer. That one was always
 * there and never said anything, so a result that landed in a hidden panel
 * -- every result on a phone, where frames that raise the panel are kept
 * off the screen -- arrived without a trace. The handle is half-transparent
 * at rest, so it does not pull the eye from the conversation, and flashes
 * three times when something lands behind it (`useSidebarNews`); after the
 * flashes it stays lit, with a dot, until the panel is opened.
 *
 * Shown whenever the panel is hidden, empty or not: an empty panel is a
 * legal state, and a control that comes and goes teaches nobody it exists.
 * Mounted by the live chat only -- a shared or read-only transcript has no
 * session of its own, and a `show` from there would open the live session's
 * panel over someone else's conversation. Where it sits is the caller's
 * (`className`): on a phone it rides on top of the composer, so a grown
 * textarea pushes it up instead of sliding under it.
 *
 * `key={pulse}` on the flashing layer is what restarts the flashes on the
 * next change: a CSS animation that has run its three iterations does not
 * run again because a class is still there.
 */
export default function SidebarHandle({ className }: { className?: string }) {
  const { state, dispatch } = useElementSidebar();
  const news = useSidebarNews();
  const { t } = useTranslation();

  const open = () => {
    dispatch({ op: 'show' });
    // The button unmounts under the keyboard's focus. Hand it to the panel
    // that took its place -- the tab on screen, or the arrow that hides it
    // again -- once that has rendered. A phone's sheet takes focus itself.
    // `preventScroll`: the panel is still translated off the right edge when
    // this runs, and a plain `focus()` scrolls the panel group to it -- the
    // whole layout jumped a panel's width to the left and slid back with the
    // transition.
    requestAnimationFrame(() => {
      document
        .querySelector<HTMLElement>(
          '#side-view-tabs [role="tab"][data-state="active"], #side-view-title button'
        )
        ?.focus({ preventScroll: true });
    });
  };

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
      {state.visible ? null : (
        <button
          id="sidebar-handle"
          type="button"
          data-hot={news.hot || undefined}
          onClick={open}
          aria-expanded={false}
          aria-label={t('chat.input.actions.openSidePanel', {
            defaultValue: 'Open the side panel'
          })}
          className={cn(
            'absolute right-0 z-20 flex items-center justify-center overflow-hidden',
            'h-16 w-7 max-md:h-14 max-md:w-[22px]',
            'rounded-l-[10px] border border-r-0 bg-card text-foreground shadow-sm',
            'transition-opacity duration-150 hover:opacity-100 focus-visible:opacity-100',
            'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary',
            news.hot
              ? 'border-primary/45 opacity-100'
              : 'border-border opacity-45',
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
          <ChevronLeft className="relative size-[18px] max-md:size-[14px]" />
          {news.hot ? (
            <span
              aria-hidden
              data-handle-dot
              className="absolute left-1/2 top-[7px] size-1.5 -translate-x-1/2 rounded-full bg-primary"
            />
          ) : null}
        </button>
      )}
      {/* Said once per change, in words, for whoever cannot see the flash.
          Mounted whether or not the button is, so the region exists before
          the text to announce lands in it; the trailing space alternates with
          `pulse` so a second change to the same tab is a new text, which a
          screen reader would otherwise keep quiet about. */}
      <span className="sr-only" aria-live="polite">
        {news.hot ? announcement + (news.pulse % 2 ? '\u00a0' : '') : ''}
      </span>
    </>
  );
}
