import { type MutableRefObject, useContext, useEffect, useMemo } from 'react';
import { toast } from 'sonner';

import {
  ChainlitContext,
  type IAccountActionResponse,
  type IAccountPage,
  type IAccountSave,
  cloneClient,
  useApi,
  useConfig
} from '@chainlit/react-client';

import Alert from '@/components/Alert';
import SchemaForm, {
  resolveForm,
  useSchemaForm
} from '@/components/SchemaForm';
import { useTranslation } from '@/components/i18n/Translator';
import { Skeleton } from '@/components/ui/skeleton';

import { useOpenHref } from '@/hooks/useOpenHref';
import { useSessionHandoff } from '@/hooks/useSessionHandoff';

import ListLayout from './ListLayout';
import SinglePage from './SinglePage';
import StackLayout from './StackLayout';
import { pageOf } from './pages';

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
 * (see `pages.ts`). The section on screen travels with every request as
 * `?tab=`: "the feed was opened" is news to the application only if it hears
 * it when it happens.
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
  const apiClient = useContext(ChainlitContext);
  const { t } = useTranslation();
  const handoff = useSessionHandoff();
  const openHref = useOpenHref();

  const query = `?tab=${encodeURIComponent(section.name)}`;
  // `keepPreviousData`: while the next section's page is in flight the form
  // stays on the one it has, rather than remounting -- which would take a
  // draft with it.
  const { data, error, isLoading, mutate } = useApi<IAccountPage>(
    `/project/account${query}`,
    { keepPreviousData: true }
  );

  // The save and the buttons toast the server's own `detail`, so they go out
  // through a copy of the client with its generic error toast off.
  const saveClient = useMemo(() => {
    const copy = cloneClient(apiClient);
    copy.onError = undefined;
    return copy;
  }, [apiClient]);

  const status = (error as { status?: number } | undefined)?.status;

  const onSubmit = async (
    values: Record<string, unknown>,
    base: Record<string, unknown>
  ) => {
    try {
      // Both halves: the engine stores the difference between them, so a
      // value the application wrote while the page was open survives.
      const save: IAccountSave = { values, base };
      const res = await saveClient.put(`/project/account${query}`, save);
      const next = (await res.json()) as IAccountPage;
      mutate(next, false);
      toast.success(next.message || t('account.saved'));
      return next.values;
    } catch (err) {
      const failure = err as { detail?: string; message?: string };
      toast.error(failure.detail || failure.message);
      throw err;
    }
  };

  const onAction = async (name: string, path: string, item: unknown | null) => {
    try {
      const res = await saveClient.post(
        `/project/account/actions/${name}${query}`,
        { path, item }
      );
      const { outcome } = (await res.json()) as IAccountActionResponse;
      switch (outcome.t) {
        case 'toast':
          toast.success(outcome.message);
          break;
        case 'page':
          mutate(outcome.page, false);
          if (outcome.message) toast.success(outcome.message);
          break;
        case 'open_thread':
          // The path a `session.handoff` frame takes: the server has minted
          // the successor thread already.
          handoff({
            t: 'session.handoff',
            chatProfile: outcome.chat_profile,
            nextThreadId: outcome.thread_id ?? undefined,
            keepTranscript: false,
            hasTransitMessage: outcome.has_transit_message
          });
          break;
        case 'open_url':
          if (outcome.message) toast.success(outcome.message);
          // In this tab: a `window.open` this late after the click is a
          // popup Safari blocks.
          openHref(outcome.url);
          break;
      }
    } catch (err) {
      const failure = err as { detail?: string; message?: string };
      toast.error(failure.detail || failure.message);
    }
  };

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
        onAction={onAction}
        className="mx-auto flex w-full max-w-[1112px] flex-col gap-6 px-4 pb-16 pt-6 md:px-8 md:pt-9"
      >
        <ReportDirty into={dirty} />
        <Layout page={page} section={section} />
      </SchemaForm>
    </div>
  );
}
