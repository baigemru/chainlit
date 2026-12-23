import { accountSectionOf, openLayer } from '@/lib/accountLayer';
import { useCallback } from 'react';
import { useInRouterContext, useLocation, useNavigate } from 'react-router-dom';

/** The client's own routes; any other path is the server's (a redirect, a file). */
const ROUTES = [/^\/$/, /^\/thread\//, /^\/share\//, /^\/account(\/|$)/];

/**
 * The application's `[[UI.pages]]` paths, set once the config arrives
 * (`App`). Module state rather than a read of the config here: the hook sits
 * in buttons and elements that also render outside the app's providers.
 */
let appPages: ReadonlySet<string> = new Set();

export const setAppPages = (paths: readonly string[] | undefined) => {
  appPages = new Set(paths ?? []);
};

/**
 * Whether `href` is a page of this app, opened by the router without a
 * reload. A path the server answers itself (`/billing/buy`, a file route)
 * must be loaded by the browser -- the router would land it on the catch-all
 * and send it home.
 */
export const isAppPath = (href: string): boolean => {
  if (!href.startsWith('/') || href.startsWith('//')) return false;
  const path = href.split(/[?#]/)[0];
  return (
    ROUTES.some((route) => route.test(path)) ||
    appPages.has(path.replace(/^\/+|\/+$/g, ''))
  );
};

/**
 * Open `href` the way it has to be opened: the router or the browser.
 *
 * An account address (`/account/<section>`, `#account/<section>`) opens the
 * account as a layer over the page the user is on, not as a page of its own:
 * the chat under it stays mounted and closing the layer returns to it.
 */
export const useOpenHref = () => {
  // Constant for a mounted tree: an element is inside the router or not.
  const inRouter = useInRouterContext();
  const navigate = inRouter ? useNavigate() : null;
  const location = inRouter ? useLocation() : null;
  return useCallback(
    (href: string) => {
      const section = accountSectionOf(href);
      if (navigate && location && section !== undefined) {
        const { to, options } = openLayer(location, section);
        navigate(to, options);
      } else if (navigate && isAppPath(href)) navigate(href);
      else window.location.assign(href);
    },
    [navigate, location]
  );
};
