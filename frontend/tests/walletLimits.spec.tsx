import { fireEvent, render, screen } from '@testing-library/react';
import { createContext, useContext } from 'react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { IJsonSchema } from '@chainlit/react-client';

import UserNav from '@/components/header/UserNav';

/**
 * The header's credits chip opens «Лимиты»: the account sections the
 * application named in `[UI.wallet] sections`, drawn by the account's own
 * form from the account's own page (`GET /project/account?tab=<first>`) --
 * a popover under the chip, a bottom sheet on a phone. Without the key the
 * chip stays a second way into the user menu.
 */

const mockUseAuth = vi.fn();
const mockUseConfig = vi.fn();
const mockUseApi = vi.fn();
const mockMobile = vi.fn();
const mockPost = vi.fn();
const mockHandoff = vi.fn();

vi.mock('@chainlit/react-client', async () => {
  const { createContext: make } = await import('react');
  return {
    useAuth: () => mockUseAuth(),
    useConfig: () => mockUseConfig(),
    useApi: (key: string | null, options?: unknown) => mockUseApi(key, options),
    accountBadgeState: { key: 'AccountBadge' },
    ChainlitContext: make({
      post: (...args: unknown[]) => mockPost(...args)
    }),
    cloneClient: (client: object) => ({ ...client })
  };
});

vi.mock('recoil', () => ({
  useRecoilValue: () => undefined,
  useSetRecoilState: () => vi.fn()
}));

vi.mock('@/hooks/useSessionHandoff', () => ({
  useSessionHandoff: () => mockHandoff
}));

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));

vi.mock('@/components/i18n/Translator', () => ({
  default: ({ path }: { path: string }) => <span>{path}</span>,
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) =>
      options ? `${key}(${options.left}/${options.total})` : key
  })
}));

vi.mock('@/components/ThemeProvider', () => ({
  useTheme: () => ({ theme: 'system', setTheme: vi.fn() })
}));

vi.mock('@/hooks/use-mobile', () => ({
  useIsMobile: () => mockMobile()
}));

// A runtime element is the application's code; here only its place counts.
vi.mock('@/components/AppElement', () => ({
  default: ({ name }: { name: string }) => (
    <div data-testid={`element-${name}`} />
  )
}));

// Radix menus, popovers and sheets portal on pointer events and want a
// `ResizeObserver`. Stand-ins that keep the one thing under test: what is
// open, and what is inside it.
const Open = createContext<{
  open: boolean;
  set?: (open: boolean) => void;
}>({ open: false });

const { ItemSlot, itemClasses } = await vi.hoisted(async () => {
  const slot = await vi.importActual<any>('@radix-ui/react-slot');
  const utils = await vi.importActual<any>('@/lib/utils');
  return { ItemSlot: slot.Slot, itemClasses: utils.cn };
});

vi.mock('@/components/ui/dropdown-menu', () => ({
  DropdownMenu: ({ children, open, onOpenChange }: any) => (
    <Open.Provider value={{ open, set: onOpenChange }}>
      {children}
    </Open.Provider>
  ),
  DropdownMenuTrigger: ({ children }: any) => {
    const { set } = useContext(Open);
    return <div onClick={() => set?.(true)}>{children}</div>;
  },
  DropdownMenuContent: ({ children }: any) =>
    useContext(Open).open ? <div data-testid="menu">{children}</div> : null,
  DropdownMenuSeparator: () => <hr />,
  // `asChild` the way radix does it: the item's classes, its own base first,
  // go down through a Slot onto the child, where the child merges them.
  DropdownMenuItem: ({
    children,
    onSelect,
    asChild,
    className,
    ...rest
  }: any) =>
    asChild ? (
      <ItemSlot
        data-menu-item=""
        className={itemClasses('px-2 py-2.5 rounded-sm', className)}
        {...rest}
      >
        {children}
      </ItemSlot>
    ) : (
      <div {...rest} onClick={() => onSelect?.()}>
        {children}
      </div>
    )
}));

vi.mock('@/components/ui/popover', () => ({
  Popover: ({ children, open, onOpenChange }: any) => (
    <Open.Provider value={{ open, set: onOpenChange }}>
      {children}
    </Open.Provider>
  ),
  PopoverTrigger: ({ children }: any) => {
    const { open, set } = useContext(Open);
    return <div onClick={() => set?.(!open)}>{children}</div>;
  },
  PopoverContent: ({ children }: any) =>
    useContext(Open).open ? <div data-testid="popover">{children}</div> : null
}));

