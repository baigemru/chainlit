import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import StackLayout, { SPY_LINE } from '@/components/AccountPage/StackLayout';

/**
 * The stack page's list of sections follows the scroll: the highlighted
 * section is the card the reader is on, and on a phone -- where the list is a
 * strip of chips -- the highlighted chip is scrolled into the strip, sideways
 * only. The layout of the page is stood in for by rectangles.
 */

vi.mock('@chainlit/react-client', () => ({
  useConfig: () => ({ config: undefined })
}));
vi.mock('@/components/SchemaForm', () => ({
  SchemaSection: () => null,
  SchemaSave: () => null
}));
vi.mock('@/components/AccountPage/parts', () => ({
  PageTitle: ({ title }: { title: string }) => <h1>{title}</h1>,
  CardHeading: ({ section }: { section: { title: string } }) => (
    <h2>{section.title}</h2>
  ),
  cardClass: ''
}));
vi.mock('@/components/SoonChip', () => ({ default: () => null }));

const tab = (name: string, title: string) => ({ name, title, fields: [] });
const page = {
  group: 'Личный кабинет',
  layout: 'stack' as const,
  sections: [
    tab('profile', 'Профиль'),
    tab('balance', 'Баланс и пополнение'),
    tab('tariff', 'Тариф'),
    tab('history', 'История списаний')
  ]
};

// Each card 400px tall, stacked from y=100 of the page; the scroller's top
// at y=0 on screen, 800px tall, the content 1700px.
const CARD = 400;
let scrollTop = 0;

const rect = (top: number, left = 0, width = 100, height = CARD) =>
  ({
    top,
    left,
    width,
    height,
    bottom: top + height,
    right: left + width,
    x: left,
    y: top,
    toJSON: () => ({})
  }) as DOMRect;

const mount = (section = page.sections[0]) =>
  render(
    <MemoryRouter>
      <div id="account-page">
        <StackLayout page={page} section={section} />
      </div>
    </MemoryRouter>
  );

const chip = (name: string) =>
  nav().querySelector<HTMLElement>(`[data-section="${name}"]`)!;
const scroller = () => document.getElementById('account-page')!;
const nav = () => screen.getByRole('navigation');
const current = () =>
  nav()
    .querySelector('[aria-current="location"]')
    ?.getAttribute('data-section');

const scrollTo = (top: number) => {
  scrollTop = top;
  act(() => {
    fireEvent.scroll(scroller());
    vi.runAllTimers();
  });
};

const layOut = ({ strip }: { strip: boolean }) => {
  const s = scroller();
  Object.defineProperty(s, 'scrollTop', {
    get: () => scrollTop,
    configurable: true
  });
  Object.defineProperty(s, 'clientHeight', { value: 800, configurable: true });
  Object.defineProperty(s, 'scrollHeight', { value: 1700, configurable: true });
  s.getBoundingClientRect = () => rect(0, 0, 390, 800);
  page.sections.forEach((section, i) => {
    const card = document.getElementById(`account-section-${section.name}`)!;
    card.getBoundingClientRect = () => rect(100 + i * CARD - scrollTop);
  });
  const n = nav();
  // A strip 390px wide holding four 150px chips, or a column that fits.
  Object.defineProperty(n, 'clientWidth', { value: 390, configurable: true });
  Object.defineProperty(n, 'scrollWidth', {
    value: strip ? 600 : 390,
    configurable: true
  });
  n.getBoundingClientRect = () => rect(0, 0, 390, 48);
  n.querySelectorAll<HTMLElement>('[data-section]').forEach((chip, i) => {
    chip.getBoundingClientRect = () => rect(0, i * 150 - n.scrollLeft, 150, 40);
  });
};

beforeEach(() => {
  vi.useFakeTimers();
  scrollTop = 0;
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) =>
    setTimeout(() => cb(0), 0)
  );
  vi.stubGlobal('cancelAnimationFrame', (id: number) => clearTimeout(id));
  Element.prototype.scrollIntoView = vi.fn();
  Element.prototype.scrollTo =
    vi.fn() as unknown as typeof Element.prototype.scrollTo;
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('StackLayout: the list follows the scroll', () => {
  it('highlights the card whose top passed the line', () => {
    mount();
    layOut({ strip: false });
    expect(current()).toBe('profile');

    // The second card's top (500) passes the line at SPY_LINE.
    scrollTo(500 - SPY_LINE);
    expect(current()).toBe('balance');

    scrollTo(500 - SPY_LINE - 1);
    expect(current()).toBe('profile');

    scrollTo(900 - SPY_LINE + 10);
    expect(current()).toBe('tariff');
  });

  it('highlights the last card once the scroller is at its end', () => {
    mount();
    layOut({ strip: false });
    // 900 + 800 = 1700: the end, though the last card (1300 - 900 = 400)
    // is still under the line.
    scrollTo(900);
    expect(current()).toBe('history');
  });

  it('a click highlights its section and the scroll it starts does not move it', () => {
    mount();
    layOut({ strip: false });
    act(() => {
      fireEvent.click(chip('history'));
    });
    expect(current()).toBe('history');
    // The page's own scroller, not `scrollIntoView`: under the account
    // layer that would drag the layer's bar and the header along.
    expect(scroller().scrollTo).toHaveBeenCalledWith({
      top: 100 + 3 * CARD,
      behavior: 'smooth'
    });
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();

    // The smooth scroll flies past «Баланс»: the highlight stays put.
    scrollTop = 500 - SPY_LINE;
    act(() => {
      fireEvent.scroll(scroller());
    });
    expect(current()).toBe('history');

    // Settled: the reader's own scroll moves it again.
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    scrollTo(0);
    expect(current()).toBe('profile');
  });

  it('a click on the first section takes the page to its top', () => {
    mount(page.sections[2]);
    layOut({ strip: false });
    act(() => {
      fireEvent.click(chip('profile'));
    });
    expect(scroller().scrollTo).toHaveBeenCalledWith({
      top: 0,
      behavior: 'smooth'
    });
  });

  it('on a phone the highlighted chip is scrolled into the strip, sideways', () => {
    mount();
    layOut({ strip: true });
    const strip = vi.mocked(nav().scrollTo);
    strip.mockClear();
    vi.mocked(Element.prototype.scrollIntoView).mockClear();

    scrollTo(900 - SPY_LINE + 10);
    expect(current()).toBe('tariff');
    // Chip 3 at 300..450 centred in 390: 300 - (390 - 150) / 2 = 180.
    expect(strip).toHaveBeenLastCalledWith({ left: 180, behavior: 'smooth' });
    // Only the strip moved: no scrollIntoView, which would move the page.
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
  });

  it('a list that fits is left alone', () => {
    mount();
    layOut({ strip: false });
    const list = vi.mocked(nav().scrollTo);
    list.mockClear();
    scrollTo(500);
    expect(current()).toBe('balance');
    expect(list).not.toHaveBeenCalled();
  });
});
