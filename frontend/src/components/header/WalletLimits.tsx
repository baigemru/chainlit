import { layerHash } from '@/lib/accountLayer';
import { useMemo } from 'react';

import { useConfig } from '@chainlit/react-client';

import { useAccountPage } from '@/components/AccountPage/useAccountPage';
import Alert from '@/components/Alert';
import SchemaForm, { SchemaSection } from '@/components/SchemaForm';
import { type ResolvedTab, resolveForm } from '@/components/SchemaForm/resolve';
import { useTranslation } from '@/components/i18n/Translator';
import { Skeleton } from '@/components/ui/skeleton';

import { useOpenHref } from '@/hooks/useOpenHref';

/**
 * The account sections the credits chip opens as «Лимиты»: the names in
 * `[UI.wallet] sections`, in that order, that the account actually has.
 * Empty -- no key, no account, or no name it knows -- and the chip stays a
 * second way into the user menu.
 */
export function useWalletSections(): ResolvedTab[] {
  const { config } = useConfig();
  const names = config?.ui?.wallet?.sections;
  const account = config?.ui?.account;
  const schema = account?.enabled ? account.schema : undefined;
  return useMemo(() => {
    if (!names?.length || !schema) return [];
    const tabs = resolveForm(schema).tabs;
    return names
      .map((name) => tabs.find((tab) => tab.name === name && !tab.soon))
      .filter((tab): tab is ResolvedTab => !!tab);
  }, [names, schema]);
}

/**
 * «Лимиты»: the sections the application named, drawn by the account's own
 * form from the account's own page -- the quota bars are the cabinet's
 * `x-widget: quota`, the balance is whatever the section holds. Each section
 * leads to its place in the cabinet.
 */
export default function WalletLimits({
  sections,
  onDone
}: {
  sections: ResolvedTab[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const openHref = useOpenHref();
  const { data, error, isLoading, onSubmit, onAction } = useAccountPage(
    sections[0].name
  );

  const open = (name: string) => {
    onDone();
    openHref(layerHash(name));
  };

  let body: JSX.Element;
  if (error) {
    body = (
      <Alert variant="error">
        {(error as { detail?: string }).detail || error.message}
      </Alert>
    );
  } else if (isLoading || !data) {
    body = (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-16 w-full" />
      </div>
    );
  } else {
    body = (
      <SchemaForm
        schema={data.schema}
        values={data.values}
        readonly={data.readonly}
        onSubmit={onSubmit}
        onAction={onAction}
        className="flex flex-col gap-3"
      >
        {sections.map((tab) => (
          <section
            key={tab.name}
            data-wallet-section={tab.name}
            className="flex flex-col gap-3 rounded-[12px] border p-3"
          >
            <div className="flex items-baseline justify-between gap-3">
              <h3 className="text-sm font-semibold">{tab.title}</h3>
              <button
                type="button"
                data-wallet-open=""
                className="shrink-0 text-xs font-medium text-primary hover:underline"
                onClick={() => open(tab.name)}
              >
                {t('account.limits.open')}
              </button>
            </div>
            <SchemaSection name={tab.name} />
          </section>
        ))}
      </SchemaForm>
    );
  }

  return (
    <div data-wallet-limits="" className="flex flex-col gap-3">
      <h2 className="font-heading text-lg font-medium">
        {t('account.limits.title')}
      </h2>
      {body}
    </div>
  );
}
