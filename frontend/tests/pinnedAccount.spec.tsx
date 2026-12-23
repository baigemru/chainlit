import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { RecoilRoot } from 'recoil';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { type IJsonSchema, accountBadgeState } from '@chainlit/react-client';

import PanelSettings from '@/components/LeftSidebar/PanelSettings';
import PinnedAccount from '@/components/LeftSidebar/PinnedAccount';
import { arrange, toStore } from '@/components/LeftSidebar/usePinnedSections';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';
import { SidebarProvider } from '@/components/ui/sidebar';

/**
 * The pinned account sections, as rows above the chat history.
 *
 * What the block owns is a claim about the schema and the address: which
 * sections asked to be here, in which order, where each row leads, and which
 * one the address has open. The router is real — `Link` and `useMatch` are
 * the subject, not a dependency — and
 * so is `resolveForm`; only the config, the user and the icon font are stood
 * in for.
 */

const mockUseConfig = vi.fn();
const mockUseAuth = vi.fn();
const mockUseApi = vi.fn();

const badge = vi.hoisted(() => ({ count: undefined as number | undefined }));

vi.mock('@chainlit/react-client', async () => {
  const { createContext } = await import('react');
  const { atom } = await import('recoil');
  return {
    ChainlitContext: createContext({}),
    accountBadgeState: atom<number | undefined>({
      key: 'test-account-badge',
      default: undefined
    }),
    useConfig: () => mockUseConfig(),
    useAuth: () => mockUseAuth(),
    useApi: (path: string | null) => mockUseApi(path)
  };
});

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));

// Desktop width: on a phone `Sidebar` is a Radix sheet, and this block is the
// same rows either way.
vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({ t: (key: string) => key })
}));

vi.mock('@/hooks/use-mobile', () => ({
  useIsMobile: () => false
}));

// The name asked for is the assertion; a real lucide `<svg>` would only let
// the test check that *an* icon rendered.
vi.mock('@/components/Icon', () => ({
  default: ({ name }: { name: string }) => (
    <span data-testid="icon" data-name={name} />
  )
}));

const section = (title: string, extra: Record<string, unknown> = {}) => ({
  title,
  'x-group': 'Моё',
  ...extra,
  $ref: '#/$defs/Leaf'
});

/** Two pinned sections around one that never asked. */
const SCHEMA = {
  $ref: '#/$defs/Account',
  $defs: {
    Account: {
      title: 'Account',
      type: 'object',
      properties: {
        items: section('Мои товары', { 'x-pinned': true, 'x-icon': 'package' }),
        reports: section('Отчёты'),
        feed: section('Лента', { 'x-pinned': true })
      },
      required: []
    },
    Leaf: {
      title: 'Leaf',
      type: 'object',
      properties: { note: { title: 'Заметка', type: 'string', default: '' } },
      required: []
    }
  }
} as IJsonSchema;

const someone = { id: 'u-1', identifier: 'someone@example.com' };

const configure = (account?: Record<string, unknown>) =>
  mockUseConfig.mockReturnValue({ config: { ui: { account }, features: {} } });

const mount = (at = '/', onCustomize?: () => void) =>
  render(
    <RecoilRoot
      initializeState={({ set }) =>
        set(accountBadgeState as never, badge.count as never)
      }
    >
      <MemoryRouter initialEntries={[at]}>
        <SidebarProvider>
          <PinnedAccount onCustomize={onCustomize} />
        </SidebarProvider>
      </MemoryRouter>
    </RecoilRoot>
  );

const rows = () => screen.queryAllByRole('link');

/**
 * `SidebarProvider`'s own wrapper is always in the container, so "nothing"
 * is the wrapper standing empty — which is also the claim that matters: no
 * group, and so none of the group's padding between the header and the
 * history.
 */
const nothing = (container: HTMLElement) =>
  expect(container.firstElementChild).toBeEmptyDOMElement();

beforeEach(() => {
  vi.clearAllMocks();
  mockUseAuth.mockReturnValue({ user: someone });
  mockUseApi.mockReturnValue({ data: undefined, mutate: vi.fn() });
  badge.count = undefined;
  configure({ enabled: true, title: '', schema: SCHEMA });
});