vi.mock('@/components/ui/sheet', () => ({
  Sheet: ({ children, open }: any) =>
    open ? <div data-testid="sheet">{children}</div> : null,
  SheetContent: ({ children }: any) => <div>{children}</div>,
  SheetTitle: ({ children }: any) => <h2>{children}</h2>,
  SheetDescription: () => null
}));

/** `msgspec.json.schema` of the two sections the chip shows, and one it does not. */
const SCHEMA: IJsonSchema = {
  $ref: '#/$defs/Account',
  $defs: {
    Account: {
      title: 'Account',
      type: 'object',
      properties: {
        profile: {
          title: 'Профиль',
          'x-group': 'Личный кабинет',
          $ref: '#/$defs/Profile'
        },
        money: {
          title: 'Баланс и пополнение',
          'x-group': 'Личный кабинет',
          $ref: '#/$defs/Money'
        },
        plan: {
          title: 'Тариф',
          'x-group': 'Личный кабинет',
          $ref: '#/$defs/Plan'
        }
      },
      required: []
    },
    Profile: {
      title: 'Profile',
      type: 'object',
      properties: { name: { title: 'Имя', type: 'string', default: '' } },
      required: []
    },
    Money: {
      title: 'Money',
      type: 'object',
      properties: {
        topup: {
          readOnly: true,
          'x-widget': 'element',
          'x-element': 'TopUp',
          type: 'string',
          default: ''
        }
      },
      required: []
    },
    Plan: {
      title: 'Plan',
      type: 'object',
      'x-actions': [
        { name: 'change_plan', label: 'Сменить тариф', variant: 'primary' }
      ],
      properties: {
        name: {
          readOnly: true,
          'x-widget': 'markdown',
          type: 'string',
          default: ''
        },
        quotas: {
          title: 'Осталось в этом периоде',
          readOnly: true,
          'x-widget': 'quota',
          type: 'array',
          items: { $ref: '#/$defs/QuotaRow' },
          default: []
        }
      },
      required: []
    },
    QuotaRow: {
      title: 'QuotaRow',
      type: 'object',
      properties: {
        label: { type: 'string', default: '' },
        left: { anyOf: [{ type: 'integer' }, { type: 'null' }] },
        total: { anyOf: [{ type: 'integer' }, { type: 'null' }] },
        text: { type: 'string', default: '' },
        note: { type: 'string', default: '' },
        badge: { type: 'string', default: '' }
      },
      required: []
    }
  }
};

const PAGE = {
  schema: SCHEMA,
  values: {
    profile: { name: 'B1' },
    money: { topup: '' },
    plan: {
      name: '**Free**',
      quotas: [
        {
          label: 'Быстрые поиски',
          left: 1,
          total: 2,
          text: '',
          note: '',
          badge: ''
        }
      ]
    }
  },
  readonly: false
};

const WALLET = {
  label_url: '/billing/balance',
  refresh_interval: 60,
  topup_url: '/billing/buy',
  topup_target: '_blank',
  topup_label: ''
};

const someone = { id: 'u-1', identifier: 'b1@x', display_name: 'B1' };

let where = '';
function Probe() {
  const location = useLocation();
  where = `${location.pathname}${location.hash}`;
  return null;
}

const configure = (wallet: Record<string, unknown>, account = true) =>
  mockUseConfig.mockReturnValue({
    config: {
      ui: {
        wallet,
        account: account ? { enabled: true, title: '', schema: SCHEMA } : null
      },
      chatProfiles: []
    }
  });

const mount = (at = '/thread/t1') =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <UserNav />
      <Probe />
    </MemoryRouter>
  );

const chip = () => document.querySelector<HTMLElement>('#wallet-chip')!;
const limits = () => document.querySelector('[data-wallet-limits]');

const walletMutate = vi.fn();
let accountAnswer: Record<string, unknown> = {};

beforeEach(() => {
  vi.clearAllMocks();
  accountAnswer = { data: PAGE, isLoading: false, mutate: vi.fn() };
  where = '';
  mockMobile.mockReturnValue(false);
  mockUseAuth.mockReturnValue({ user: someone, logout: vi.fn() });
  mockUseApi.mockImplementation((key: string | null) => {
    if (key === '/billing/balance')
      return {
        data: {
          label: '112 кредитов',
          short: '112 кр.',
          plan: 'Free · 0 из 2 поисков',
          plan_url: '/account/plan'
        },
        mutate: walletMutate
      };
    if (key?.startsWith('/project/account')) return accountAnswer;
    return { data: undefined, mutate: vi.fn() };
  });
});

