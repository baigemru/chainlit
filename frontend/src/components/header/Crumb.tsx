import { useMemo } from 'react';
import { useLocation, useMatch } from 'react-router-dom';

import { useConfig } from '@chainlit/react-client';

import { pageOf } from '@/components/AccountPage/pages';
import { resolveForm } from '@/components/SchemaForm/resolve';
import { useWelcomeElement } from '@/components/chat/WelcomeScreen';
import { useTranslation } from '@/components/i18n/Translator';

/**
 * Where the user is, at the left of the header: «Главная» on the home
 * screen (an empty chat under a welcome element included), the page's name
 * on an account page or a page of the application's.
 * A chat says nothing here -- its name is in the panel.
 */
export default function Crumb() {
  const { config } = useConfig();
  const { pathname } = useLocation();
  const account = useMatch('/account/:section?');
  const { t } = useTranslation();
  // An empty chat shows the home screen, at `/thread/<id>` as well as `/`.
  const home = !!useWelcomeElement();
  const schema = config?.ui?.account?.schema;
  const form = useMemo(() => (schema ? resolveForm(schema) : null), [schema]);

  let text: string | undefined;
  if (pathname === '/' || (home && pathname.startsWith('/thread/')))
    text = t('navigation.header.home');
  else if (account && form) {
    const where = pageOf(form, account.params.section);
    if (where)
      text =
        where.page.layout === 'pages' ? where.section.title : where.page.group;
  } else {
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
