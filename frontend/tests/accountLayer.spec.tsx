import {
  accountSectionOf,
  closeLayer,
  layerHash,
  layerSection,
  openLayer,
  returnKind
} from '@/lib/accountLayer';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  AccountRedirect,
  LayerShell,
  useAccountLinks
} from '@/components/AccountPage/Layer';

import { useAccountLayer } from '@/hooks/useAccountLayer';
import { useOpenHref } from '@/hooks/useOpenHref';

/**
 * The account as a layer over the page: its address (pure), and the ways
 * out of it -- the button, Escape, the browser's Back -- against a real
 * memory router, with a stand-in chat whose draft must outlive the layer.
 */

// The data router builds a `Request` per navigation with jsdom's
// `AbortSignal`, which Node's own `Request` refuses. The router reads only
// the URL and the signal off it.
vi.stubGlobal(
  'Request',
  class {
    url: string;
    signal?: AbortSignal;
    method: string;
    headers = new Headers();
    constructor(url: string | URL, init?: RequestInit) {
      this.url = String(url);
      this.signal = init?.signal ?? undefined;
      this.method = init?.method ?? 'GET';
    }
  }
);

vi.mock('@/components/chat/WelcomeScreen', () => ({
  useWelcomeElement: () => undefined
}));

vi.mock('@/components/i18n/Translator', () => ({
  default: ({ path }: { path: string }) => <span>{path}</span>,
  useTranslation: () => ({ t: (path: string) => path })
}));

describe('the layer address', () => {
  it('spells a section as a hash, and the first page as a bare one', () => {
    expect(layerHash('balance')).toBe('#account/balance');
    expect(layerHash('мои отчёты')).toBe(
      `#account/${encodeURIComponent('мои отчёты')}`
    );
    expect(layerHash()).toBe('#account');
    expect(layerHash(null)).toBe('#account');
  });

  it('reads a hash back, and nothing out of a foreign one', () => {
    expect(layerSection('#account/balance')).toBe('balance');
    expect(layerSection(layerHash('мои отчёты'))).toBe('мои отчёты');
    expect(layerSection('#account')).toBe('');
    expect(layerSection('#history')).toBeUndefined();
    expect(layerSection('#accounting')).toBeUndefined();
    expect(layerSection('')).toBeUndefined();
  });

  it('takes every account address there was, and nothing else', () => {
    expect(accountSectionOf('/account/balance')).toBe('balance');
    expect(accountSectionOf('/account/balance/')).toBe('balance');
    expect(accountSectionOf('/account')).toBe('');
    expect(accountSectionOf('/account?tab=subscriptions')).toBe(
      'subscriptions'
    );
    expect(accountSectionOf('#account/feed')).toBe('feed');
    expect(accountSectionOf('/thread/t1#account/feed')).toBe('feed');
    expect(accountSectionOf('/accounting')).toBeUndefined();
    expect(accountSectionOf('/account/a/b')).toBeUndefined();
    expect(accountSectionOf('/thread/t1')).toBeUndefined();
    expect(accountSectionOf('//evil.example/account')).toBeUndefined();
    expect(accountSectionOf('https://x.example/account')).toBeUndefined();
  });

  it('opens with a push the layer marks, and moves inside it in place', () => {
    const here = {
      pathname: '/thread/t1',
      search: '?q=1',
      hash: '',
      state: null
    };
    expect(openLayer(here, 'balance')).toEqual({
      to: { pathname: '/thread/t1', search: '?q=1', hash: '#account/balance' },
      options: { state: { accountLayer: true } }
    });

    const inside = {
      ...here,
      hash: '#account/balance',
      state: { accountLayer: true }
    };
    expect(openLayer(inside, 'feed')).toEqual({
      to: { pathname: '/thread/t1', search: '?q=1', hash: '#account/feed' },
      options: { replace: true, state: { accountLayer: true } }
    });
  });

  it('closes a step back when it pushed the entry, in place otherwise', () => {
    expect(
      closeLayer({
        pathname: '/thread/t1',
        search: '',
        hash: '#account/feed',
        state: { accountLayer: true }
      })
    ).toEqual({ delta: -1 });
    expect(
      closeLayer({
        pathname: '/',
        search: '',
        hash: '#account/feed',
        state: null
      })
    ).toEqual({
      to: { pathname: '/', search: '', hash: '' },
      options: { replace: true }
    });
  });

  it('names the way back after where it lands', () => {
    expect(returnKind('/', false)).toBe('home');
    expect(returnKind('/thread/t1', true)).toBe('home');
    expect(returnKind('/thread/t1', false)).toBe('chat');
    expect(returnKind('/tariffs', false)).toBe('close');
  });
});

// ---- the layer against a router --------------------------------------

const dirty = { current: false };

/** A chat with a draft that is only kept if the chat is never remounted. */
function Chat() {
  return <textarea aria-label="draft" defaultValue="" />;
}

function Opener() {
  const { open } = useAccountLayer();
  const openHref = useOpenHref();
  return (
    <>
      <button onClick={() => open('balance')}>open balance</button>
      <button onClick={() => openHref('/account/feed')}>old link</button>
    </>
  );
}

function Screen() {
  const { section, open } = useAccountLayer();
  useAccountLinks();
  return (
    <>
      <Chat />
      {/* A link as a message or a runtime element writes it. */}
      <a href="/account/calculation" target="_blank">
        plain link
      </a>
      <Opener />
      {section !== undefined ? (
        <LayerShell dirty={dirty}>
          <div data-testid="section">{section}</div>
          <button onClick={() => open('feed')}>to feed</button>
        </LayerShell>
      ) : null}
    </>
  );
}

