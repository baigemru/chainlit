import { useCallback, useContext, useMemo } from 'react';

import {
  ChainlitContext,
  type IPanelLayout,
  useApi,
  useAuth,
  useConfig
} from '@chainlit/react-client';

import { type ResolvedTab, resolveForm } from '@/components/SchemaForm/resolve';

const PANEL = '/project/account/panel';

/**
 * Split the pinned sections by the user's layout: the panel's rows in the
 * user's order, then the ones under "more". A pinned section the layout does
 * not name -- one the application added since it was saved, or the default
 * layout naming nothing -- goes to the end of the panel, so a new section is
 * never hidden by an old choice; unless it is `x-soon`: a section that opens
 * nothing waits under "more" (`auto`) until it is ready, and then comes up by
 * itself. A soon section the user put in the panel stays where they put it.
 */
export const arrange = (
  tabs: ResolvedTab[],
  layout: IPanelLayout | undefined
): { shown: ResolvedTab[]; more: ResolvedTab[]; auto: Set<string> } => {
  if (!layout) return { shown: tabs, more: [], auto: new Set() };
  const byName = new Map(tabs.map((tab) => [tab.name, tab]));
  const placed = new Set([...layout.order, ...layout.more]);
  const unplaced = tabs.filter((tab) => !placed.has(tab.name));
  const auto = new Set(
    unplaced.filter((tab) => tab.soon).map((tab) => tab.name)
  );
  const more = [
    ...layout.more
      .map((name) => byName.get(name))
      .filter((tab): tab is ResolvedTab => !!tab),
    ...unplaced.filter((tab) => auto.has(tab.name))
  ];
  const shown = [
    ...layout.order
      .filter((name) => !layout.more.includes(name))
      .map((name) => byName.get(name))
      .filter((tab): tab is ResolvedTab => !!tab),
    ...unplaced.filter((tab) => !auto.has(tab.name))
  ];
  return { shown, more, auto };
};

/**
 * The layout to store from an edited one: a soon section the default put
 * under "more" and the user left there is not written down, so it still
 * comes up by itself once it is ready. Moved to the panel, it is the user's.
 */
export const toStore = (
  draft: IPanelLayout,
  auto: Set<string>
): IPanelLayout => ({
  order: draft.order,
  more: draft.more.filter((name) => !auto.has(name))
});

/**
 * The account form the panel draws from, read off `ui.account.schema`, which
 * `/project/settings` carries -- not off `GET /project/account`: that route is
 * the occasion on which the application marks things seen, and the panel
 * draws on every page. `undefined` while the account page is off or there is
 * no user.
 */
export function useAccountForm() {
  const { config } = useConfig();
  const { user } = useAuth();
  const account = config?.ui?.account;
  const form = useMemo(
    () => (account?.schema ? resolveForm(account.schema) : undefined),
    [account?.schema]
  );
  return account?.enabled && user ? form : undefined;
}

/**
 * The pinned sections (`x-pinned`) as the user laid them out.
 *
 * The schema comes with the settings (`ui.account.schema`); the layout from
 * `/project/account/panel`, and only when the application declared an
 * `x-panel` field to hold it -- without one there is nothing to customise and
 * every pinned section stays in the panel, in declaration order.
 */
export function usePinnedSections() {
  const apiClient = useContext(ChainlitContext);
  const form = useAccountForm();
  const tabs = useMemo(
    () => form?.tabs.filter((tab) => tab.pinned) ?? [],
    [form]
  );
  const customizable = !!form?.panel && tabs.length > 0;

  const { data: layout, mutate } = useApi<IPanelLayout>(
    customizable ? PANEL : null
  );

  const save = useCallback(
    async (next: IPanelLayout) => {
      const res = await apiClient.put(PANEL, next);
      await mutate((await res.json()) as IPanelLayout, false);
    },
    [apiClient, mutate]
  );

  const reset = useCallback(async () => {
    const res = await apiClient.delete(PANEL, {});
    const next = (await res.json()) as IPanelLayout;
    await mutate(next, false);
    return next;
  }, [apiClient, mutate]);

  const { shown, more, auto } = useMemo(
    () => arrange(tabs, layout),
    [tabs, layout]
  );

  return {
    enabled: tabs.length > 0,
    customizable,
    group: tabs[0]?.group,
    shown,
    more,
    auto,
    save,
    reset
  };
}
