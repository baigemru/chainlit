import { Navigate, useLocation } from 'react-router-dom';

import { useConfig } from '@chainlit/react-client';

import AppElement from '@/components/AppElement';

import Page from './Page';

/**
 * A page the application declared (`[[UI.pages]]`): its runtime element in
 * the work area, the header and the left panel around it. Any other address
 * goes home -- once the config has said which pages there are.
 */
export default function AppPageRoute() {
  const { config } = useConfig();
  const { pathname } = useLocation();
  const path = pathname.replace(/^\/+|\/+$/g, '');
  const page = config?.ui?.pages?.find((p) => p.path === path);

  if (!config) return null;
  if (!page) return <Navigate replace to="/" />;
  return (
    <Page>
      <div className="flex h-full w-full overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[1112px] flex-col px-4 pb-16 pt-6 md:px-8 md:pt-9">
          <AppElement id={`page-${page.path}`} name={page.element} />
        </div>
      </div>
    </Page>
  );
}
