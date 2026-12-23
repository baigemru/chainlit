import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import UserNav from '@/components/header/UserNav';

/**
 * The user menu: everything about the person and their money behind the
 * avatar -- name, balance with its top-up, the plan when the application
 * sends one, the account page, the theme, the door out. The header keeps a
 * compact balance beside the avatar that opens the same menu.
 *
 * `user_menu_links` is gone: a config that still carries the array must not
 * grow rows back.
 */

const mockUseAuth = vi.fn();
const mockUseConfig = vi.fn();
const mockUseApi = vi.fn();
const mockMutate = vi.fn();
const mockNavigate = vi.fn();
const mockSetTheme = vi.fn();
const mockPrevent = vi.fn();
const mockMobile = vi.fn();

vi.mock('@chainlit/react-client', () => ({
  useAuth: () => mockUseAuth(),
  useConfig: () => mockUseConfig(),
  useApi: (key: string | null) => {
    mockUseApi(key);
    return { data: key ? wallet : undefined, mutate: mockMutate };
  },
  accountBadgeState: { key: 'AccountBadge' }
}));

// The badge is `userNavBadge.spec.tsx`'s subject; here it is always absent,
// which is what the row counts assume.
vi.mock('recoil', () => ({
  useRecoilValue: () => undefined
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => ({ pathname: '/thread/t1', search: '', hash: '' }),
  useInRouterContext: () => true
}));

// «Лимиты» behind the chip are `walletLimits.spec.tsx`'s; here the config
// names no sections, so the chip opens the menu.
vi.mock('@/components/header/WalletLimits', () => ({
  default: () => null,
  useWalletSections: () => []
}));

vi.mock('@/components/i18n/Translator', () => ({
  default: ({ path }: { path: string }) => <span>{path}</span>,
  useTranslation: () => ({ t: (path: string) => path })
}));

// Radix opens its content through a portal on `pointerdown` and its popper
// wants a `ResizeObserver` jsdom has not got. Passthroughs, so what is under
// test is UserNav's own rows rather than a menu library's mounting rules.
// An item's `onSelect` is what a click or Enter fires in Radix.
vi.mock('@/components/ui/dropdown-menu', () => ({
  DropdownMenu: ({ children }: any) => <div>{children}</div>,
  DropdownMenuTrigger: ({ children }: any) => <div>{children}</div>,
  DropdownMenuContent: ({ children }: any) => <div>{children}</div>,
  DropdownMenuSeparator: () => <hr />,
  DropdownMenuItem: ({
    children,
    onSelect,
    asChild,
    className,
    ...rest
  }: any) =>
    asChild ? (
      children
    ) : (
      <div
        role="menuitem"
        {...rest}
        onClick={() => onSelect?.({ preventDefault: mockPrevent })}
      >
        {children}
      </div>
    )
}));

vi.mock('@/components/ui/sheet', () => ({
  Sheet: ({ children, open }: any) =>
    open ? <div data-testid="sheet">{children}</div> : null,
  SheetContent: ({ children }: any) => <div>{children}</div>,
  SheetTitle: () => null,
  SheetDescription: () => null
}));

vi.mock('@/components/ThemeProvider', () => ({
  useTheme: () => ({ theme: 'system', setTheme: mockSetTheme })
}));

vi.mock('@/hooks/use-mobile', () => ({
  useIsMobile: () => mockMobile()
}));

let wallet: Record<string, unknown> | undefined;

const someone = {
  id: 'u-1',
  identifier: 'someone@example.com',
  display_name: 'Someone',
  metadata: { image: 'https://example.com/a.png' }
};

const WALLET = {
  label_url: '/billing/balance',
  refresh_interval: 60,
  topup_url: '/billing/buy',
  topup_target: '_blank',
  topup_label: ''
};

const configure = (ui: Record<string, unknown>) =>
  mockUseConfig.mockReturnValue({ config: { ui, chatProfiles: [] } });

const rows = () =>
  Array.from(document.querySelectorAll('[data-user-menu-row]')).map((row) =>
    row.getAttribute('data-user-menu-row')
  );

