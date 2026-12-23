import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import SidebarCustomize from '@/components/LeftSidebar/SidebarCustomize';
import { SidebarProvider } from '@/components/ui/sidebar';

/**
 * The editor of the pinned sections: what «Готово» stores is the claim. The
 * sections and the two writes are stood in for by the hook.
 */

const save = vi.fn();
const reset = vi.fn();
const tab = (name: string, title: string, extra = {}) => ({
  name,
  title,
  fields: [],
  ...extra
});

vi.mock('@/components/LeftSidebar/usePinnedSections', async (original) => ({
  // The real `toStore`: what «Готово» writes is part of what is tested.
  ...(await original<object>()),
  usePinnedSections: () => ({
    shown: [tab('feed', 'Лента'), tab('trends', 'Тренды', { soon: true })],
    more: [tab('categories', 'Мои категории')],
    auto: new Set<string>(),
    save,
    reset
  })
}));
vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));
vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({ t: (key: string) => key })
}));
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => false }));
vi.mock('@/components/Icon', () => ({ default: () => null }));

const mount = (onClose = vi.fn()) =>
  render(
    <SidebarProvider>
      <SidebarCustomize onClose={onClose} />
    </SidebarProvider>
  );

const order = () =>
  [...document.querySelectorAll('[data-section]')].map((row) =>
    row.getAttribute('data-section')
  );

beforeEach(() => {
  vi.clearAllMocks();
  save.mockResolvedValue(undefined);
  reset.mockResolvedValue(undefined);
});

describe('SidebarCustomize', () => {
  it('lists the panel first, then «Ещё», switched on and off', () => {
    mount();
    expect(order()).toEqual(['feed', 'trends', 'categories']);
    expect(
      screen.getAllByRole('switch').map((s) => s.getAttribute('aria-checked'))
    ).toEqual(['true', 'true', 'false']);
    expect(screen.getByText('account.soon')).toBeInTheDocument();
  });

  it('stores what the switches and the drag made of it on «Готово»', async () => {
    const onClose = vi.fn();
    mount(onClose);

    fireEvent.click(screen.getByRole('switch', { name: 'Мои категории' }));
    fireEvent.click(screen.getByRole('switch', { name: 'Лента' }));
    const rows = document.querySelectorAll('[data-section]');
    fireEvent.dragStart(rows[1], { dataTransfer: {} }); // categories, now in the panel
    fireEvent.dragOver(rows[0]); // over trends
    fireEvent.click(screen.getByText('account.panel.done'));

    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(save).toHaveBeenCalledWith({
      order: ['categories', 'trends'],
      more: ['feed']
    });
  });

  it('drops back to the default on «По умолчанию», and the cross stores nothing', async () => {
    const onClose = vi.fn();
    mount(onClose);

    fireEvent.click(screen.getByLabelText('account.panel.close'));
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('account.panel.reset'));
    await vi.waitFor(() => expect(reset).toHaveBeenCalled());
  });

  it('wraps a long title instead of cutting it: the panel keeps its width', () => {
    mount();
    // The editor is drawn in the panel's own place, not over it: a title
    // longer than the row goes on to a second line.
    for (const title of ['Лента', 'Тренды', 'Мои категории']) {
      const label = screen.getByText(title);
      expect(label.className).not.toMatch(/\btruncate\b/);
      expect(label.className).toMatch(/\bwhitespace-normal\b/);
      expect(label.className).toMatch(/\bbreak-words\b/);
    }
    expect(screen.getByText('account.soon').className).not.toMatch(
      /\btruncate\b/
    );
  });
});