describe('the credits chip with [UI.wallet] sections', () => {
  it('opens «Лимиты» under the chip, not the user menu', () => {
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount();

    fireEvent.click(chip());

    expect(screen.getByTestId('popover')).toBeInTheDocument();
    expect(screen.queryByTestId('menu')).toBeNull();
    expect(limits()).not.toBeNull();
    expect(screen.getByText('account.limits.title')).toBeInTheDocument();
  });

  it('draws the named sections in their order with the account form', () => {
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount();
    fireEvent.click(chip());

    const titles = Array.from(
      document.querySelectorAll('[data-wallet-section]')
    ).map((el) => el.getAttribute('data-wallet-section'));
    expect(titles).toEqual(['plan', 'money']);
    expect(screen.getByText('Тариф')).toBeInTheDocument();
    // The quota bars are the account's own widget.
    expect(screen.getByText('Быстрые поиски')).toBeInTheDocument();
    expect(screen.getByText('account.quota.of(1/2)')).toBeInTheDocument();
    expect(screen.getByTestId('element-TopUp')).toBeInTheDocument();
    // Nothing the application did not name.
    expect(screen.queryByText('Имя')).toBeNull();
  });

  it('reads the account page the cabinet reads, opened on the first section', () => {
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount();
    const asked = () => mockUseApi.mock.calls.map(([key]) => key);
    expect(asked()).not.toContainEqual(
      expect.stringMatching(/^\/project\/account/)
    );

    fireEvent.click(chip());

    // The cabinet's own read, without a re-read on every focus of the window.
    expect(mockUseApi).toHaveBeenCalledWith(
      '/project/account?tab=plan',
      expect.objectContaining({ revalidateOnFocus: false })
    );
  });

  it('leads from a section to its place in the cabinet and closes', () => {
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount();
    fireEvent.click(chip());

    const open = document.querySelector<HTMLElement>(
      '[data-wallet-section="plan"] [data-wallet-open]'
    )!;
    expect(open.textContent).toContain('account.limits.open');
    fireEvent.click(open);

    expect(where).toBe('/thread/t1#account/plan');
    expect(screen.queryByTestId('popover')).toBeNull();
  });

  it('skips a name the account does not have', () => {
    configure({ ...WALLET, sections: ['gone', 'plan'] });
    mount();
    fireEvent.click(chip());

    expect(
      Array.from(document.querySelectorAll('[data-wallet-section]')).map((el) =>
        el.getAttribute('data-wallet-section')
      )
    ).toEqual(['plan']);
    expect(mockUseApi).toHaveBeenCalledWith(
      '/project/account?tab=plan',
      expect.anything()
    );
  });

  it('opens a bottom sheet on a phone', () => {
    mockMobile.mockReturnValue(true);
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount();

    fireEvent.click(chip());

    expect(screen.getByTestId('sheet')).toBeInTheDocument();
    expect(limits()).not.toBeNull();
    expect(document.querySelector('[data-user-menu]')).toBeNull();
  });
});

