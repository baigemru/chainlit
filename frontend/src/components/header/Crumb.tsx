import { useMemo } from 'react';
import { useLocation } from 'react-router-dom';

import { useConfig } from '@chainlit/react-client';

import { pageOf } from '@/components/AccountPage/pages';
import { resolveForm } from '@/components/SchemaForm/resolve';
import { useWelcomeElement } from '@/components/chat/WelcomeScreen';
import { useTranslation } from '@/components/i18n/Translator';

import { useAccountLayer } from '@/hooks/useAccountLayer';

/**
 * Where the user is, at the left of the header: «Главная» on the home
 * screen (an empty chat under a welcome element included), the page's name
 * under the account layer or on a page of the application's.
 * A chat says nothing here -- its name is in the panel.
 */
export default function Crumb() {
  const { config } = useConfig();
  const { pathname } = useLocation();
  // The account layer, when it is up, is where the user is.
  const { section: account } = useAccountLayer();
  const { t } = useTranslation();
  // An empty chat shows the home screen, at `/thread/<id>` as well as `/`.
  const home = !!useWelcomeElement();
  const schema = config?.ui?.account?.schema;
  const form = useMemo(() => (schema ? resolveForm(schema) : null), [schema]);

  let text: string | undefined;
  if (account !== undefined) {
    const where = form ? pageOf(form, account) : undefined;
    if (where)
      text =
        where.page.layout === 'pages' ? where.section.title : where.page.group;
  } else if (pathname === '/' || (home && pathname.startsWith('/thread/')))
    text = t('navigation.header.home');
  else {
    const path = pathname.replace(/^\/+|\/+$/g, '');
    text = config?.ui?.pages?.find((page) => page.path === path)?.title;
  }
  if (!text) return null;
  return (
    <span
      id="header-crumb"
      className="truncate px-2 text-sm text-muted-foreground"
    >
      {text}
    </span>
  );
}
