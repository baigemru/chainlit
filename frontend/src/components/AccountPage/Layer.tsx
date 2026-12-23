import {
  accountSectionOf,
  layerHash,
  layerSection,
  openLayer,
  returnKind
} from '@/lib/accountLayer';
import getRouterBasename from '@/lib/router';
import { ArrowLeft, X } from 'lucide-react';
import {
  type MutableRefObject,
  type ReactNode,
  useEffect,
  useRef
} from 'react';
import {
  Navigate,
  useBlocker,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams
} from 'react-router-dom';

import { useWelcomeElement } from '@/components/chat/WelcomeScreen';
import { useTranslation } from '@/components/i18n/Translator';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';

import { useAccountLayer } from '@/hooks/useAccountLayer';

import AccountPage from './index';

/**
 * The old address of the account, `/account/<section>` (and the dialog's
 * `/account?tab=<section>` before it): the layer over the home screen.
 */
export function AccountRedirect() {
  const { section } = useParams();
  const [searchParams] = useSearchParams();
  return (
    <Navigate
      replace
      to={{
        pathname: '/',
        hash: layerHash(section ?? searchParams.get('tab'))
      }}
    />
  );
}

/**
 * Something else is on top and owns Escape: a menu, a popover, a dialog, the
 * mobile panel. Radix closes those from a capture listener on the document
 * and the element is still in the DOM when the event bubbles to ours.
 */
const anotherLayerIsUp = () =>
  !!document.querySelector(
    '[data-radix-popper-content-wrapper], [role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]'
  );

/**
 * The frame of the layer: the bar with the way back, the contents under it.
 *
 * Closing the layer -- the button, Escape, the browser's Back -- is one
 * router move off the hash on the same page, and one blocker guards it: with
 * a draft open in the form (`dirty`) it asks first. A move to another page
 * (a new chat, another thread, a hand-off) is not asked about: its handler
 * has already changed the session by the time it navigates, and stopping
 * the navigation would leave the address and the session disagreeing.
 * Moving between sections inside the layer is not leaving it.
 */
export function LayerShell({
  dirty,
  children
}: {
  dirty: MutableRefObject<boolean>;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const { close } = useAccountLayer();
  const showsHome = !!useWelcomeElement();
  const kind = returnKind(pathname, showsHome);

  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty.current &&
      currentLocation.pathname === nextLocation.pathname &&
      layerSection(currentLocation.hash) !== undefined &&
      layerSection(nextLocation.hash) === undefined
  );

  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (anotherLayerIsUp()) return;
      closeRef.current();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  // One answer per question: the Cancel/Action click and the dialog's own
  // close both report, against the same `blocker` render, and a `reset`
  // landing after `proceed` would block a Back that is being replayed.
  const answered = useRef(false);
  useEffect(() => {
    if (blocker.state === 'blocked') answered.current = false;
  }, [blocker.state]);
  const answer = (leave: boolean) => {
    if (answered.current || blocker.state !== 'blocked') return;
    answered.current = true;
    if (leave) {
      dirty.current = false;
      blocker.proceed();
    } else blocker.reset();
  };

  const label = t(`account.layer.back.${kind}`);

  return (
    <section
      id="account-layer"
      data-return={kind}
      aria-label={t('account.title')}
      className="absolute inset-0 z-30 flex flex-col bg-background max-md:fixed max-md:z-50 max-md:pt-[env(safe-area-inset-top)]"
    >
      <div className="flex h-12 shrink-0 items-center border-b px-2 md:px-4">
        <Button
          id="account-layer-close"
          variant="ghost"
          size="sm"
          className="gap-1.5 text-muted-foreground hover:text-foreground"
          onClick={close}
        >
          {kind === 'close' ? (
            <X className="!size-4" />
          ) : (
            <ArrowLeft className="!size-4" />
          )}
          {label}
        </Button>
      </div>
      <div className="flex min-h-0 flex-1">{children}</div>
      <AlertDialog
        open={blocker.state === 'blocked'}
        onOpenChange={(open) => {
          if (!open) answer(false);
        }}
      >
        <AlertDialogContent id="account-layer-discard">
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t('account.layer.discard.title')}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t('account.layer.discard.description')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={() => answer(false)}>
              {t('account.layer.discard.stay')}
            </AlertDialogCancel>
            <AlertDialogAction onClick={() => answer(true)}>
              {t('account.layer.discard.leave')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

/**
 * A plain `<a href="/account/...">` -- a link in a message, in a runtime
 * element, in a form field -- would load the page anew and lose the chat.
 * Taken over here and opened as the layer instead. A modified click (new
 * tab, new window) is left to the browser.
 */
export function useAccountLinks() {
  const location = useLocation();
  const navigate = useNavigate();
  const here = useRef(location);
  here.current = location;

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      )
        return;
      const anchor = (event.target as Element | null)?.closest?.('a[href]');
      if (!(anchor instanceof HTMLAnchorElement)) return;
      if (anchor.hasAttribute('download')) return;
      let url: URL;
      try {
        url = new URL(anchor.href, window.location.href);
      } catch (_error) {
        return;
      }
      if (url.origin !== window.location.origin) return;
      const base = getRouterBasename().replace(/\/+$/, '');
      if (base && !url.pathname.startsWith(base)) return;
      const path = url.pathname.slice(base.length) || '/';
      const section = accountSectionOf(`${path}${url.search}${url.hash}`);
      if (section === undefined) return;
      event.preventDefault();
      const { to, options } = openLayer(here.current, section);
      navigate(to, options);
    };
    document.addEventListener('click', onClick);
    return () => document.removeEventListener('click', onClick);
  }, [navigate]);
}

/**
 * The account, as a layer over the work area of whatever page is open
 * (mounted by `Page`). Closed, it only watches for plain account links.
 */
export default function AccountLayer() {
  const { section } = useAccountLayer();
  const dirty = useRef(false);
  useAccountLinks();
  if (section === undefined) return null;
  return (
    <LayerShell dirty={dirty}>
      <AccountPage section={section} dirty={dirty} />
    </LayerShell>
  );
}
