import { beforeAll, describe, expect, it } from 'vitest';

import postcss from 'postcss';
import tailwindcss from 'tailwindcss';

import config from '../tailwind.config';

/**
 * The address chip's flash: three runs of 0.6 s, 1.8 s in all (owner's
 * decision 20.12, "2–3 раза, ~1,8 с").
 *
 * The number of runs lives in the animation, not in the component, so the
 * component's spec cannot see it; this compiles the class the chip uses and
 * reads the declaration Tailwind makes of it.
 */

let css = '';

beforeAll(async () => {
  const result = await postcss([
    tailwindcss({
      ...config,
      safelist: [],
      content: [{ raw: 'animate-chip-flash', extension: 'html' }]
    })
  ]).process('@tailwind utilities;', { from: undefined });
  css = result.css;
}, 60_000);

describe('animate-chip-flash', () => {
  it('runs three times, 0.6 s each', () => {
    expect(css).toMatch(
      /\.animate-chip-flash\s*\{\s*animation:\s*chip-flash 0\.6s ease-in-out 3;?\s*\}/
    );
  });

  it('has its keyframes', () => {
    expect(css).toContain('@keyframes chip-flash');
  });
});
