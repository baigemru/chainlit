import { fireEvent, render } from '@testing-library/react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { RecoilRoot } from 'recoil';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  IElementSidebarSlot,
  IElementSidebarState,
  IMessageElement
} from '@chainlit/react-client';

import ElementSideView from '@/components/ElementSideView';
import { ResizablePanelGroup } from '@/components/ui/resizable';

import ru from '../../backend/chainlit/translations/ru.json';
import { purchase } from './artifactsFixture';

/**
 * The pinned registry tab (`__artifacts`): the one slot with no elements.
 *
 * Three promises, each one a place the panel used to do the opposite: the
 * tab is drawn from the artifact tree rather than from elements, it has no
 * "×", and it is the last tab even when a frame -- or the client's own
 * optimistic preview -- names it earlier.
 */

const REGISTRY = '__artifacts';

const mockIsMobile = vi.fn();
vi.mock('@/hooks/use-mobile', () => ({
  useIsMobile: () => mockIsMobile()
}));

vi.mock('@/components/Elements', () => ({
  Element: ({ element }: { element: IMessageElement }) => (
    <div data-element-id={element.id}>{element.name}</div>
  )
}));

const mockDispatch = vi.fn();
const mockSelect = vi.fn();
const mockOpen = vi.fn();
let state: IElementSidebarState;

vi.mock('@chainlit/react-client', async (importOriginal) => {
  // The real tree builder, so the registry draws what it would in the app.
  const { buildArtifactTree } =
    await importOriginal<typeof import('@chainlit/react-client')>();
  return {
    ...(await vi.importActual<
      typeof import('../../libs/react-client/src/state')
    >('../../libs/react-client/src/state')),
    ...(await vi.importActual<
      typeof import('../../libs/react-client/src/utils/message')
    >('../../libs/react-client/src/utils/message')),
    useElementSidebar: () => ({ state, dispatch: mockDispatch }),
    useFreshSlots: () => new Set(),
    useArtifacts: () => {
      const artifacts = purchase();
      return {
        state: artifacts,
        address: artifacts.active,
        tree: buildArtifactTree(artifacts),
        select: mockSelect,
        open: mockOpen
      };
    }
  };
});

const slot = (
  id: string,
  over: Partial<IElementSidebarSlot> = {}
): IElementSidebarSlot => ({
  id,
  title: id,
  elements: [
    {
      id: `${id}-el`,
      name: id,
      type: 'text',
      display: 'side'
    } as IMessageElement
  ],
  closable: true,
  canvas: false,
  ...over
});

const registry = (): IElementSidebarSlot =>
  slot(REGISTRY, { title: '', elements: [], closable: false });

const mount = () =>
  render(
    <ResizablePanelGroup direction="horizontal">
      <ElementSideView />
    </ResizablePanelGroup>,
    { wrapper: RecoilRoot }
  );

const tabs = () =>
  Array.from(document.querySelectorAll('[data-slot-tab]')).map((el) =>
    el.getAttribute('data-slot-tab')
  );

beforeEach(() => {
  vi.clearAllMocks();
  mockIsMobile.mockReturnValue(false);
  state = {
    slots: [slot('cards'), registry()],
    active: REGISTRY,
    visible: true,
    rev: 1
  };
});

describe('the pinned registry tab', () => {
  it('draws the registry from the tree, not from elements', () => {
    mount();
    const body = document.querySelector(`[data-slot-id="${REGISTRY}"]`)!;
    expect(body.querySelector('[data-artifact-row="A1"]')).not.toBeNull();
  });

  it('is titled from the catalog, since the wire carries no title', () => {
    mount();
    const pill = document.querySelector(`[data-slot-tab="${REGISTRY}"]`)!;
    expect(pill.textContent).toContain('Everything in this chat');
  });

  it('has no close button', () => {
    mount();
    expect(document.querySelector('[data-close-slot="cards"]')).not.toBeNull();
    expect(
      document.querySelector(`[data-close-slot="${REGISTRY}"]`)
    ).toBeNull();
  });

  it('is the last tab even when the frame names it first', () => {
    // The client's optimistic preview appends at the end; until the
    // server's answer lands the atom can hold the registry anywhere.
    state = { ...state, slots: [registry(), slot('cards'), slot('preview')] };
    mount();
    expect(tabs()).toEqual(['cards', 'preview', REGISTRY]);
  });

  it('a row chooses and its arrow opens, through useArtifacts', () => {
    mount();
    const body = document.querySelector(`[data-slot-id="${REGISTRY}"]`)!;
    fireEvent.click(body.querySelector('[data-artifact-select="A1"]')!);
    expect(mockSelect).toHaveBeenCalledWith('T1', 'A1');
    fireEvent.click(body.querySelector('[data-artifact-open="A1"]')!);
    expect(mockOpen).toHaveBeenCalledWith('A1');
    // Never a panel op of its own: the panel half is useArtifacts'.
    expect(mockDispatch).not.toHaveBeenCalled();
  });

  it('as the only slot, it heads the panel by its catalog title', () => {
    state = { slots: [registry()], active: REGISTRY, visible: true, rev: 1 };
    mount();
    expect(document.querySelector('#side-view-title')!.textContent).toContain(
      'Everything in this chat'
    );
    expect(document.querySelector('[data-close-slot]')).toBeNull();
  });
});

// Last, because it initialises i18n for the rest of the file: the cases
// above read the component's English default, which a key misspelt in the
// component -- or missing from `ru.json` -- would leave green.
describe('the pinned registry tab, in the Russian catalog', () => {
  beforeAll(async () => {
    await i18n.use(initReactI18next).init({
      lng: 'ru',
      fallbackLng: false,
      resources: { ru: { translation: ru } }
    });
  });

  it('is titled «Всё в этом чате»', () => {
    mount();
    const pill = document.querySelector(`[data-slot-tab="${REGISTRY}"]`)!;
    expect(pill.textContent).toBe('Всё в этом чате');
  });
});
