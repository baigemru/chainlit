import type { Location, NavigateOptions, To } from 'react-router-dom';

/**
 * The account as a layer over the page it was opened from.
 *
 * Its address is a hash on top of the current one -- `/thread/t1#account/
 * balance` -- so the route underneath does not change and the chat it
 * renders stays mounted: the transcript, its scroll, the composer's draft and
 * the right panel are all where they were when the layer closes. The same
 * trick `#history` plays for the list of every chat.
 *
 * Pure: the hook (`useAccountLayer`), `useOpenHref`, the click interception
 * for plain links and the old `/account/<section>` route all build their
 * addresses here, so there is one spelling of "open the account at X".
 */

export const ACCOUNT_HASH = '#account';

/**
 * Marks a history entry the layer pushed itself: closing it is then a step
 * back, and Back is the close. An entry without it -- a link opened in a new
 * tab, the old route redirected -- is closed by dropping the hash in place.
 */
export const LAYER_STATE_KEY = 'accountLayer';

/** `#account/<section>`, or `#account` for the account's first page. */
export const layerHash = (section?: string | null): string =>
  section ? `${ACCOUNT_HASH}/${encodeURIComponent(section)}` : ACCOUNT_HASH;

/**
 * The section a hash opens: `''` for `#account` (the first page), undefined
 * when the hash is not the layer's.
 */
export const layerSection = (hash: string | undefined): string | undefined => {
  if (!hash) return undefined;
  if (hash === ACCOUNT_HASH || hash === `${ACCOUNT_HASH}/`) return '';
  if (!hash.startsWith(`${ACCOUNT_HASH}/`)) return undefined;
  const raw = hash.slice(ACCOUNT_HASH.length + 1);
  try {
    return decodeURIComponent(raw);
  } catch (_error) {
    return raw;
  }
};

/**
 * The section an address names, wherever it came from, or undefined when it
 * is not an account address at all:
 *
 * - `/account`, `/account/<section>` -- the account's old route, still in
 *   messages already sent and in the application's own links;
 * - `/account?tab=<section>` -- the dialog before that;
 * - `#account/<section>`, `/any/path#account/<section>` -- the layer itself.
 *
 * `href` is a router path (no basename); a full URL is not ours.
 */
export const accountSectionOf = (href: string): string | undefined => {
  if (href.startsWith('#')) return layerSection(href);
  if (!href.startsWith('/') || href.startsWith('//')) return undefined;
  const hashAt = href.indexOf('#');
  const hash = hashAt >= 0 ? href.slice(hashAt) : '';
  const fromHash = layerSection(hash);
  if (fromHash !== undefined) return fromHash;
  const beforeHash = hashAt >= 0 ? href.slice(0, hashAt) : href;
  const [path, search = ''] = beforeHash.split('?');
  const match = /^\/account(?:\/([^/]+))?\/?$/.exec(path);
  if (!match) return undefined;
  const raw = match[1] ?? new URLSearchParams(search).get('tab') ?? '';
  try {
    return decodeURIComponent(raw);
  } catch (_error) {
    return raw;
  }
};

type Here = Pick<Location, 'pathname' | 'search' | 'hash' | 'state'>;

const pushedByLayer = (state: unknown): boolean =>
  !!state &&
  typeof state === 'object' &&
  (state as Record<string, unknown>)[LAYER_STATE_KEY] === true;

/**
 * How to open `section` from `here`: the same page with the layer's hash.
 *
 * Opening is one history entry; moving between sections (or pages) while the
 * layer is up replaces it and keeps its mark, so one Back always closes the
 * layer however far the user walked inside it.
 */
export const openLayer = (
  here: Here,
  section?: string | null
): { to: To; options: NavigateOptions } => {
  const open = layerSection(here.hash) !== undefined;
  return {
    to: {
      pathname: here.pathname,
      search: here.search,
      hash: layerHash(section)
    },
    options: open
      ? { replace: true, state: here.state }
      : { state: { [LAYER_STATE_KEY]: true } }
  };
};

/**
 * How to close the layer: a step back when it pushed the entry it is on,
 * otherwise the same page without the hash, in place.
 */
export const closeLayer = (
  here: Here
): { delta: -1 } | { to: To; options: NavigateOptions } =>
  pushedByLayer(here.state)
    ? { delta: -1 }
    : {
        to: { pathname: here.pathname, search: here.search, hash: '' },
        options: { replace: true }
      };

/**
 * What the layer's back button says: where closing it lands.
 *
 * `home` -- the home screen (`/`, or an empty chat showing the welcome);
 * `chat` -- a conversation; `close` -- anything else (a page of the app's).
 */
export const returnKind = (
  pathname: string,
  showsHome: boolean
): 'home' | 'chat' | 'close' => {
  if (pathname === '/' || (showsHome && pathname.startsWith('/thread/')))
    return 'home';
  if (pathname.startsWith('/thread/')) return 'chat';
  return 'close';
};
