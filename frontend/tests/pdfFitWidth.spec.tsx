/**
 * A page wider than the panel lost its right side (stand 29.12, a landscape
 * report): it was drawn at its own size. 100% is now "fits the panel", never
 * wider than the page itself, and zoom starts from there.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { useEffect } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { PDFViewer } from '@/components/Elements/PDF';

const PAGE = 842;

vi.mock('pdfjs-dist/build/pdf.worker.min.mjs?url', () => ({ default: '' }));
vi.mock('react-pdf', () => ({
  pdfjs: { GlobalWorkerOptions: {} },
  Document: ({ children }: any) => <div>{children}</div>,
  Page: ({ width, scale, onLoadSuccess }: any) => {
    useEffect(() => onLoadSuccess({ originalWidth: PAGE }), []);
    return <div data-testid="page">{Math.round(width * scale)}</div>;
  }
}));

let panel = 0;
let resized: () => void = () => undefined;

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(
    () => panel
  );
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      disconnect() {}
    }
  );
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const shown = () => Number(screen.getByTestId('page').textContent);

it('fits the page to the panel, follows its width and zooms from there', () => {
  panel = 520;
  const { container } = render(<PDFViewer url="/report.pdf" />);
  expect(shown()).toBe(520);

  panel = 400;
  act(() => resized());
  expect(shown()).toBe(400);

  const zoomIn = container.querySelector('.lucide-zoom-in')!.closest('button')!;
  fireEvent.click(zoomIn);
  expect(shown()).toBe(500);
});

it('does not blow a page up past its own size', () => {
  panel = 1800;
  render(<PDFViewer url="/report.pdf" />);
  expect(shown()).toBe(PAGE);
});