describe('the pinned account sections', () => {
  it('draws one row per pinned section, in the schema order', () => {
    const { container } = mount();

    // `reports` declared no `x-pinned`.
    expect(rows().map((row) => row.textContent)).toEqual([
      'Мои товары',
      'Лента'
    ]);
    expect(container.querySelector('[data-sidebar="group"]')).not.toBeNull();
  });

  it('captions the block with the group of its sections, with no rule', () => {
    const { container } = mount();

    expect(screen.getByText('Моё')).toBeInTheDocument();
    expect(container.querySelector('[data-sidebar="separator"]')).toBeNull();
  });

  it('sends each row to its section, as a layer over the page it is on', () => {
    mount('/thread/a');

    expect(rows().map((row) => row.getAttribute('href'))).toEqual([
      '/thread/a#account/items',
      '/thread/a#account/feed'
    ]);
  });

  it('keeps a section marked x-soon as a row that opens nothing', () => {
    configure({
      enabled: true,
      title: '',
      schema: {
        ...SCHEMA,
        $defs: {
          ...SCHEMA.$defs,
          Account: {
            ...SCHEMA.$defs!.Account,
            properties: {
              ...(SCHEMA.$defs!.Account as IJsonSchema).properties,
              trends: section('Тренды', { 'x-pinned': true, 'x-soon': true })
            }
          }
        }
      } as IJsonSchema
    });
    mount();

    expect(rows().map((row) => row.textContent)).toEqual([
      'Мои товары',
      'Лента'
    ]);
    expect(screen.getByText('Тренды')).toBeInTheDocument();
    expect(screen.getByText('account.soon')).toBeInTheDocument();
  });

  it('takes the icon from x-icon and falls back for a section without one', () => {
    mount();

    expect(
      screen
        .getAllByTestId('icon')
        .map((icon) => icon.getAttribute('data-name'))
    ).toEqual(['package', 'settings-2']);
  });

  it('lights the row whose page is open', () => {
    mount('/thread/a#account/feed');

    const buttons = screen.getAllByRole('link');
    expect(buttons.map((row) => row.getAttribute('data-active'))).toEqual([
      'false',
      'true'
    ]);
  });

  it('lights nothing on another address', () => {
    mount('/thread/a');

    expect(
      screen.getAllByRole('link').map((row) => row.getAttribute('data-active'))
    ).toEqual(['false', 'false']);
  });

  it('lights nothing when the open section is not a pinned one', () => {
    mount('/thread/a#account/reports');

    expect(
      screen.getAllByRole('link').map((row) => row.getAttribute('data-active'))
    ).toEqual(['false', 'false']);
  });

  it('renders nothing when the application declared no account page', () => {
    configure(undefined);
    const { container } = mount();

    nothing(container);
  });

  it('renders nothing when the account page is declared but switched off', () => {
    configure({ enabled: false, title: '', schema: SCHEMA });
    const { container } = mount();

    nothing(container);
  });

  it('renders nothing before the schema has arrived', () => {
    // The config of a client running against a server that does not attach
    // the schema yet — and the first paint of one that does.
    configure({ enabled: true, title: '' });
    const { container } = mount();

    nothing(container);
  });

  it('renders nothing for nobody', () => {
    // The sections are the signed-in user's own; the login screen must not
    // offer a way into them.
    mockUseAuth.mockReturnValue({ user: null });
    const { container } = mount();

    nothing(container);
  });

  it('renders nothing when no section asked to be pinned', () => {
    configure({
      enabled: true,
      title: '',
      schema: {
        ...SCHEMA,
        $defs: {
          ...SCHEMA.$defs,
          Account: {
            ...SCHEMA.$defs!.Account,
            properties: { reports: section('Отчёты') }
          }
        }
      }
    });
    const { container } = mount();

    // Not an empty group with its padding: the header sits on the history
    // exactly as it did before this block existed.
    nothing(container);
  });
});

/** The same schema with an `x-panel` field, so the user's layout applies. */
const WITH_PANEL = {
  ...SCHEMA,
  $defs: {
    ...SCHEMA.$defs,
    Account: {
      ...SCHEMA.$defs!.Account,
      properties: {
        ...(SCHEMA.$defs!.Account as IJsonSchema).properties,
        panel: {
          'x-widget': 'hidden',
          'x-panel': true,
          $ref: '#/$defs/Leaf'
        }
      }
    }
  }
} as IJsonSchema;

