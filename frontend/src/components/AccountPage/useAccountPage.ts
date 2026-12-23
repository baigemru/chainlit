import { useContext, useMemo } from 'react';
import { toast } from 'sonner';

import {
  ChainlitContext,
  type IAccountActionResponse,
  type IAccountPage,
  type IAccountSave,
  cloneClient,
  useApi
} from '@chainlit/react-client';

import { useTranslation } from '@/components/i18n/Translator';

import { useOpenHref } from '@/hooks/useOpenHref';
import { useSessionHandoff } from '@/hooks/useSessionHandoff';

/**
 * The account page as the server answers it, opened on `section`, and the
 * two things a form on it can do: save, press a button.
 *
 * One reader for every place that draws account sections -- the layer and
 * the header's «Лимиты» -- so they show the same values from the same
 * `GET /project/account?tab=<section>`, with the same `on_account_load`
 * behind it. The section on screen travels with every request as `?tab=`:
 * "the feed was opened" is news to the application only if it hears it when
 * it happens.
 */
export function useAccountPage(
  section: string,
  { revalidateOnFocus = true }: { revalidateOnFocus?: boolean } = {}
) {
  const apiClient = useContext(ChainlitContext);
  const { t } = useTranslation();
  const handoff = useSessionHandoff();
  const openHref = useOpenHref();

  const query = `?tab=${encodeURIComponent(section)}`;
  // `keepPreviousData`: while the next section's page is in flight the form
  // stays on the one it has, rather than remounting -- which would take a
  // draft with it.
  const { data, error, isLoading, mutate } = useApi<IAccountPage>(
    `/project/account${query}`,
    { keepPreviousData: true, revalidateOnFocus }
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

  /** Runs the button and answers its outcome (`undefined` when it failed). */
  const onAction = async (
    name: string,
    path: string,
    item: unknown | null
  ): Promise<IAccountActionResponse['outcome'] | undefined> => {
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
      return outcome;
    } catch (err) {
      const failure = err as { detail?: string; message?: string };
      toast.error(failure.detail || failure.message);
    }
  };

  return {
    data,
    error,
    isLoading,
    status,
    onSubmit,
    onAction
  };
}