describe('the balance lives in «Лимиты» when the chip has sections', () => {
  it('opens with the balance block and its top-up, above the sections', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());

    const box = limits()!;
    const balance = box.querySelector('[data-user-menu-wallet]')!;
    const section = box.querySelector('[data-wallet-section="plan"]')!;
    expect(balance).not.toBeNull();
    expect(
      balance.compareDocumentPosition(section) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(balance.textContent).toContain('112 кредитов');
    const topup = balance.querySelector<HTMLAnchorElement>(
      '[data-user-menu-topup]'
    )!;
    expect(topup.getAttribute('href')).toBe('/billing/buy');
    // The button keeps its own padding: nothing around it may strip it.
    expect(topup.className).toMatch(/\bpx-3\b/);
    expect(topup.className).not.toMatch(/\bp-0\b/);
  });

  it('closes when the top-up is followed', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    fireEvent.click(document.querySelector('[data-user-menu-topup]')!);
    expect(screen.queryByTestId('popover')).toBeNull();
  });

  it('takes the balance and the plan row out of the avatar menu', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(document.querySelector('#user-nav-button')!);

    const menu = screen.getByTestId('menu');
    expect(menu.querySelector('[data-user-menu]')).not.toBeNull();
    expect(menu.querySelector('[data-user-menu-wallet]')).toBeNull();
    expect(menu.querySelector('[data-user-menu-row="plan"]')).toBeNull();
  });

  it('leaves both in the avatar menu when no sections are named', () => {
    configure(WALLET);
    mount();
    fireEvent.click(document.querySelector('#user-nav-button')!);

    const menu = screen.getByTestId('menu');
    expect(menu.querySelector('[data-user-menu-wallet]')).not.toBeNull();
    expect(menu.querySelector('[data-user-menu-row="plan"]')).not.toBeNull();
  });

  it('keeps the top-up a menu item in the avatar menu, its padding kept', () => {
    configure(WALLET);
    mount();
    fireEvent.click(document.querySelector('#user-nav-button')!);
    const topup = screen
      .getByTestId('menu')
      .querySelector<HTMLAnchorElement>('[data-user-menu-topup]')!;
    // Reachable by the arrow keys like every other row of the menu …
    expect(topup.hasAttribute('data-menu-item')).toBe(true);
    // … and still a button: the item's own px-2 / p-0 must not win.
    expect(topup.className).toMatch(/\bpx-3\b/);
    expect(topup.className).not.toMatch(/\bpx-2\b|\bp-0\b/);
    // A link, not a row of text: the pointer the rest of the buttons show.
    expect(topup.className).toMatch(/\bcursor-pointer\b/);
    expect(topup.className).not.toMatch(/\bcursor-default\b/);
  });

  it('leads the top-up to the cabinet layer in the same window', () => {
    configure({
      ...WALLET,
      topup_url: '#account/money',
      topup_target: '_self',
      sections: ['plan']
    });
    mount();
    fireEvent.click(chip());
    const topup = limits()!.querySelector<HTMLAnchorElement>(
      '[data-user-menu-topup]'
    )!;
    // A plain link: the layer's own click interception opens it (tested
    // with the layer); here only the address, the window and the close.
    expect(topup.getAttribute('href')).toBe('#account/money');
    expect(topup.getAttribute('target')).toBe('_self');
    fireEvent.click(topup);
    expect(screen.queryByTestId('popover')).toBeNull();
  });

  it('keeps the top-up a plain button in «Лимиты»', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    const topup = limits()!.querySelector('[data-user-menu-topup]')!;
    expect(topup.hasAttribute('data-menu-item')).toBe(false);
  });

  it('keeps the balance and the plan row in the collapsed header menu', () => {
    configure({ ...WALLET, sections: ['plan'] });
    render(
      <MemoryRouter initialEntries={['/thread/t1']}>
        <UserNav collapsed />
      </MemoryRouter>
    );
    // The collapsed header has no chip: the overflow menu is the only way.
    expect(document.querySelector('[data-user-menu-wallet]')).not.toBeNull();
    expect(
      document.querySelector('[data-user-menu-row="plan"]')
    ).not.toBeNull();
  });

  it('draws one balance block, the same in both places', () => {
    configure(WALLET);
    const { unmount } = mount();
    fireEvent.click(document.querySelector('#user-nav-button')!);
    // The top-up differs on purpose (a menu item in the menu); the rest of
    // the block is the one drawing.
    const block = () => {
      const copy = document
        .querySelector('[data-user-menu-wallet]')!
        .cloneNode(true) as HTMLElement;
      copy.querySelector('[data-user-menu-topup]')!.remove();
      return copy.outerHTML;
    };
    const inMenu = block();
    unmount();

    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(block()).toBe(inMenu);
  });
});