beforeEach(() => {
  vi.clearAllMocks();
  mockUseAuth.mockReturnValue({ user: someone, logout: vi.fn() });
  mockMobile.mockReturnValue(false);
  wallet = undefined;
  configure({});
});

describe('the user menu', () => {
  it('offers nothing but logout when the app declared no account page', () => {
    render(<UserNav />);

    expect(rows()).toEqual(['logout']);
    expect(document.querySelector('[data-user-menu-wallet]')).toBeNull();
    // No wallet configured: no request for one either.
    expect(mockUseApi).not.toHaveBeenCalledWith('/billing/balance');
  });

  it('keeps the row away while the account page is switched off', () => {
    configure({ account: { enabled: false, title: '' } });

    render(<UserNav />);

    expect(rows()).toEqual(['logout']);
  });

  it('names the row with the translation when the app configured no title', () => {
    configure({ account: { enabled: true, title: '' } });

    render(<UserNav />);

    expect(
      screen.getByText('navigation.user.menu.account')
    ).toBeInTheDocument();
    expect(rows()).toEqual(['account', 'logout']);
  });

  it('prefers the configured title over the translation', () => {
    configure({ account: { enabled: true, title: 'Кабинет' } });

    render(<UserNav />);

    expect(screen.getByText('Кабинет')).toBeInTheDocument();
    expect(
      screen.queryByText('navigation.user.menu.account')
    ).not.toBeInTheDocument();
  });

  it('opens the account as a layer over the page, in one history entry', () => {
    configure({ account: { enabled: true, title: '' } });

    render(<UserNav />);
    fireEvent.click(screen.getByText('navigation.user.menu.account'));

    expect(mockNavigate).toHaveBeenCalledTimes(1);
    expect(mockNavigate).toHaveBeenCalledWith(
      { pathname: '/thread/t1', search: '', hash: '#account' },
      { state: { accountLayer: true } }
    );
  });

  it('renders the same rows in the phone overflow menu', () => {
    configure({ account: { enabled: true, title: '' } });

    render(<UserNav collapsed />);

    expect(rows()).toEqual(['account', 'logout']);
    expect(document.querySelector('#user-nav-button')).toBeNull();
  });

  it('shows the user, with the address, behind an avatar', () => {
    render(<UserNav />);

    expect(document.querySelector('[data-user-menu-name]')!.textContent).toBe(
      'Someone'
    );
    expect(screen.getByText('someone@example.com')).toBeInTheDocument();
    expect(document.querySelector('#user-nav-button')).not.toBeNull();
  });

  it('ignores a user_menu_links array a deployed config still carries', () => {
    configure({
      account: { enabled: true, title: '' },
      user_menu_links: [
        { name: 'Lago', url: '/billing/portal' },
        { name: 'Docs', url: 'https://example.com' }
      ]
    });

    render(<UserNav />);

    expect(screen.queryByText('Lago')).not.toBeInTheDocument();
    expect(screen.queryByText('Docs')).not.toBeInTheDocument();
    expect(rows()).toEqual(['account', 'logout']);
  });
});

