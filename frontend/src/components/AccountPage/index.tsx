import { useContext, useMemo } from 'react';
import { Navigate, useParams, useSearchParams } from 'react-router-dom';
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
import SchemaForm, { resolveForm } from '@/components/SchemaForm';
import { useTranslation } from '@/components/i18n/Translator';
import { Skeleton } from '@/components/ui/skeleton';

import { useOpenHref } from '@/hooks/useOpenHref';
import { useSessionHandoff } from '@/hooks/useSessionHandoff';

import ListLayout from './ListLayout';
import SinglePage from './SinglePage';
import StackLayout from './StackLayout';
import { pageOf, sectionHref } from './pages';

/**
 * The account, as pages of the app: `/account/<section>`.
 *
 * The header and the left panel stay where they are; the work area is the
 * page of the section's group, drawn the way the group's `x-layout` says
 * (see `pages.ts`). The section on screen travels with every request as
 * `?tab=`: "the feed was opened" is news to the application only if it hears
 * it when it happens.
 */
export default function AccountPage() {
  const { config } = useConfig();
  const { section: wanted } = useParams();
  const [searchParams] = useSearchParams();

  const schema = config?.ui?.account?.schema;
  const form = useMemo(() => (schema ? resolveForm(schema) : null), [schema]);

  // `?tab=` is how the dialog this page replaced was addressed, and links
  // to it live on in messages already sent.
  const legacy = searchParams.get('tab');
  if (!wanted && legacy) return <Navigate replace to={sectionHref(legacy)} />;

  if (!form) return <Loading />;
  const where = pageOf(form, wanted);
  if (!where) return null;
  return <AccountBody key={where.page.group} {...where} />;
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
  section
}: NonNullable<ReturnType<typeof pageOf>>) {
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
        <Layout page={page} section={section} />
      </SchemaForm>
    </div>
  );
}
