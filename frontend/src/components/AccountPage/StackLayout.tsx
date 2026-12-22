import { cn } from '@/lib/utils';
import { SlidersHorizontal } from 'lucide-react';
import { useEffect, useMemo } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useConfig } from '@chainlit/react-client';

import { SchemaSave, SchemaSection } from '@/components/SchemaForm';
import {
  type ResolvedTab,
  hasEditable,
  resolveForm
} from '@/components/SchemaForm/resolve';
import SoonChip from '@/components/SoonChip';

import {
  type AccountPageGroup,
  firstOpen,
  menuPages,
  sectionHref
} from './pages';
import { CardHeading, PageTitle, cardClass } from './parts';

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
  const navigate = useNavigate();
  const { config } = useConfig();
  const schema = config?.ui?.account?.schema;
  const others = useMemo(
    () =>
      schema
        ? menuPages(resolveForm(schema)).filter((p) => p.group !== page.group)
        : [],
    [schema, page.group]
  );

  // The address names a section: bring its card into view, on arrival and
  // when the left list is clicked.
  useEffect(() => {
    if (section.name === page.sections[0]?.name) return;
    document
      .getElementById(`account-section-${section.name}`)
      ?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }, [section.name, page.sections]);

  const go = (name: string) => navigate(sectionHref(name), { replace: true });

  return (
    <>
      <PageTitle title={page.group} />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-[200px_minmax(0,1fr)]">
        <nav
          aria-label={page.group}
          className="flex gap-1 overflow-x-auto max-md:-mx-4 max-md:px-4 md:sticky md:top-0 md:flex-col md:self-start"
        >
          {page.sections.map((tab) => (
            <button
              key={tab.name}
              type="button"
              disabled={tab.soon}
              onClick={() => go(tab.name)}
              aria-current={tab.name === section.name ? 'location' : undefined}
              className={cn(
                'flex shrink-0 items-center gap-2 rounded-[10px] px-3 py-2.5 text-left text-sm max-md:rounded-full max-md:border',
                tab.name === section.name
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
                  to={sectionHref(firstOpen(other))}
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
      className={cn(cardClass, 'scroll-mt-6')}
    >
      <CardHeading section={section} />
      <SchemaSection name={section.name} />
      {hasEditable(section.fields) ? <SchemaSave /> : null}
    </section>
  );
}
