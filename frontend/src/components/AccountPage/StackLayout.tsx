import { cn } from '@/lib/utils';
import { SlidersHorizontal } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';

import { useConfig } from '@chainlit/react-client';

import { SchemaSave, SchemaSection } from '@/components/SchemaForm';
import {
  type ResolvedTab,
  hasEditable,
  resolveForm
} from '@/components/SchemaForm/resolve';
import SoonChip from '@/components/SoonChip';

import { useAccountLayer } from '@/hooks/useAccountLayer';

import { type AccountPageGroup, firstOpen, menuPages } from './pages';
import { CardHeading, PageTitle, cardClass } from './parts';

/** How far under the top of the scroller a card's top counts as "on screen". */
export const SPY_LINE = 96;
/** A click's scroll is over once the scroller has been still this long. */
const SETTLE_MS = 150;

const cardOf = (name: string) =>
  document.getElementById(`account-section-${name}`);

/**
 * Bring a card to the top of the page's own scroller, and only that one.
 * `scrollIntoView` would scroll every ancestor too -- under the account
 * layer that pushes the layer's bar and the app's header off the screen.
 */
const scrollToCard = (name: string) => {
  const card = cardOf(name);
  const scroller = card?.closest<HTMLElement>('#account-page');
  if (!card || !scroller) return;
  const margin = parseFloat(getComputedStyle(card).scrollMarginTop) || 0;
  scroller.scrollTo({
    top:
      scroller.scrollTop +
      card.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top -
      margin,
    behavior: 'smooth'
  });
};

/**
 * The section the reader is on: the last card whose top has passed the line
 * under the top of the scroller, the last one once the scroller is at its
 * end (a short last card never reaches the line).
 */
export const spySection = (scroller: HTMLElement, names: string[]) => {
  const cards = names
    .map((name) => [name, cardOf(name)] as const)
    .filter((pair): pair is readonly [string, HTMLElement] => !!pair[1]);
  if (!cards.length) return undefined;
  if (
    scroller.scrollTop > 0 &&
    scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2
  )
    return cards[cards.length - 1][0];
  const line = scroller.getBoundingClientRect().top + SPY_LINE;
  let on = cards[0][0];
  for (const [name, card] of cards) {
    if (card.getBoundingClientRect().top <= line) on = name;
  }
  return on;
};

/**
 * `x-layout: stack` -- every section of the group a card on one page, the
 * sections listed on the left as anchors, the other settings pages under them.
 */
