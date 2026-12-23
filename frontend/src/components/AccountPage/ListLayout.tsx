import { cn } from '@/lib/utils';

import Icon from '@/components/Icon';
import { SchemaSave, SchemaSection } from '@/components/SchemaForm';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';
import { hasEditable } from '@/components/SchemaForm/resolve';
import SoonChip from '@/components/SoonChip';
import { Translator } from '@/components/i18n';

import { useAccountLayer } from '@/hooks/useAccountLayer';

import type { AccountPageGroup } from './pages';
import { PageTitle, SectionActions } from './parts';

/**
 * `x-layout: list` -- the sections listed on the left with what each holds
 * (the section's description), one of them open on the right. Its nested
 * Structs are the cards; Save and the section's buttons close the page.
 */
export default function ListLayout({
  page,
  section
}: {
  page: AccountPageGroup;
  section: ResolvedTab;
}) {
  const { open } = useAccountLayer();
  return (
    <>
      <PageTitle
        title={page.group}
        subtitle={
          <Translator
            path="account.page.open"
            options={{ title: section.title }}
          />
        }
      />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-[280px_minmax(0,1fr)]">
        <nav
          aria-label={page.group}
          className="flex gap-2 overflow-x-auto max-md:-mx-4 max-md:px-4 md:flex-col md:self-start"
        >
          {page.sections.map((tab) => {
            const active = tab.name === section.name;
            return (
              <button
                key={tab.name}
                type="button"
                disabled={tab.soon}
                onClick={() => open(tab.name)}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'flex shrink-0 gap-3 rounded-[12px] border p-3 text-left max-md:items-center max-md:rounded-full max-md:px-3 max-md:py-2',
                  // A menu row: no outline, the chosen one is a fill, not the
                  // accent colour (panda's affordance rules).
                  'border-transparent',
                  active ? 'bg-accent' : 'hover:bg-accent/60',
                  tab.soon && 'cursor-default text-muted-foreground'
                )}
              >
                <Icon
                  name={tab.icon || 'settings-2'}
                  className={cn(
                    'mt-0.5 size-4 shrink-0 text-muted-foreground',
                    active && 'text-foreground'
                  )}
                />
                <span className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="flex items-center justify-between gap-2 text-sm font-semibold">
                    {tab.title}
                    {tab.soon ? <SoonChip /> : null}
                  </span>
                  {tab.description ? (
                    <span className="text-[13px] leading-snug text-muted-foreground max-md:hidden">
                      {tab.description}
                    </span>
                  ) : null}
                </span>
              </button>
            );
          })}
        </nav>
        <div className="flex min-w-0 flex-col gap-4">
          <SchemaSection name={section.name} />
          <div className="flex flex-wrap items-center gap-2">
            {hasEditable(section.fields) ? (
              <SchemaSave variant="default" />
            ) : null}
            <SectionActions section={section} />
          </div>
        </div>
      </div>
    </>
  );
}