describe('the wallet', () => {
  it('puts the short balance beside the avatar and the full one in the menu', () => {
    configure({ wallet: WALLET });
    wallet = { label: '257 кредитов', short: '257 кр.' };

    render(<UserNav />);

    expect(mockUseApi).toHaveBeenCalledWith('/billing/balance');
    expect(document.querySelector('#wallet-chip')!.textContent).toBe('257 кр.');
    expect(
      document.querySelector('[data-user-menu-balance]')!.textContent
    ).toBe('257 кредитов');
  });

  it('tops up where the buy link went, in a new tab', () => {
    configure({ wallet: WALLET });
    wallet = { label: '257 кредитов' };

    render(<UserNav />);

    const topup = document.querySelector<HTMLAnchorElement>(
      '[data-user-menu-topup]'
    )!;
    expect(topup.getAttribute('href')).toBe('/billing/buy');
    expect(topup.getAttribute('target')).toBe('_blank');
    expect(topup.textContent).toBe('navigation.user.menu.topup');
  });

  it('has no top-up button when the app gave no top-up address', () => {
    configure({ wallet: { ...WALLET, topup_url: undefined } });
    wallet = { label: '257 кредитов' };

    render(<UserNav />);

    expect(document.querySelector('[data-user-menu-topup]')).toBeNull();
  });

  it('paints a debt as a debt, in the chip and in the block', () => {
    configure({ wallet: WALLET });
    wallet = {
      label: 'Задолженность: 40 кр.',
      short: '−40 кр.',
      tone: 'debt',
      note: 'пополнение сначала закроет задолженность'
    };

    render(<UserNav />);

    expect(
      document.querySelector('#wallet-chip')!.getAttribute('data-tone')
    ).toBe('debt');
    expect(
      document
        .querySelector('[data-user-menu-wallet]')!
        .getAttribute('data-tone')
    ).toBe('debt');
    expect(
      screen.getByText('пополнение сначала закроет задолженность')
    ).toBeInTheDocument();
  });

  it('draws the plan row only when the application sends one', () => {
    configure({ wallet: WALLET });
    wallet = { label: '257 кредитов' };
    const { unmount } = render(<UserNav />);
    expect(rows()).not.toContain('plan');
    unmount();

    wallet = {
      label: '257 кредитов',
      plan: 'Тариф: оплата по факту',
      plan_url: '/account?tab=subscriptions'
    };
    render(<UserNav />);
    fireEvent.click(screen.getByText('Тариф: оплата по факту'));

    expect(mockNavigate).toHaveBeenCalledWith(
      { pathname: '/thread/t1', search: '', hash: '#account/subscriptions' },
      { state: { accountLayer: true } }
    );
  });

  it('asks for the balance only with a user to ask about', () => {
    configure({ wallet: WALLET });
    mockUseAuth.mockReturnValue({ user: null, logout: vi.fn() });

    render(<UserNav />);

    expect(mockUseApi).not.toHaveBeenCalledWith('/billing/balance');
    expect(document.querySelector('#wallet-chip')).toBeNull();
  });

  it('re-reads the balance when the menu opens from the chip', () => {
    configure({ wallet: WALLET });
    wallet = { label: '257 кредитов', short: '257 кр.' };

    render(<UserNav />);
    fireEvent.click(document.querySelector('#wallet-chip')!);

    expect(mockMutate).toHaveBeenCalled();
  });
});

describe('the theme in the menu', () => {
  it('switches in place: the pick does not close the menu', () => {
    render(<UserNav />);

    const options = Array.from(
      document.querySelectorAll('[data-theme-option]')
    );
    expect(options.map((o) => o.getAttribute('data-theme-option'))).toEqual([
      'light',
      'dark',
      'system'
    ]);
    expect(
      document
        .querySelector('[data-theme-option="system"]')!
        .getAttribute('aria-checked')
    ).toBe('true');

    fireEvent.click(document.querySelector('[data-theme-option="dark"]')!);

    expect(mockSetTheme).toHaveBeenCalledWith('dark');
    // Radix closes a menu on select unless the event is cancelled.
    expect(mockPrevent).toHaveBeenCalled();
  });
});

describe('on a phone', () => {
  it('opens the same rows in a bottom sheet, from the avatar or the chip', () => {
    mockMobile.mockReturnValue(true);
    configure({ account: { enabled: true, title: '' }, wallet: WALLET });
    wallet = { label: '257 кредитов', short: '257 кр.' };

    render(<UserNav />);
    expect(screen.queryByTestId('sheet')).toBeNull();

    fireEvent.click(document.querySelector('#wallet-chip')!);

    expect(screen.getByTestId('sheet')).toBeInTheDocument();
    expect(rows()).toEqual(['account', 'logout']);
    fireEvent.click(document.querySelector('[data-theme-option="light"]')!);
    expect(mockSetTheme).toHaveBeenCalledWith('light');
    expect(screen.getByTestId('sheet')).toBeInTheDocument();
  });
});