export default function StackLayout({
  page,
  section
}: {
  page: AccountPageGroup;
  section: ResolvedTab;
}) {
  const { open, link } = useAccountLayer();
  const { config } = useConfig();
  const schema = config?.ui?.account?.schema;
  const others = useMemo(
    () =>
      schema
        ? menuPages(resolveForm(schema)).filter((p) => p.group !== page.group)
        : [],
    [schema, page.group]
  );

  const navRef = useRef<HTMLElement>(null);
  // The highlighted section follows the scroll; the address does not -- it
  // moves only on a click, so reading the page does not rewrite history.
  const [active, setActive] = useState(section.name);
  // While a click's own scroll runs, the spy stays out of it: the cards it
  // flies past are not where the reader is going.
  const locked = useRef<ReturnType<typeof setTimeout> | null>(null);

  const unlockLater = () => {
    if (locked.current) clearTimeout(locked.current);
    locked.current = setTimeout(() => {
      locked.current = null;
    }, SETTLE_MS);
  };

  // The address names a section: bring its card into view on arrival.
  useEffect(() => {
    setActive(section.name);
    if (section.name === page.sections[0]?.name) return;
    unlockLater();
    scrollToCard(section.name);
  }, [section.name, page.sections]);

  const names = useMemo(
    () => page.sections.filter((tab) => !tab.soon).map((tab) => tab.name),
    [page.sections]
  );

  useEffect(() => {
    const scroller = navRef.current?.closest<HTMLElement>('#account-page');
    if (!scroller) return;
    let frame = 0;
    const onScroll = () => {
      if (locked.current) {
        unlockLater();
        return;
      }
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const on = spySection(scroller, names);
        if (on) setActive(on);
      });
    };
    scroller.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      scroller.removeEventListener('scroll', onScroll);
      cancelAnimationFrame(frame);
      if (locked.current) clearTimeout(locked.current);
    };
  }, [names]);

  // On a phone the list is a strip of chips that scrolls sideways: keep the
  // highlighted one in it. `scrollTo` on the strip alone -- `scrollIntoView`
  // would move the page as well.
  useEffect(() => {
    const nav = navRef.current;
    if (!nav || nav.scrollWidth <= nav.clientWidth) return;
    const chip = [...nav.querySelectorAll<HTMLElement>('[data-section]')].find(
      (el) => el.dataset.section === active
    );
    if (!chip) return;
    const navBox = nav.getBoundingClientRect();
    const chipBox = chip.getBoundingClientRect();
    const left =
      nav.scrollLeft +
      (chipBox.left - navBox.left) -
      (navBox.width - chipBox.width) / 2;
    nav.scrollTo({ left: Math.max(0, left), behavior: 'smooth' });
  }, [active]);

  const go = (name: string) => {
    setActive(name);
    // Locked until the scroll it starts settles; a click on a card already
    // in place starts none, hence the first timer.
    unlockLater();
    const scroller = navRef.current?.closest<HTMLElement>('#account-page');
    if (name === page.sections[0]?.name && scroller)
      scroller.scrollTo({ top: 0, behavior: 'smooth' });
    else scrollToCard(name);
    open(name);
  };

  return (
    <>
      <PageTitle title={page.group} />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-[200px_minmax(0,1fr)]">
        <nav
          ref={navRef}
          aria-label={page.group}
          className="sticky top-0 z-10 flex gap-1 overflow-x-auto max-md:-mx-4 max-md:bg-background max-md:px-4 max-md:py-2 md:flex-col md:self-start"
        >
          {page.sections.map((tab) => (
            <button
              key={tab.name}
              type="button"
              data-section={tab.name}
              disabled={tab.soon}
              onClick={() => go(tab.name)}
              aria-current={tab.name === active ? 'location' : undefined}
              className={cn(
                'flex shrink-0 items-center gap-2 rounded-[10px] px-3 py-2.5 text-left text-sm max-md:rounded-full max-md:border',
                tab.name === active
                  ? 'bg-accent font-semibold'
                  : 'hover:bg-accent/60',
                tab.soon && 'text-muted-foreground'
              )}
            >
              {tab.title}
              {tab.soon ? <SoonChip /> : null}
            </button>
          ))}
          {others.length ? (
            <div className="mt-3 flex flex-col gap-1 border-t pt-3 max-md:hidden">
              {others.map((other) => (
                <Link
                  key={other.group}
                  {...link(firstOpen(other))}
                  className="flex items-center gap-2 rounded-[10px] px-3 py-2 text-sm text-brand hover:bg-accent/60"
                >
                  <SlidersHorizontal className="size-4" />
                  {other.group}
                </Link>
              ))}
            </div>
          ) : null}
        </nav>
        <div className="flex min-w-0 flex-col gap-4">
          {page.sections
            .filter((tab) => !tab.soon)
            .map((tab) => (
              <StackCard key={tab.name} section={tab} />
            ))}
        </div>
      </div>
    </>
  );
}

function StackCard({ section }: { section: ResolvedTab }) {
  return (
    <section
      id={`account-section-${section.name}`}
      className={cn(cardClass, 'scroll-mt-20 md:scroll-mt-6')}
    >
      <CardHeading section={section} />
      <SchemaSection name={section.name} />
      {hasEditable(section.fields) ? <SchemaSave /> : null}
    </section>
  );
}
