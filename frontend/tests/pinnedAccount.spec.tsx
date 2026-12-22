import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { IJsonSchema } from '@chainlit/react-client';

import PinnedAccount from '@/components/LeftSidebar/PinnedAccount';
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

vi.mock('@chainlit/react-client', () => ({
  useConfig: () => mockUseConfig(),
  useAuth: () => mockUseAuth()
}));

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));

// Desktop width: on a phone `Sidebar` is a Radix sheet, and this block is the
// same rows either way.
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

const mount = (at = '/') =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <SidebarProvider>
        <PinnedAccount />
      </SidebarProvider>
    </MemoryRouter>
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

  it('sends each row to its page of the account', () => {
    mount();

    expect(rows().map((row) => row.getAttribute('href'))).toEqual([
      '/account/items',
      '/account/feed'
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
    mount('/account/feed');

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
    mount('/account/reports');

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
