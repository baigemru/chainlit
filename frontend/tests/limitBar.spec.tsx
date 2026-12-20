import { fireEvent, render as renderBase } from '@testing-library/react';
import i18n from 'i18next';
import { ReactElement } from 'react';
import { initReactI18next } from 'react-i18next';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { RecoilRoot } from 'recoil';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import LimitBar from '@/components/artifacts/LimitBar';

import { purchase } from './artifactsFixture';

const mockState = vi.fn();
const mockClear = vi.fn();
const mockConfig = vi.fn();

vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@chainlit/react-client')>()),
  useArtifacts: () => ({ state: mockState() }),
  useChatInteract: () => ({ clear: mockClear }),
  useConfig: () => mockConfig()
}));

// Where the button lands is the subject of one test; the router says it.
const render = (ui: ReactElement) =>
  renderBase(
    <RecoilRoot>
      <MemoryRouter initialEntries={['/thread/t-1']}>
        <Routes>
          <Route path="/thread/:id" element={ui} />
          <Route path="/" element={<p id="home">home</p>} />
        </Routes>
      </MemoryRouter>
    </RecoilRoot>
  );

const bar = () => document.querySelector('#artifact-limit-bar');
const searches = (used: number, max?: number) => {
  const state = purchase();
  return {
    ...state,
    limits: {
      ...state.limits!,
      searches: max === undefined ? { used } : { used, max }
    }
  };
};

beforeAll(async () => {
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  mockConfig.mockReturnValue({ config: {} });
});

describe('LimitBar', () => {
  it('is not there below the limit', () => {
    mockState.mockReturnValue(searches(5, 6));

    render(<LimitBar />);

    expect(bar()).toBeNull();
  });

  it('is not there when searches have no ceiling, or nothing has limits', () => {
    mockState.mockReturnValue(searches(40));
    const { unmount } = render(<LimitBar />);
    expect(bar()).toBeNull();
    unmount();

    mockState.mockReturnValue({ ...purchase(), limits: null });
    render(<LimitBar />);
    expect(bar()).toBeNull();
  });

  it('says the limit at it, and past a ceiling lowered after the fact', () => {
    mockState.mockReturnValue(searches(6, 6));
    const { unmount } = render(<LimitBar />);
    expect(bar()!.textContent).toContain(
      'Searches 6 of 6 · no more searches in this chat'
    );
    unmount();

    mockState.mockReturnValue(searches(6, 4));
    render(<LimitBar />);
    expect(bar()!.textContent).toContain('Searches 6 of 4');
  });

  it('starts a new chat at once, on the default profile, and goes home', () => {
    mockState.mockReturnValue(searches(6, 6));
    mockConfig.mockReturnValue({
      config: {
        chatProfiles: [
          { name: 'Search', markdown_description: '', default: true }
        ]
      }
    });

    render(<LimitBar />);
    fireEvent.click(document.querySelector('#artifact-limit-new-chat')!);

    // No dialog in between: the old chat stays in the history.
    expect(document.querySelector('#new-chat-dialog')).toBeNull();
    expect(mockClear).toHaveBeenCalledWith({ chatProfile: 'Search' });
    expect(document.querySelector('#home')).not.toBeNull();
  });
});
