import { cn } from '@/lib/utils';
import type { ReactNode } from 'react';

import { useSchemaForm } from '@/components/SchemaForm';
import { ActionButtons } from '@/components/SchemaForm/Cards';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';

/** The page's heading: the group's name, in the theme's heading face. */
export const PageTitle = ({
  title,
  subtitle
}: {
  title: string;
  subtitle?: ReactNode;
}) => (
  <div className="flex flex-col gap-2">
    <h1 className="font-heading text-2xl font-medium tracking-tight md:text-[28px]">
      {title}
    </h1>
    {subtitle ? (
      <p className="text-sm text-muted-foreground">{subtitle}</p>
    ) : null}
  </div>
);

/** A section's own buttons (`x-actions` on the section). */
export const SectionActions = ({ section }: { section: ResolvedTab }) => {
  const { onAction } = useSchemaForm();
  return (
    <ActionButtons
      actions={section.actions}
      path={section.name}
      item={null}
      onAction={onAction}
    />
  );
};

export const cardClass =
  'flex min-w-0 flex-col gap-4 rounded-[14px] border bg-card p-5';

/** A section heading inside a card: the title and, on its right, its buttons. */
export const CardHeading = ({
  section,
  className
}: {
  section: ResolvedTab;
  className?: string;
}) => (
  <div
    className={cn(
      'flex flex-wrap items-center justify-between gap-3',
      className
    )}
  >
    <div className="flex min-w-0 flex-col gap-1">
      <h2 className="font-heading text-[17px] font-medium leading-snug">
        {section.title}
      </h2>
      {section.description ? (
        <p className="text-sm text-muted-foreground">{section.description}</p>
      ) : null}
    </div>
    <SectionActions section={section} />
  </div>
);
