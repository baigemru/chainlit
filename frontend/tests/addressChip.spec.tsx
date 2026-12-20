import { fireEvent, render } from '@testing-library/react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { buildArtifactTree } from '@chainlit/react-client';

import AddressChip from '@/components/artifacts/AddressChip';
import ComposerArtifactsBar from '@/components/artifacts/ComposerArtifactsBar';

import { polyfillResizeObserver, purchase } from './artifactsFixture';

const mockState = vi.fn();
const mockPulse = vi.fn();
const mockClear = vi.fn();
const mockSelect = vi.fn();
const mockOpen = vi.fn();

// The chip draws what `useArtifacts` says; the deciding -- the reducer, the
// pulse's baseline -- is the client's, tested in libs/react-client/tests.
// The tree builder is the real one, so the registry it opens is the real tree.
vi.mock('@chainlit/react-client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@chainlit/react-client')>()),
  useArtifacts: () => {
    const state = mockState();
    return {
      state,
      address: state.active,
      tree: buildArtifactTree(state),
      select: mockSelect,
      clear: mockClear,
      open: mockOpen
    };
  },
  useArtifactsPulse: () => ({ pulse: mockPulse() })
}));

// The limit bar under the chip starts a new chat; not the subject here.
vi.mock('@/components/artifacts/LimitBar', () => ({ default: () => null }));

const chip = () => document.querySelector('#address-chip');
const label = () =>
  document.querySelector<HTMLButtonElement>('[data-chip-open]');
const cross = () =>
  document.querySelector<HTMLButtonElement>('[data-chip-clear]');
const flash = () => document.querySelector('[data-chip-flash]');

beforeAll(async () => {
  polyfillResizeObserver();
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  mockState.mockReturnValue(purchase());
  mockPulse.mockReturnValue(0);
});

describe('AddressChip', () => {
  it('says the topic and the artifact the next message is about', () => {
    render(<AddressChip />);

    expect(label()!.textContent).toBe('→ T2 · Чехлы · A2');
    expect(chip()!.getAttribute('data-address')).toBe('set');
    expect(cross()).not.toBeNull();
  });

  it('says only the topic when no artifact in it is chosen', () => {
    mockState.mockReturnValue({ ...purchase(), active: { topic: 'T1' } });

    render(<AddressChip />);

    expect(label()!.textContent).toBe('→ T1 · Смартфон Xiaomi');
  });

  it('goes quiet after the cross: everything in the chat, no cross', () => {
    mockState.mockReturnValue({ ...purchase(), active: null });

    render(<AddressChip />);

    expect(label()!.textContent).toBe('Everything in this chat · 4');
    expect(chip()!.getAttribute('data-address')).toBe('none');
    expect(chip()!.className).toContain('text-muted-foreground');
    expect(cross()).toBeNull();
  });

  it('is quiet, not wrong, when the address names a topic it has not got', () => {
    mockState.mockReturnValue({ ...purchase(), active: { topic: 'T9' } });

    render(<AddressChip />);

    expect(label()!.textContent).toBe('Everything in this chat · 4');
  });

  it('is not there at all while the thread has no topics', () => {
    mockState.mockReturnValue({
      topics: [],
      artifacts: [],
      active: null,
      limits: null,
      rev: 0
    });

    const { container } = render(<AddressChip />);

    expect(container.innerHTML).toBe('');
  });

  it('the cross clears the address and does not open the registry', () => {
    render(<AddressChip />);

    fireEvent.click(cross()!);

    expect(mockClear).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[data-artifact-registry]')).toBeNull();
  });

  it('the label opens the registry', () => {
    render(<AddressChip />);

    fireEvent.click(label()!);

    expect(document.querySelector('[data-artifact-registry]')).not.toBeNull();
    expect(mockClear).not.toHaveBeenCalled();
  });

  it('does not flash for the pulse it was mounted with', () => {
    // A chat remounting on a route change must not replay a flash it
    // already showed.
    mockPulse.mockReturnValue(4);

    render(<AddressChip />);

    expect(flash()).toBeNull();
  });

  it('lowers its baseline to a counter that went back, and flashes after', () => {
    // Mounted at 3; were the counter ever reset under it, a baseline left
    // at 3 would swallow the next two flashes.
    mockPulse.mockReturnValue(3);
    const { rerender } = render(<AddressChip />);

    mockPulse.mockReturnValue(0);
    rerender(<AddressChip />);
    expect(flash()).toBeNull();

    mockPulse.mockReturnValue(1);
    rerender(<AddressChip />);
    expect(flash()).not.toBeNull();
  });

  it('flashes when the address changes, and again on the next change', () => {
    const { rerender } = render(<AddressChip />);
    expect(flash()).toBeNull();

    mockState.mockReturnValue({ ...purchase(), active: { topic: 'T1' } });
    mockPulse.mockReturnValue(1);
    rerender(<AddressChip />);
    const first = flash()!;
    expect(first).not.toBeNull();
    // Three runs live in the animation itself (tailwind.config.js); a
    // reduced-motion user gets the chip without them.
    expect(first.className).toContain('animate-chip-flash');
    expect(first.className).toContain('motion-reduce:animate-none');

    mockPulse.mockReturnValue(2);
    rerender(<AddressChip />);
    // A new element, not the same one with a class still on it: an
    // animation that has run out does not run again on its own.
    expect(flash()).not.toBe(first);
    expect(flash()!.getAttribute('data-chip-flash')).toBe('2');
  });

  it('says the change in words for whoever cannot see the flash', () => {
    const { rerender } = render(<AddressChip />);
    const live = () => document.querySelector('[aria-live="polite"]')!;
    expect(live().textContent).toBe('');

    mockState.mockReturnValue({ ...purchase(), active: { topic: 'T1' } });
    mockPulse.mockReturnValue(1);
    rerender(<AddressChip />);

    expect(live().textContent).toContain('→ T1 · Смартфон Xiaomi');
  });
});

describe('ComposerArtifactsBar', () => {
  const bar = () => document.querySelector('#composer-artifacts')!;

  it('takes no room while the thread has no topics', () => {
    mockState.mockReturnValue({
      topics: [],
      artifacts: [],
      active: null,
      limits: null,
      rev: 0
    });

    render(<ComposerArtifactsBar />);

    expect(bar().className.split(/\s+/)).toContain('hidden');
    expect(bar().className).not.toContain('pb-2');
  });

  it('keeps the chip mounted before the first topic, so T1 flashes', () => {
    // The frame that creates T1 also selects it; a chip mounted by that
    // frame would take its pulse as the baseline and stay still.
    mockState.mockReturnValue({
      topics: [],
      artifacts: [],
      active: null,
      limits: null,
      rev: 0
    });
    const { rerender } = render(<ComposerArtifactsBar />);

    mockState.mockReturnValue({
      ...purchase(),
      active: { topic: 'T1', aid: 'A1' }
    });
    mockPulse.mockReturnValue(1);
    rerender(<ComposerArtifactsBar />);

    expect(bar().className.split(/\s+/)).not.toContain('hidden');
    expect(flash()).not.toBeNull();
  });
});
