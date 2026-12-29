import { fireEvent, render } from '@testing-library/react';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import SidebarHandle from '@/components/SidebarHandle';

const mockDispatch = vi.fn();
const mockSidebar = vi.fn();
const mockNews = vi.fn();
const mockIsMobile = vi.fn();
vi.mock('@/hooks/use-mobile', () => ({
  useIsMobile: () => mockIsMobile()
}));

// The handle draws what the client says; the deciding is `noteSidebarNews`,
// tested against real frames in elementSidebarFrame.spec.tsx.
vi.mock('@chainlit/react-client', () => ({
  useElementSidebar: () => ({ state: mockSidebar(), dispatch: mockDispatch }),
  useSidebarNews: () => mockNews()
}));

const hidden = { slots: [], active: null, visible: false, rev: 0 };
const quiet = { session: 's1', hot: false, pulse: 0, title: '' };
const handle = () => document.querySelector('#sidebar-handle');

// An initialised instance with no resources, as the app is before its
// translation has loaded: the defaultValue is what is said, and it is
// interpolated -- which an uninitialised react-i18next does not do.
beforeAll(async () => {
  await i18n.use(initReactI18next).init({ lng: 'en', resources: {} });
});

beforeEach(() => {
  vi.clearAllMocks();
  mockSidebar.mockReturnValue(hidden);
  mockNews.mockReturnValue(quiet);
  mockIsMobile.mockReturnValue(false);
});

describe('SidebarHandle', () => {
  it('is there while the panel is hidden, even with nothing in it', () => {
    render(<SidebarHandle />);

    expect(handle()).not.toBeNull();
    expect(handle()!.getAttribute('aria-label')).toBe('Open the side panel');
  });

  it('is gone on a phone while the sheet, with its own ×, is up', () => {
    mockIsMobile.mockReturnValue(true);
    mockSidebar.mockReturnValue({ ...hidden, visible: true });

    render(<SidebarHandle />);

    expect(handle()).toBeNull();
  });

  it('opens the panel, and puts it away from the same button', () => {
    const { rerender } = render(<SidebarHandle />);
    const button = handle()!;
    expect(button.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(button);
    expect(mockDispatch).toHaveBeenLastCalledWith({ op: 'show' });

    mockSidebar.mockReturnValue({ ...hidden, visible: true });
    rerender(<SidebarHandle />);
    // The same element, so the keyboard's focus stays where it was.
    expect(handle()).toBe(button);
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(button.getAttribute('aria-label')).toBe('Close the side panel');

    fireEvent.click(button);
    expect(mockDispatch).toHaveBeenLastCalledWith({ op: 'hide' });
  });

  it('only closes over a transcript with no session of its own', () => {
    const { rerender } = render(<SidebarHandle closeOnly />);
    expect(handle()).toBeNull();

    mockSidebar.mockReturnValue({ ...hidden, visible: true });
    rerender(<SidebarHandle closeOnly />);
    expect(handle()).not.toBeNull();
  });

  it('rests half-transparent, with no flash and no dot', () => {
    render(<SidebarHandle />);

    const own = handle()!.className.split(/\s+/);
    expect(own).toContain('opacity-45');
    expect(own).toContain('hover:opacity-100');
    expect(handle()!.querySelector('[data-handle-flash]')).toBeNull();
    expect(handle()!.querySelector('[data-handle-dot]')).toBeNull();
  });

  it('flashes three times, then stays lit with a dot', () => {
    mockNews.mockReturnValue({
      ...quiet,
      hot: true,
      pulse: 1,
      title: 'Shortlist'
    });

    render(<SidebarHandle />);

    const own = handle()!.className.split(/\s+/);
    expect(own).toContain('opacity-100');
    expect(own).not.toContain('opacity-45');
    const flash = handle()!.querySelector('[data-handle-flash]')!;
    // Three runs live in the animation itself (tailwind.config.js); a
    // reduced-motion user gets the lit handle and the dot without them.
    expect(flash.className).toContain('animate-handle-flash');
    expect(flash.className).toContain('motion-reduce:animate-none');
    expect(handle()!.querySelector('[data-handle-dot]')).not.toBeNull();
  });

  it('restarts the flashes on the next change', () => {
    mockNews.mockReturnValue({ ...quiet, hot: true, pulse: 1, title: 'A' });
    const { rerender } = render(<SidebarHandle />);
    const first = handle()!.querySelector('[data-handle-flash]');

    mockNews.mockReturnValue({ ...quiet, hot: true, pulse: 2, title: 'A' });
    rerender(<SidebarHandle />);

    // A new element, not the same one with a class still on it: an
    // animation that has run out does not run again on its own.
    expect(handle()!.querySelector('[data-handle-flash]')).not.toBe(first);
  });

  it('says it again for a second change to the same tab', () => {
    // Identical text in a live region is not announced; the second change
    // has to read as a new one.
    mockNews.mockReturnValue({ ...quiet, hot: true, pulse: 1, title: 'A' });
    const { rerender } = render(<SidebarHandle />);
    const live = () => document.querySelector('[aria-live="polite"]')!;
    const first = live().textContent;

    mockNews.mockReturnValue({ ...quiet, hot: true, pulse: 2, title: 'A' });
    rerender(<SidebarHandle />);

    expect(live().textContent).not.toBe(first);
  });

  it('says something whole when the tab has no title', () => {
    mockNews.mockReturnValue({ ...quiet, hot: true, pulse: 2, title: '' });

    render(<SidebarHandle />);

    const live = document.querySelector('[aria-live="polite"]')!;
    expect(live.textContent).toBe('Something new in the side panel');
  });

  it('keeps the live region while the panel is open', () => {
    // The region has to exist before the text it is to announce arrives.
    mockSidebar.mockReturnValue({ ...hidden, visible: true });

    render(<SidebarHandle />);

    expect(document.querySelector('[aria-live="polite"]')).not.toBeNull();
  });

  it("takes the caller's placement", () => {
    render(<SidebarHandle className="top-[30%]" />);

    expect(handle()!.className).toContain('top-[30%]');
  });

  it('says what changed, in words', () => {
    mockNews.mockReturnValue({
      ...quiet,
      hot: true,
      pulse: 1,
      title: 'Shortlist'
    });

    render(<SidebarHandle />);

    const live = document.querySelector('[aria-live="polite"]')!;
    expect(live.textContent).toContain('Shortlist');
  });
});
