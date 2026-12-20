import { fireEvent, render } from '@testing-library/react';
import i18n from 'i18next';
import { useState } from 'react';
import { initReactI18next } from 'react-i18next';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { buildArtifactTree } from '@chainlit/react-client';

import RegistrySheet from '@/components/artifacts/RegistrySheet';

import { polyfillResizeObserver, purchase } from './artifactsFixture';

const mockState = vi.fn();
const mockSelect = vi.fn();
const mockOpen = vi.fn();
const mockMobile = vi.fn();

// What a choice does to the panel (`activate`, and `show` for "open") is
// `useArtifacts`' own and tested with the client; here the subject is which
// of the two a tap asks for, and that the sheet gets out of the way.
vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@chainlit/react-client')>()),
  useArtifacts: () => {
    const state = mockState();
    return {
      state,
      address: state.active,
      tree: buildArtifactTree(state),
      select: mockSelect,
      clear: vi.fn(),
      open: mockOpen
    };
  }
}));

vi.mock('@/hooks/use-mobile', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/use-mobile')>()),
  useIsMobile: () => mockMobile()
}));

const Harness = () => {
  const [open, setOpen] = useState(true);
  return (
    <RegistrySheet
      open={open}
      onOpenChange={setOpen}
      trigger={<button type="button">chip</button>}
    />
  );
};

const registry = () => document.querySelector('[data-artifact-registry]');
const q = (selector: string) => document.querySelector<HTMLElement>(selector)!;

beforeAll(async () => {
  polyfillResizeObserver();
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  mockState.mockReturnValue(purchase());
  mockMobile.mockReturnValue(false);
});

describe('the registry', () => {
  it('heads with the counters, then every topic and artifact', () => {
    render(<Harness />);

    expect(q('[data-artifact-counters]').textContent).toBe(
      'Searches 2 of 6 · topics 2 of 3'
    );
    expect(
      Array.from(document.querySelectorAll('[data-artifact-row]')).map((row) =>
        row.getAttribute('data-artifact-row')
      )
    ).toEqual(['A1', 'A1.1', 'A1.2', 'A2']);
    expect(q('[data-topic-row="T2"]').textContent).toContain('related to T1');
    // The card's kind is the row's name; the summary is the line under it.
    expect(q('[data-artifact-row="A1"]').textContent).toContain(
      'Поиск по фото · 20'
    );
    expect(q('[data-artifact-row="A1"]').textContent).toContain(
      '20 карточек, ¥410–980'
    );
  });

  it('marks the row the chip stands on', () => {
    render(<Harness />);

    expect(q('[data-artifact-row="A2"]').hasAttribute('data-active')).toBe(
      true
    );
    expect(q('[data-artifact-row="A1"]').hasAttribute('data-active')).toBe(
      false
    );
  });

  it('draws a status on every row', () => {
    render(<Harness />);

    expect(
      q('[data-artifact-row="A2"] [data-status]').getAttribute('data-status')
    ).toBe('running');
    expect(q('[data-artifact-row="A1.2"] [data-status]').className).toContain(
      'text-destructive'
    );
  });

  it('turns a counter red at its ceiling, and only that one', () => {
    const state = purchase();
    mockState.mockReturnValue({
      ...state,
      limits: { ...state.limits!, searches: { used: 6, max: 6 } }
    });

    render(<Harness />);

    const [searches, topics] = Array.from(
      document.querySelectorAll('[data-artifact-counters] > span > span')
    );
    expect(searches.textContent).toBe('Searches 6 of 6');
    expect(searches.hasAttribute('data-full')).toBe(true);
    expect(searches.className).toContain('text-destructive');
    expect(topics.hasAttribute('data-full')).toBe(false);
  });

  it('is full, not broken, past a ceiling lowered after the fact', () => {
    const state = purchase();
    mockState.mockReturnValue({
      ...state,
      limits: { ...state.limits!, topics: { used: 2, max: 1 } }
    });

    render(<Harness />);

    expect(q('[data-artifact-counters]').textContent).toContain(
      'topics 2 of 1'
    );
    expect(q('[data-artifact-counters] [data-full]').textContent).toBe(
      'topics 2 of 1'
    );
  });

  it('says a count without a ceiling plainly, and none without limits', () => {
    const state = purchase();
    mockState.mockReturnValue({
      ...state,
      limits: { ...state.limits!, searches: { used: 2 } }
    });
    const { unmount } = render(<Harness />);
    expect(q('[data-artifact-counters]').textContent).toBe(
      'Searches 2 · topics 2 of 3'
    );
    unmount();

    mockState.mockReturnValue({ ...state, limits: null });
    render(<Harness />);
    expect(document.querySelector('[data-artifact-counters]')).toBeNull();
  });

  it('a row chooses the artifact and closes', () => {
    render(<Harness />);

    fireEvent.click(q('[data-artifact-select="A1.1"]'));

    expect(mockSelect).toHaveBeenCalledWith('T1', 'A1.1');
    expect(mockOpen).not.toHaveBeenCalled();
    expect(registry()).toBeNull();
  });

  it('a topic chooses the topic alone', () => {
    render(<Harness />);

    fireEvent.click(q('[data-topic-select="T1"]'));

    expect(mockSelect).toHaveBeenCalledWith('T1', undefined);
    expect(registry()).toBeNull();
  });

  it('the arrow opens the artifact and closes', () => {
    render(<Harness />);

    fireEvent.click(q('[data-artifact-open="A1"]'));

    expect(mockOpen).toHaveBeenCalledWith('A1');
    expect(mockSelect).not.toHaveBeenCalled();
    expect(registry()).toBeNull();
  });

  it('is a popover on a computer', () => {
    render(<Harness />);

    expect(document.querySelector('#artifact-registry-popover')).not.toBeNull();
    expect(document.querySelector('#artifact-registry-sheet')).toBeNull();
    expect(q('#artifact-registry-popover').textContent).toContain(
      'Everything in this chat · 4'
    );
  });

  it('is a sheet two thirds high from the bottom on a phone', () => {
    mockMobile.mockReturnValue(true);

    render(<Harness />);

    const sheet = q('#artifact-registry-sheet');
    expect(document.querySelector('#artifact-registry-popover')).toBeNull();
    expect(sheet.className).toContain('h-2/3');
    expect(sheet.className).toContain('bottom-0');
    expect(sheet.textContent).toContain('Everything in this chat · 4');

    fireEvent.click(q('[data-artifact-select="A2"]'));
    expect(mockSelect).toHaveBeenCalledWith('T2', 'A2');
    expect(document.querySelector('#artifact-registry-sheet')).toBeNull();
  });
});
