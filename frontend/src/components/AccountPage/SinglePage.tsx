import { SchemaSave, SchemaSection } from '@/components/SchemaForm';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';
import { hasEditable } from '@/components/SchemaForm/resolve';

import type { AccountPageGroup } from './pages';
import { PageTitle, SectionActions } from './parts';

/**
 * `x-layout: pages` -- the section is a page of its own (the left panel's
 * "Разделы"): its title, its buttons beside it, its fields under it.
 */
export default function SinglePage({
  section
}: {
  page: AccountPageGroup;
  section: ResolvedTab;
}) {
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageTitle title={section.title} subtitle={section.description} />
        <SectionActions section={section} />
      </div>
      <SchemaSection name={section.name} />
      {hasEditable(section.fields) ? <SchemaSave variant="default" /> : null}
    </>
  );
}