describe('«Лимиты» as a glance', () => {
  it('re-reads the balance when it opens', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(walletMutate).toHaveBeenCalled();
  });

  it('is read-only: a field there cannot be edited, nor saved by Enter', () => {
    configure({ ...WALLET, sections: ['profile'] });
    mount();
    fireEvent.click(chip());

    const input = screen.getByLabelText('Имя') as HTMLInputElement;
    expect(input).toBeDisabled();
  });

  it('holds the place while the page loads', () => {
    accountAnswer = { data: undefined, isLoading: true, mutate: vi.fn() };
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(limits()).not.toBeNull();
    expect(document.querySelector('[data-wallet-section]')).toBeNull();
  });

  it("shows the server's own words when the read fails", () => {
    accountAnswer = {
      data: undefined,
      error: { status: 500, detail: 'Кабинет недоступен' },
      isLoading: false,
      mutate: vi.fn()
    };
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(screen.getByText('Кабинет недоступен')).toBeInTheDocument();
  });

  it('keeps the page it has when a re-read fails', () => {
    accountAnswer = {
      data: PAGE,
      error: { status: 500, detail: 'Кабинет недоступен' },
      isLoading: false,
      mutate: vi.fn()
    };
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(screen.getByText('Быстрые поиски')).toBeInTheDocument();
    expect(screen.queryByText('Кабинет недоступен')).toBeNull();
  });

  it("leaves the section's header buttons out: the cabinet has them", () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    // The section declares «Сменить тариф» (x-actions); «Лимиты» are a
    // glance, and its buttons eat the room the numbers need.
    expect(screen.queryByRole('button', { name: 'Сменить тариф' })).toBeNull();
    expect(mockPost).not.toHaveBeenCalled();
  });

  it('makes the whole title row the way into the cabinet', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    const row = document.querySelector<HTMLElement>(
      '[data-wallet-section="plan"] [data-wallet-open]'
    )!;
    // One control holding the title and «Открыть в кабинете».
    expect(row.textContent).toContain('Тариф');
    expect(row.textContent).toContain('account.limits.open');
    fireEvent.click(screen.getByText('Тариф'));
    expect(screen.queryByTestId('popover')).toBeNull();
    expect(where).toBe('/thread/t1#account/plan');
  });

  it('closes on a link inside it that moves the address', () => {
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    fireEvent.click(
      document.querySelector<HTMLElement>(
        '[data-wallet-section="plan"] [data-wallet-open]'
      )!
    );
    expect(screen.queryByTestId('popover')).toBeNull();
  });

  it('says the account is not configured on a 404, as the cabinet does', () => {
    accountAnswer = {
      data: undefined,
      error: { status: 404, message: 'Not Found' },
      isLoading: false,
      mutate: vi.fn()
    };
    configure({ ...WALLET, sections: ['plan'] });
    mount();
    fireEvent.click(chip());
    expect(screen.getByText('account.notConfigured')).toBeInTheDocument();
  });

  it('under the open cabinet goes to the first section there instead', () => {
    configure({ ...WALLET, sections: ['plan', 'money'] });
    mount('/thread/t1#account/profile');

    fireEvent.click(chip());

    expect(screen.queryByTestId('popover')).toBeNull();
    expect(where).toBe('/thread/t1#account/plan');
  });
});

describe('the credits chip without sections', () => {
  it('opens the menu when no name is one the account has', () => {
    configure({ ...WALLET, sections: ['gone', 'also-gone'] });
    mount();
    fireEvent.click(chip());
    expect(screen.getByTestId('menu')).toBeInTheDocument();
    expect(limits()).toBeNull();
  });

  it('opens the menu when the account is declared but switched off', () => {
    mockUseConfig.mockReturnValue({
      config: {
        ui: {
          wallet: { ...WALLET, sections: ['plan'] },
          account: { enabled: false, title: '', schema: SCHEMA }
        },
        chatProfiles: []
      }
    });
    mount();
    fireEvent.click(chip());
    expect(screen.getByTestId('menu')).toBeInTheDocument();
  });

  it('skips a section marked x-soon', () => {
    const soon = structuredClone(SCHEMA) as any;
    soon.$defs.Account.properties.money['x-soon'] = true;
    mockUseConfig.mockReturnValue({
      config: {
        ui: {
          wallet: { ...WALLET, sections: ['money', 'plan'] },
          account: { enabled: true, title: '', schema: soon }
        },
        chatProfiles: []
      }
    });
    mount();
    fireEvent.click(chip());
    expect(
      Array.from(document.querySelectorAll('[data-wallet-section]')).map((el) =>
        el.getAttribute('data-wallet-section')
      )
    ).toEqual(['plan']);
  });

  it('still opens the user menu', () => {
    configure(WALLET);
    mount();

    fireEvent.click(chip());

    expect(screen.getByTestId('menu')).toBeInTheDocument();
    expect(limits()).toBeNull();
  });

  it('opens the menu when the account is off, sections or not', () => {
    configure({ ...WALLET, sections: ['plan'] }, false);
    mount();

    fireEvent.click(chip());

    expect(screen.getByTestId('menu')).toBeInTheDocument();
    expect(limits()).toBeNull();
  });
});