describe('the user layout of the pinned sections', () => {
  beforeEach(() => {
    configure({ enabled: true, title: '', schema: WITH_PANEL });
  });

  it('asks for the layout only when the schema has an x-panel field', () => {
    mount();
    expect(mockUseApi).toHaveBeenCalledWith('/project/account/panel');

    mockUseApi.mockClear();
    configure({ enabled: true, title: '', schema: SCHEMA });
    mount();
    expect(mockUseApi).not.toHaveBeenCalledWith('/project/account/panel');
  });

  it('orders the panel as saved and folds the rest under «Ещё»', async () => {
    mockUseApi.mockReturnValue({
      data: { order: ['feed'], more: ['items'] },
      mutate: vi.fn()
    });
    mount();

    expect(rows().map((row) => row.textContent)).toEqual(['Лента']);
    const more = screen.getByText('account.panel.more').closest('button')!;
    expect(more).toHaveAttribute('aria-expanded', 'false');
    more.click();
    expect(await screen.findByText('Мои товары')).toBeInTheDocument();
  });

  it('keeps «Ещё» open when its section is the open page', () => {
    mockUseApi.mockReturnValue({
      data: { order: ['feed'], more: ['items'] },
      mutate: vi.fn()
    });
    mount('/thread/a#account/items');

    expect(rows().map((row) => row.textContent)).toEqual([
      'Лента',
      'Мои товары'
    ]);
  });

  it('puts a pinned section the layout does not name at the end of the panel', () => {
    mockUseApi.mockReturnValue({
      data: { order: ['feed'], more: [] },
      mutate: vi.fn()
    });
    mount();

    expect(rows().map((row) => row.textContent)).toEqual([
      'Лента',
      'Мои товары'
    ]);
  });

  it('offers «Настроить разделы» as an icon on the caption line, not a row', () => {
    const onCustomize = vi.fn();
    mount('/', onCustomize);

    const button = screen.getByLabelText('account.panel.customize');
    expect(button).toHaveAttribute('title', 'account.panel.customize');
    // On the line of the group's caption, beside its text.
    expect(button.closest('[data-sidebar="group-label"]')).not.toBeNull();
    expect(button.closest('li')).toBeNull();
    button.click();
    expect(onCustomize).toHaveBeenCalledOnce();
  });

  it('offers no editor without an x-panel field', () => {
    configure({ enabled: true, title: '', schema: SCHEMA });
    mount('/', vi.fn());

    expect(screen.queryByLabelText('account.panel.customize')).toBeNull();
  });
});

describe('the badge on a pinned row', () => {
  const withBadge = {
    ...SCHEMA,
    $defs: {
      ...SCHEMA.$defs,
      Account: {
        ...SCHEMA.$defs!.Account,
        properties: {
          ...(SCHEMA.$defs!.Account as IJsonSchema).properties,
          feed: section('Лента', { 'x-pinned': true, 'x-badge': true })
        }
      }
    }
  } as IJsonSchema;

  it('shows the unseen count on the x-badge section only', () => {
    configure({ enabled: true, title: '', schema: withBadge });
    badge.count = 3;
    const { container } = mount();

    const pills = container.querySelectorAll('[data-panel-badge]');
    expect(pills).toHaveLength(1);
    expect(pills[0].textContent).toBe('3');
    expect(pills[0].closest('a')).toHaveAttribute('href', '/#account/feed');
  });

  it('draws nothing when there is nothing unseen', () => {
    configure({ enabled: true, title: '', schema: withBadge });
    badge.count = 0;
    const { container } = mount();

    expect(container.querySelector('[data-panel-badge]')).toBeNull();
  });
});