const mount = (entry: string) => {
  const router = createMemoryRouter(
    [
      { path: '/', element: <Screen /> },
      { path: '/thread/:id', element: <Screen /> },
      { path: '/account/:section?', element: <AccountRedirect /> }
    ],
    { initialEntries: [entry] }
  );
  render(<RouterProvider router={router} />);
  return router;
};

const layer = () => document.getElementById('account-layer');
const where = (router: ReturnType<typeof mount>) =>
  `${router.state.location.pathname}${router.state.location.hash}`;

beforeEach(() => {
  dirty.current = false;
});

describe('the account layer', () => {
  it('opens over the chat and closes with its button, the draft intact', () => {
    const router = mount('/thread/t1');
    const draft = screen.getByLabelText('draft') as HTMLTextAreaElement;
    fireEvent.change(draft, { target: { value: 'черновик' } });

    fireEvent.click(screen.getByText('open balance'));
    expect(where(router)).toBe('/thread/t1#account/balance');
    expect(layer()).toHaveAttribute('data-return', 'chat');
    expect(screen.getByText('account.layer.back.chat')).toBeInTheDocument();

    fireEvent.click(document.getElementById('account-layer-close')!);
    return vi.waitFor(() => {
      expect(layer()).toBeNull();
      expect(where(router)).toBe('/thread/t1');
      // The same element, with what was typed: the chat was not remounted.
      expect(screen.getByLabelText('draft')).toBe(draft);
      expect(draft.value).toBe('черновик');
    });
  });

  it('closes on Escape', async () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));

    fireEvent.keyDown(document, { key: 'Escape' });
    await vi.waitFor(() => expect(layer()).toBeNull());
    expect(where(router)).toBe('/thread/t1');
  });

  it('leaves Escape to a menu or a dialog that is up over it', () => {
    mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));
    const popper = document.createElement('div');
    popper.setAttribute('data-radix-popper-content-wrapper', '');
    document.body.appendChild(popper);

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(layer()).not.toBeNull();
    popper.remove();
  });

  it('closes on the browser Back, after any walk between sections', async () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));
    fireEvent.click(screen.getByText('to feed'));
    expect(where(router)).toBe('/thread/t1#account/feed');

    await act(() => router.navigate(-1));
    await vi.waitFor(() => expect(layer()).toBeNull());
    expect(where(router)).toBe('/thread/t1');
  });

  it('opens an old /account link as the layer over the current page', () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('old link'));
    expect(where(router)).toBe('/thread/t1#account/feed');
    expect(screen.getByTestId('section').textContent).toBe('feed');
  });

  it('takes over a plain /account link instead of loading the page', () => {
    const router = mount('/thread/t1');
    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    act(() => {
      screen.getByText('plain link').dispatchEvent(click);
    });
    expect(click.defaultPrevented).toBe(true);
    expect(where(router)).toBe('/thread/t1#account/calculation');
  });

  it('leaves a modified click on it to the browser', () => {
    const router = mount('/thread/t1');
    const click = new MouseEvent('click', {
      bubbles: true,
      cancelable: true,
      metaKey: true
    });
    screen.getByText('plain link').dispatchEvent(click);
    expect(click.defaultPrevented).toBe(false);
    expect(where(router)).toBe('/thread/t1');
  });

  it('opens the old route over the home screen, and closes it in place', async () => {
    const router = mount('/account/balance');
    await vi.waitFor(() => expect(where(router)).toBe('/#account/balance'));
    expect(layer()).toHaveAttribute('data-return', 'home');

    fireEvent.click(document.getElementById('account-layer-close')!);
    await vi.waitFor(() => expect(layer()).toBeNull());
    // Nothing of the app's own to step back to: the hash goes in place.
    expect(where(router)).toBe('/');
    expect(router.state.historyAction).toBe('REPLACE');
  });

  it('reads the dialog-era ?tab= address too', async () => {
    const router = mount('/account?tab=subscriptions');
    await vi.waitFor(() =>
      expect(where(router)).toBe('/#account/subscriptions')
    );
  });

  it('asks before a draft is thrown away, and stays on «Остаться»', async () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));
    dirty.current = true;

    fireEvent.keyDown(document, { key: 'Escape' });
    const ask = await screen.findByRole('alertdialog');
    expect(ask).toBeInTheDocument();
    expect(layer()).not.toBeNull();

    fireEvent.click(screen.getByText('account.layer.discard.stay'));
    await vi.waitFor(() =>
      expect(screen.queryByRole('alertdialog')).toBeNull()
    );
    expect(where(router)).toBe('/thread/t1#account/balance');
  });

  it('does not stop a move to another page, which has already acted', async () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));
    dirty.current = true;

    await act(() => router.navigate('/thread/t2'));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(where(router)).toBe('/thread/t2');
    expect(layer()).toBeNull();
  });

  it('closes when the user agrees to drop the draft, Back included', async () => {
    const router = mount('/thread/t1');
    fireEvent.click(screen.getByText('open balance'));
    dirty.current = true;

    await act(() => router.navigate(-1));
    await screen.findByRole('alertdialog');
    expect(layer()).not.toBeNull();

    fireEvent.click(screen.getByText('account.layer.discard.leave'));
    await vi.waitFor(() => expect(layer()).toBeNull());
    expect(where(router)).toBe('/thread/t1');
  });
});
