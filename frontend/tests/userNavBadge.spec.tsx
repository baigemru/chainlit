import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import UserNav from '@/components/header/UserNav';

/**
 * The badge the server pushes, on the avatar and in the menu.
 *
 * `accountBadgeState` is a projection of `account.badge`, and `undefined`
 * means the application registered no badge hook — so nothing renders. The
 * count is whatever the hook said: the client never invents a zero, and
 * opening the page does not blank it.
 */

const mockBadge = vi.fn();
const mockNavigate = vi.fn();
const mockSetTheme = vi.fn();
const mockPrevent = vi.fn();
const mockMobile = vi.fn(() => false);

vi.mock('@chainlit/react-client', () => ({
  useAuth: () => ({
    user: { id: 'u-1', identifier: 'someone@example.com' },
    logout: vi.fn()
  }),
  useConfig: () => ({
    config: { ui: { account: { enabled: true, title: '' } }, chatProfiles: [] }
  }),
  // Handed straight to `useRecoilValue`, which is answered below; a real
  // atom would buy nothing but a RecoilRoot to hold it.
  useApi: () => ({ data: undefined, mutate: vi.fn() }),
  accountBadgeState: { key: 'AccountBadge' }
}));

vi.mock('recoil', () => ({
  useRecoilValue: () => mockBadge()
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => ({ pathname: '/thread/t1', search: '', hash: '' }),
  useInRouterContext: () => true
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

const dot = () => screen.queryByLabelText('account.badge.aria');

beforeEach(() => {
  vi.clearAllMocks();
  mockBadge.mockReturnValue(undefined);
});

describe('the account badge in the user menu', () => {
  it('shows nothing until the server has said something', () => {
    render(<UserNav />);

    expect(dot()).not.toBeInTheDocument();
    expect(screen.queryByText('3')).not.toBeInTheDocument();
  });

  it('shows nothing for a count of zero', () => {
    // Nothing unseen is not a notification; the dot would be a lie and the
    // "0" beside the row would be noise.
    mockBadge.mockReturnValue(0);

    render(<UserNav />);

    expect(dot()).not.toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('marks the avatar and counts on the row', () => {
    mockBadge.mockReturnValue(3);

    render(<UserNav />);

    // The menu is closed most of the time, so the dot is what carries the
    // news; the number belongs beside the destination it is about.
    expect(dot()).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
  });

  it('counts on the row in the phone overflow menu too', () => {
    mockBadge.mockReturnValue(12);

    render(<UserNav collapsed />);

    // No avatar to mark when the rows are rendered into the header's own
    // menu -- the count is the whole signal there.
    expect(screen.getByText('12')).toBeInTheDocument();
    expect(dot()).not.toBeInTheDocument();
  });
});