describe('arrange: a soon section waits under «Ещё»', () => {
  const tab = (name: string, soon = false) =>
    ({ name, title: name, soon }) as unknown as ResolvedTab;
  const names = (tabs: ResolvedTab[]) => tabs.map((t) => t.name);
  const TABS = [tab('feed', true), tab('reports'), tab('trends', true)];

  it('folds every soon section the layout does not name, keeps the ready ones up', () => {
    const { shown, more, auto } = arrange(TABS, { order: [], more: [] });

    expect(names(shown)).toEqual(['reports']);
    expect(names(more)).toEqual(['feed', 'trends']);
    expect([...auto]).toEqual(['feed', 'trends']);
  });

  it('brings a section up by itself once it is ready', () => {
    const ready = [tab('feed'), tab('reports'), tab('trends', true)];
    const { shown, more } = arrange(ready, { order: [], more: [] });

    expect(names(shown)).toEqual(['feed', 'reports']);
    expect(names(more)).toEqual(['trends']);
  });

  it('respects a soon section the user put in the panel', () => {
    const { shown, more } = arrange(TABS, {
      order: ['trends', 'reports'],
      more: []
    });

    expect(names(shown)).toEqual(['trends', 'reports']);
    expect(names(more)).toEqual(['feed']);
  });

  it('does not store the default folding, so a ready section still comes up', () => {
    const { auto } = arrange(TABS, { order: [], more: ['categories'] });

    expect(
      toStore(
        { order: ['reports'], more: ['categories', 'feed', 'trends'] },
        auto
      )
    ).toEqual({ order: ['reports'], more: ['categories'] });
  });

  it('changes nothing without a layout to keep', () => {
    expect(names(arrange(TABS, undefined).shown)).toEqual(names(TABS));
  });
});

/**
 * «Настройки модулей» (`x-place: "panel"`): a page of settings the panel
 * leads to, drawn in the header under «Поиск по чатам» (owner 23.12) and no
 * longer after the pinned sections.
 */
describe('the settings pages placed in the panel', () => {
  /** The pinned sections plus one page of settings with two sections. */
  const WITH_SETTINGS = {
    ...SCHEMA,
    $defs: {
      ...SCHEMA.$defs,
      Account: {
        ...SCHEMA.$defs!.Account,
        properties: {
          ...(SCHEMA.$defs!.Account as IJsonSchema).properties,
          search: {
            ...section('Поиск'),
            'x-group': 'Настройки модулей',
            'x-place': 'panel'
          },
          calc: { ...section('Расчёт'), 'x-group': 'Настройки модулей' }
        }
      }
    }
  } as IJsonSchema;

  const mountSettings = (at = '/') =>
    render(
      <MemoryRouter initialEntries={[at]}>
        <SidebarProvider>
          <PanelSettings />
        </SidebarProvider>
      </MemoryRouter>
    );

  const settingsRow = () =>
    document.querySelector<HTMLAnchorElement>('[data-panel-settings]');

  it('are not a row of the pinned block any more', () => {
    configure({ enabled: true, title: '', schema: WITH_SETTINGS });
    mount();

    expect(document.querySelector('[data-panel-settings]')).toBeNull();
    expect(rows().map((row) => row.textContent)).toEqual([
      'Мои товары',
      'Лента'
    ]);
  });

  it('are one row per page, opening its first section over the page', () => {
    configure({ enabled: true, title: '', schema: WITH_SETTINGS });
    mountSettings('/thread/a');

    expect(settingsRow()!.textContent).toBe('Настройки модулей');
    expect(settingsRow()!.getAttribute('href')).toBe(
      '/thread/a#account/search'
    );
    expect(settingsRow()!.getAttribute('data-active')).toBe('false');
  });

  it('is the active row while one of its sections is open', () => {
    configure({ enabled: true, title: '', schema: WITH_SETTINGS });
    mountSettings('/thread/a#account/calc');

    expect(settingsRow()!.getAttribute('data-active')).toBe('true');
  });

  it('is nothing without such a page, without the account page or a user', () => {
    configure({ enabled: true, title: '', schema: SCHEMA });
    mountSettings();
    expect(settingsRow()).toBeNull();

    document.body.innerHTML = '';
    configure({ enabled: false, title: '', schema: WITH_SETTINGS });
    mountSettings();
    expect(settingsRow()).toBeNull();

    document.body.innerHTML = '';
    configure({ enabled: true, title: '', schema: WITH_SETTINGS });
    mockUseAuth.mockReturnValue({ user: null });
    mountSettings();
    expect(settingsRow()).toBeNull();
  });
});
