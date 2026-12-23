import { type MutableRefObject, useEffect, useMemo } from 'react';

import { useConfig } from '@chainlit/react-client';

import Alert from '@/components/Alert';
import SchemaForm, {
  resolveForm,
  useSchemaForm
} from '@/components/SchemaForm';
import { useTranslation } from '@/components/i18n/Translator';
import { Skeleton } from '@/components/ui/skeleton';

import ListLayout from './ListLayout';
import SinglePage from './SinglePage';
import StackLayout from './StackLayout';
import { pageOf } from './pages';
import { useAccountPage } from './useAccountPage';

interface AccountPageProps {
  /** The section the layer's address names (`''` -- the first page). */
  section: string;
  /** Kept up to date with "a draft is open in the form", for the layer. */
  dirty: MutableRefObject<boolean>;
}

/**
 * The account's contents, inside the layer (`Layer.tsx`).
 *
 * The page of the section's group, drawn the way the group's `x-layout` says
 * (see `pages.ts`), from the page `useAccountPage` reads.
 */
export default function AccountPage({
  section: wanted,
  dirty
}: AccountPageProps) {
  const { config } = useConfig();

  const schema = config?.ui?.account?.schema;
  const form = useMemo(() => (schema ? resolveForm(schema) : null), [schema]);

  if (!form) return <Loading />;
  const where = pageOf(form, wanted);
  if (!where) return null;
  return <AccountBody key={where.page.group} {...where} dirty={dirty} />;
}

/** Writes the form's dirty state where the layer reads it, and clears it on the way out. */
function ReportDirty({ into }: { into: MutableRefObject<boolean> }) {
  const { isDirty } = useSchemaForm();
  into.current = isDirty;
  useEffect(
    () => () => {
      into.current = false;
    },
    [into]
  );
  return null;
}

function Loading() {
  return (
    <div className="flex w-full max-w-[1048px] flex-col gap-4 px-8 py-8">
      <Skeleton className="h-10 w-1/3" />
      <Skeleton className="h-40 w-full" />
      <Skeleton className="h-40 w-full" />
    </div>
  );
}

function AccountBody({
  page,
  section,
  dirty
}: NonNullable<ReturnType<typeof pageOf>> & {
  dirty: MutableRefObject<boolean>;
}) {
  const { t } = useTranslation();
  const { data, error, isLoading, status, onSubmit, onAction } = useAccountPage(
    section.name
  );

  if (isLoading && !data) return <Loading />;
  if (status === 404) {
    return (
      <div className="p-8">
        <Alert variant="info">{t('account.notConfigured')}</Alert>
      </div>
    );
  }
  if (error) {
    return (
      <div className="p-8">
        <Alert variant="error">
          {(error as { detail?: string }).detail || error.message}
        </Alert>
      </div>
    );
  }
  if (!data) return null;

  const Layout =
    page.layout === 'list'
      ? ListLayout
      : page.layout === 'pages'
        ? SinglePage
        : StackLayout;

  return (
    <div className="flex h-full w-full overflow-y-auto" id="account-page">
      <SchemaForm
        schema={data.schema}
        values={data.values}
        readonly={data.readonly}
        onSubmit={onSubmit}
        onAction={async (name, path, item) => {
          await onAction(name, path, item);
        }}
        className="mx-auto flex w-full max-w-[1112px] flex-col gap-6 px-4 pb-16 pt-6 md:px-8 md:pt-9"
      >
        <ReportDirty into={dirty} />
        <Layout page={page} section={section} />
      </SchemaForm>
    </div>
  );
}
